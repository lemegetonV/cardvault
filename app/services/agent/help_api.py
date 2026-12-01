"""agent-service help API: the help articles, for the web app's Help centre pages.

The assistant searches the same files (see ``help_articles.py``); these endpoints just
read them, grouped by topic. Help articles are public, so no customer token is needed.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from services.agent import help_articles
from shared.errors import AppError, ErrorBody

router = APIRouter(prefix="/v1/help", tags=["help"])


class ArticleSummary(BaseModel):
    article_id: str = Field(..., description="The article's id, used in its URL")
    title: str


class Topic(BaseModel):
    title: str = Field(..., description="The topic's name, for example 'Payments'")
    articles: list[ArticleSummary]


class TopicList(BaseModel):
    topics: list[Topic]


class Section(BaseModel):
    heading: str
    text: str = Field(
        ...,
        description="Plain text: paragraphs separated by a blank line, list items starting "
        "with '- ' or '1. ', and **bold**",
    )


class Article(BaseModel):
    article_id: str
    title: str
    sections: list[Section]


@router.get(
    "/articles",
    summary="List the help articles by topic",
    description="Every help article's id and title, grouped by topic in display order.",
    response_model=TopicList,
)
async def list_articles() -> TopicList:
    articles = help_articles.load_articles()
    return TopicList(
        topics=[
            Topic(
                title=title,
                articles=[ArticleSummary(article_id=i, title=articles[i]["title"]) for i in ids],
            )
            for title, ids in help_articles.TOPICS
        ]
    )


@router.get(
    "/articles/{article_id}",
    summary="Read one help article",
    description="The article's title and its sections. 404 `HELP_ARTICLE_NOT_FOUND` for an "
    "unknown id.",
    response_model=Article,
    responses={404: {"model": ErrorBody}},
)
async def get_article(article_id: str) -> Article:
    article = help_articles.load_articles().get(article_id)
    if article is None:
        raise AppError(404, "HELP_ARTICLE_NOT_FOUND", "Help article not found")
    return Article(**article)
