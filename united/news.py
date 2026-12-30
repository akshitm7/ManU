"""United's news: headlines and links only, the club's own first."""
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from united.names import plain, split_name
from united.players import SquadPlayer
from united.sources import BadPayload, strict

CLUB_SITE = "https://www.manutd.com/en/news/listing/mens-news"
ESPN_NEWS = "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/news?team=360&limit=50"
FEEDS = {
    "BBC Sport": "https://feeds.bbci.co.uk/sport/football/teams/manchester-united/rss.xml",
    "The Guardian": "https://www.theguardian.com/football/manchester-united/rss",
    "Sky Sports": "https://www.skysports.com/rss/11667",
}
KEEP = timedelta(days=30)
_KNOWN_AS = {"B.Fernandes": "bruno"}
_AGO = re.compile(r"(\d+|an?) (minute|hour|day|week)s? ago")


@dataclass(frozen=True)
class Story:
    link: str
    title: str
    source: str
    official: bool
    at: datetime | None


def _story(link: str, title: str, source: str, official: bool, at: datetime | None) -> Story | None:
    """None unless it is a web page with a headline. Tracking codes are dropped, so a link identifies its story."""
    parts, title = urlsplit(link.strip()), " ".join(title.split())
    if parts.scheme not in ("http", "https") or not parts.netloc or not title:
        return None
    return Story(f"{parts.scheme}://{parts.netloc}{parts.path}", title, source, official, at)


def _some(stories: list[Story | None]) -> list[Story]:
    found = [s for s in stories if s]
    if not found:
        raise BadPayload("no stories")
    return found


class _Cards(HTMLParser):
    """Reads the link, date and heading of every article card."""
    _FIELDS = {"publish-date": "ago", "heading": "title"}

    def __init__(self):
        super().__init__()
        self.cards: list[dict] = []
        self.field, self.depth = "", 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        mark = a.get("data-testid")
        if mark == "article-card":
            self.cards.append({"link": "", "ago": "", "title": ""})
        elif self.cards and mark == "article-card__floating-link":
            self.cards[-1]["link"] = a.get("href") or ""
        elif self.cards and mark in self._FIELDS:
            self.field, self.depth = self._FIELDS[mark], 0
        if self.field and tag not in ("img", "br", "source", "input"):
            self.depth += 1

    def handle_endtag(self, tag):
        if self.field:
            self.depth -= 1
            if self.depth <= 0:
                self.field = ""

    def handle_data(self, data):
        if self.field:
            self.cards[-1][self.field] += data


@strict
def parse_club(raw: bytes, now: datetime) -> list[Story]:
    page = _Cards()
    page.feed(raw.decode("utf-8"))

    def at(text: str) -> datetime | None:
        ago = _AGO.search(text)
        return now - timedelta(**{ago[2] + "s": int(ago[1]) if ago[1].isdigit() else 1}) if ago else None

    return _some([_story(urljoin(CLUB_SITE, c["link"]), c["title"], "Manchester United", True, at(c["ago"])) for c in page.cards])


@strict
def parse_rss(raw: bytes, source: str) -> list[Story]:
    try:
        items = ET.fromstring(raw).iter("item")
    except ET.ParseError as e:
        raise BadPayload(f"not a news feed: {e}") from e

    def at(text: str | None) -> datetime | None:
        try:
            found = parsedate_to_datetime(text or "")
        except ValueError:
            return None
        return found if found.tzinfo else found.replace(tzinfo=timezone.utc)

    return _some([_story(i.findtext("link") or "", i.findtext("title") or "", source, False, at(i.findtext("pubDate"))) for i in items])


@strict
def parse_espn(raw: bytes) -> list[Story]:
    return _some([_story(a["links"].get("web", {}).get("href", ""), a["headline"], "ESPN", False, datetime.fromisoformat(a["published"]))
                  for a in json.loads(raw)["articles"]])


def about(title: str, squad: list[SquadPlayer], full: dict[int, str]) -> list[int]:
    """Codes of the players named in a headline. A shared surname needs the first name too."""
    text = plain(title)
    # Names are capitalised, which tells Heaven the player from heaven.
    names = {plain(w) for w in re.findall(r"\b[^\W\d_a-z]\w*", title)}
    surnames = Counter(split_name(p.name)[1] for p in squad)
    found = []
    for p in squad:
        surname = split_name(p.name)[1]
        wanted = plain(full.get(p.code, "")) if surnames[surname] > 1 else surname
        named = bool(wanted) and re.search(rf"\b{re.escape(wanted)}\b", text) and wanted.split()[-1] in names
        if named or _KNOWN_AS.get(p.name) in names:
            found.append(p.code)
    return found
