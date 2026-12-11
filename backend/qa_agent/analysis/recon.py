"""Turn a page's HTML into a small, factual description (title, links, forms, buttons).

Pure code using the standard library parser: no model, no network. The result tells the
planner what really exists on the site so it stops inventing login pages and endpoints.
"""

import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from qa_agent.models.site import FormInfo, LinkInfo, PageInfo

MAX_LINKS = 25
MAX_TEXT = 60
_SKIP_EXT = re.compile(
    r"\.(png|jpe?g|gif|svg|webp|ico|css|js|map|pdf|zip|gz|mp4|mp3|woff2?|ttf|xml|json)$", re.I
)
# Links a crawler must never follow: they change state or end the session.
_RISKY_LINK = re.compile(
    r"logout|log-out|signout|sign-out|delete|remove|unsubscribe|cancel|checkout|"
    r"add-to-cart|buy|pay|reset|destroy",
    re.I,
)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:MAX_TEXT]


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.headings: list[str] = []
        self.links: list[tuple[str, str]] = []  # (text, href)
        self.buttons: list[str] = []
        self.forms: list[FormInfo] = []
        self._text_target: list[str] | None = None
        self._buf: list[str] = []
        self._tag = ""
        self._href = ""
        self._form: FormInfo | None = None
        self._labels: dict[str, str] = {}
        self._label_for = ""
        self._skip = 0  # inside <script>/<style>

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("title", "h1", "h2", "a", "button", "label"):
            self._tag, self._buf = tag, []
            self._href = a.get("href", "")
            self._label_for = a.get("for", "")
        elif tag == "form":
            self._form = FormInfo()
        elif tag == "input" and a.get("type", "text") not in ("hidden", "submit", "button"):
            name = a.get("placeholder") or a.get("aria-label") or a.get("name") or a.get("id", "")
            ident = a.get("id", "")
            if self._form is not None and name:
                self._form.fields.append(self._labels.get(ident, name) if ident else name)
            if ident and a.get("placeholder"):
                self._labels.setdefault(ident, a["placeholder"])
        if tag == "input" and a.get("type") == "submit" and self._form is not None:
            self._form.submit = _clean(a.get("value", "")) or self._form.submit

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag == self._tag:
            text = _clean("".join(self._buf))
            if tag == "title":
                self.title = text
            elif tag in ("h1", "h2") and text:
                self.headings.append(text)
            elif tag == "a" and self._href:
                self.links.append((text, self._href))
            elif tag == "button" and text:
                self.buttons.append(text)
                if self._form is not None and not self._form.submit:
                    self._form.submit = text
            elif tag == "label" and text and self._label_for:
                self._labels[self._label_for] = text
            self._tag = ""
        elif tag == "form" and self._form is not None:
            self.forms.append(self._form)
            self._form = None

    def handle_data(self, data):
        if self._tag and not self._skip:
            self._buf.append(data)


def parse_page(html: str, *, path: str, status: int, base_url: str) -> PageInfo:
    """Describe one page. Only same-host, safe, non-file links are kept."""
    parser = _Collector()
    parser.feed(html)
    host = urlsplit(base_url).hostname
    seen: set[str] = set()
    links: list[LinkInfo] = []
    for text, href in parser.links:
        target = urlsplit(urljoin(base_url + path, href))
        if target.hostname != host or target.scheme not in ("http", "https"):
            continue
        link_path = target.path or "/"
        if (
            link_path in seen
            or link_path == path
            or _SKIP_EXT.search(link_path)
            or _RISKY_LINK.search(link_path + " " + text)
        ):
            continue
        seen.add(link_path)
        links.append(LinkInfo(text=text or link_path, path=link_path))
        if len(links) >= MAX_LINKS:
            break
    forms = [f for f in parser.forms if f.fields or f.submit]
    return PageInfo(
        path=path,
        status=status,
        title=parser.title,
        headings=parser.headings[:6],
        links=links,
        forms=forms[:5],
        buttons=list(dict.fromkeys(parser.buttons))[:10],
    )
