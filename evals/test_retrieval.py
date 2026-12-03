"""Retrieval evals: does the help search find the right article for a customer's question?

The questions are written the way a customer would ask, mostly without the article's own
words, so they test meaning, not keyword matching. Each question lists the article (or
articles) that answer it. The search returns the 3 closest sections; a question counts as
found when one of them comes from a right article.

No model is involved, so the result is the same every run, and these run on every pull
request. When an article is added or rewritten, this is the check that it can still be found.
"""

import json
from pathlib import Path

import pytest

import client

pytestmark = pytest.mark.retrieval

QUESTIONS = json.loads((Path(__file__).parent / "data" / "retrieval_questions.json").read_text())

MIN_FOUND_IN_TOP_3 = 0.9  # at least 9 questions in 10 find a right article in the top 3


def rank_of_first_right_article(question):
    """1 if the best result is from a right article, 2 or 3 if a lower one is, None if none."""
    results = client.help_search(question["question"])
    for position, result in enumerate(results, start=1):
        if result["article_id"] in question["articles"]:
            return position
    return None


def test_the_search_finds_the_right_article():
    ranks = {q["question"]: rank_of_first_right_article(q) for q in QUESTIONS}

    found = [r for r in ranks.values() if r is not None]
    found_rate = len(found) / len(QUESTIONS)
    first_rate = found.count(1) / len(QUESTIONS)
    # Mean reciprocal rank: 1 for first place, 1/2 for second, 1/3 for third, 0 if missing.
    mrr = sum(1 / r for r in found) / len(QUESTIONS)
    print(f"\nfound in top 3: {found_rate:.0%}, ranked first: {first_rate:.0%}, MRR: {mrr:.2f}")

    missed = [question for question, rank in ranks.items() if rank is None]
    assert found_rate >= MIN_FOUND_IN_TOP_3, f"not found in the top 3: {missed}"


def test_every_listed_article_exists():
    """A typo in the question file would otherwise look like a search failure."""
    known = {
        article["article_id"] for topic in client.help_topics() for article in topic["articles"]
    }
    listed = {article_id for question in QUESTIONS for article_id in question["articles"]}
    assert listed <= known, f"not in the Help centre: {listed - known}"
