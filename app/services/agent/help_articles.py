"""Help articles and the search over them: the assistant's RAG (retrieval-augmented generation).

The bank's tools answer questions about the customer's *own* data ("why was my payment
declined?"). Questions about *policy* ("can I add a prepaid card?") are answered from the
help articles in ``help/``, so the model repeats the bank's rules instead of guessing them.

How it works:

1. **Chunk.** At start-up every article is split at its ``##`` headings. One section is one
   chunk: small enough to be about one thing, big enough to make sense alone.
2. **Embed.** A small local embedding model (``fastembed``, no API key, no network at run
   time) turns each chunk into a vector of 384 numbers. Texts with similar meaning get
   vectors that point in similar directions.
3. **Store.** The chunks and their vectors go into the ``help_chunks`` table. pgvector adds
   the ``vector`` column type and the ``<=>`` (cosine distance) operator to Postgres.
4. **Search.** The ``search_help_articles`` tool embeds the model's query the same way and
   asks Postgres for the nearest chunks. The model reads them and answers, naming its source.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

import sqlalchemy as sa
from fastembed import TextEmbedding

from services.agent.models import help_chunks
from shared.db import Database

log = logging.getLogger(__name__)

HELP_DIR = Path(__file__).parent / "help"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"  # 384 numbers per text, about 65 MB, runs on CPU
MODEL_DIR = os.environ.get("FASTEMBED_CACHE_PATH", "/opt/models")
TOP_K = 3  # chunks returned per search

_model: TextEmbedding | None = None
_db: Database | None = None


@dataclass
class Chunk:
    article_id: str  # the file name without .md, for example "prepaid-cards"
    title: str  # the article's "# " heading
    section: str  # the section's "## " heading
    text: str  # the section's body

    def for_embedding(self) -> str:
        # The titles carry a lot of the meaning ("Prepaid cards and the wallet"), so they
        # are embedded together with the body.
        return f"{self.title}. {self.section}\n{self.text}"


def load_chunks(folder: Path = HELP_DIR) -> list[Chunk]:
    """Read every article and split it into one chunk per ``##`` section."""
    chunks = []
    for path in sorted(folder.glob("*.md")):
        article = path.read_text(encoding="utf-8")
        title = article.splitlines()[0].removeprefix("# ").strip()
        for part in re.split(r"^## ", article, flags=re.MULTILINE)[1:]:
            section, _, body = part.partition("\n")
            chunks.append(Chunk(path.stem, title, section.strip(), body.strip()))
    return chunks


# How the Help centre page groups the articles, in order. Every article is in one topic.
TOPICS: list[tuple[str, list[str]]] = [
    (
        "The checkout wallet",
        [
            "what-is-the-checkout-wallet",
            "which-cards-can-be-added",
            "adding-a-card",
            "wallet-statuses",
            "removing-a-card",
            "opting-out-and-in",
            "prepaid-cards",
            "card-not-used-recently",
        ],
    ),
    (
        "Your cards",
        [
            "reporting-a-card-lost",
            "reissuing-a-card",
            "closing-a-card",
            "card-expiry",
            "limits-and-available",
            "keeping-your-card-safe",
        ],
    ),
    (
        "Payments",
        [
            "why-was-my-payment-declined",
            "insufficient-funds",
            "purchase-statuses",
            "final-amount-differs",
            "refunds-and-reversals",
            "finding-purchases",
            "exporting-purchases",
            "disputing-a-purchase",
        ],
    ),
    (
        "Your account",
        ["verify-email-and-phone", "signing-in", "session-timeout", "support-assistant"],
    ),
]


def load_articles(folder: Path = HELP_DIR) -> dict[str, dict]:
    """Every article, for the Help centre pages: id -> {article_id, title, sections}."""
    articles: dict[str, dict] = {}
    for chunk in load_chunks(folder):
        article = articles.setdefault(
            chunk.article_id,
            {"article_id": chunk.article_id, "title": chunk.title, "sections": []},
        )
        article["sections"].append({"heading": chunk.section, "text": chunk.text})
    return articles


def embed(texts: list[str]) -> list[list[float]]:
    """Texts to vectors with the local model. Slow-ish CPU work: call it in a thread."""
    assert _model is not None, "start() loads the model"
    return [vector.tolist() for vector in _model.embed(texts, batch_size=4)]


async def start(db: Database) -> None:
    """Load the embedding model and (re)build the index. Runs once, at service start-up.

    Rebuilding every time keeps the table equal to the files in ``help/`` with no extra
    bookkeeping; for about 75 chunks it takes a second or two.
    """
    global _model, _db
    _db = db
    _model = TextEmbedding(EMBEDDING_MODEL, cache_dir=MODEL_DIR)
    chunks = load_chunks()
    vectors = await asyncio.to_thread(embed, [c.for_embedding() for c in chunks])
    rows = [
        {
            "article_id": c.article_id,
            "title": c.title,
            "section": c.section,
            "text": c.text,
            "embedding": v,
        }
        for c, v in zip(chunks, vectors, strict=True)
    ]
    async with db.transaction() as s:
        await s.execute(help_chunks.delete())
        await s.execute(help_chunks.insert(), rows)
    log.info("help index built", extra={"chunks": len(rows)})


async def search(query: str, top_k: int = TOP_K) -> list[dict]:
    """The chunks nearest in meaning to ``query``, best first, each with a score.

    ``score`` is the cosine similarity, 1 - cosine distance. With this model a close match
    scores about 0.75 or more and an unrelated question about 0.5; scores in between need
    reading, which is why the model gets the text and not only the number.
    """
    assert _db is not None, "start() runs first"
    [vector] = await asyncio.to_thread(embed, [query])
    distance = help_chunks.c.embedding.cosine_distance(vector)
    async with _db.session() as s:
        rows = (
            await s.execute(
                sa.select(
                    help_chunks.c.article_id,
                    help_chunks.c.title,
                    help_chunks.c.section,
                    help_chunks.c.text,
                    distance.label("distance"),
                )
                .order_by(distance, help_chunks.c.chunk_id)
                .limit(top_k)
            )
        ).all()
    return [
        {
            "article_id": r.article_id,
            "title": r.title,
            "section": r.section,
            "text": r.text,
            "score": round(1 - r.distance, 3),
        }
        for r in rows
    ]


def cited(reply: str, steps: list[dict]) -> list[dict]:
    """The articles this turn's searches found that the reply names, as citations.

    The prompt asks the model to end with "Source: <article title>". Matching titles
    against what the search actually returned means a made-up title is never shown as a
    source.
    """
    found: dict[str, str] = {}
    for step in steps:
        for article in step.get("articles", []):
            found.setdefault(article["article_id"], article["title"])
    return [
        {"article_id": article_id, "title": title}
        for article_id, title in found.items()
        if title.lower() in reply.lower()
    ]
