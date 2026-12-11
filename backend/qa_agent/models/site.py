"""What the recon step learned about a site. Plain data, safe to keep in checkpoints."""

from pydantic import BaseModel, Field


class LinkInfo(BaseModel):
    text: str
    path: str


class FormInfo(BaseModel):
    fields: list[str] = Field(default_factory=list)  # label, placeholder or name of each input
    submit: str | None = None  # text of the submit button


class PageInfo(BaseModel):
    path: str
    status: int
    title: str = ""
    headings: list[str] = Field(default_factory=list)
    links: list[LinkInfo] = Field(default_factory=list)
    forms: list[FormInfo] = Field(default_factory=list)
    buttons: list[str] = Field(default_factory=list)


class SiteSnapshot(BaseModel):
    """A short, factual map of the site, so the planner plans real pages, not guesses."""

    pages: list[PageInfo] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
