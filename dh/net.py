import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlencode

USER_AGENT = "drupal-hunter/0.1 (personal contribution triage)"


class HttpError(Exception):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes

    def json(self):
        return json.loads(self.body)


class Client:
    """A polite JSON client: spaces requests out and retries transient failures."""

    def __init__(self, base: str, min_interval: float, headers: dict | None = None):
        self.base = base
        self.min_interval = min_interval
        self._last = 0.0
        self.headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}

    def get(self, path: str, params: dict | None = None) -> Response:
        url = path if path.startswith("http") else self.base + path
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params)
        for attempt in range(4):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=self.headers), timeout=90) as r:
                    return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(int(e.headers.get("retry-after") or 2 ** attempt * 2))
                    continue
                raise HttpError(e.code, url) from None
            except (urllib.error.URLError, TimeoutError):
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt * 2)
        raise AssertionError("unreachable")

    def json(self, path: str, params: dict | None = None):
        return self.get(path, params).json()


def iso_to_epoch(value: str | None) -> int:
    if not value:
        return 0
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "pre", "blockquote", "ul", "ol", "table",
             "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.href: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.out.append("\n- ")
        elif tag in self.BLOCK:
            self.out.append("\n")
        if tag in ("h1", "h2", "h3", "h4"):
            self.out.append("### ")
        elif tag == "code":
            self.out.append("`")
        elif tag == "a":
            self.href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag in self.BLOCK:
            self.out.append("\n")
        elif tag == "code":
            self.out.append("`")
        elif tag == "a" and self.href:
            self.out.append(f" <{self.href}>")
            self.href = None

    def handle_data(self, data):
        self.out.append(data)


def html_to_text(html: str) -> str:
    if not html:
        return ""
    parser = _Text()
    parser.feed(html)
    text = unescape("".join(parser.out))
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
