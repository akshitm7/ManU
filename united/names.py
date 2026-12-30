"""Matching players between sources that spell their names differently."""
import re
import unicodedata

from united.players import SquadPlayer


def plain(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.replace("ø", "o").replace("Ø", "O"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def split_name(web_name: str) -> tuple[str, str]:
    """An initial, if there is one, and the rest: "B.Fernandes" is ("b", "fernandes")."""
    found = re.fullmatch(r"(?:(\w)\.)?\s*(.+)", plain(web_name))
    return found[1] or "", found[2]


def match_names(squad: list[SquadPlayer], full: dict) -> dict:
    """Which squad player each full name belongs to, as key to code. Anyone unclear is left out.

    Players with an initial go first, so that what is left of a shared surname has one owner.
    """
    found: dict = {}
    for p in sorted(squad, key=lambda p: not split_name(p.name)[0]):
        initial, name = split_name(p.name)
        fits = [k for k, v in full.items() if k not in found and re.search(rf"\b{re.escape(name)}\b", plain(v)) and plain(v).startswith(initial)]
        if len(fits) == 1:
            found[fits[0]] = p.code
    return found
