"""Which of two rooms is warmer, or whether one is, from what their sensors say."""

import re

from .looking_back import say_amount
from .others import join

# Which way a comparison goes, and how to say that it's the other way round.
WAYS = {
    1: re.compile(
        r"\b(warmer|hotter|higher|damper|muggier|more (humid\w*|damp|warm|hot)"
        r"|less (cold|cool|dry))\b",
        re.IGNORECASE,
    ),
    -1: re.compile(
        r"\b(colder|cooler|chillier|lower|drier|dryer(?= than)|less (humid\w*|damp|warm|hot)"
        r"|more (cold|cool|dry))\b",
        re.IGNORECASE,
    ),
}
WORDS = {
    "temperature": {1: "warmer", -1: "cooler"},
    "humidity": {1: "more humid", -1: "less humid"},
}
CHOOSES = re.compile(r"\b(which|what|where)\b", re.IGNORECASE)
HOW_MUCH = re.compile(r"\bhow much\b", re.IGNORECASE)
THAN = re.compile(r"\bthan\b", re.IGNORECASE)
ALSO = re.compile(r"\b(and|or)\b", re.IGNORECASE)
OR = re.compile(r"\bor\b(?! not\b)", re.IGNORECASE)


def way_of(text: str) -> int:
    """Return 1 for "warmer", -1 for "colder", and 0 if nothing is compared."""
    return next((way for way, form in WAYS.items() if form.search(text)), 0)


def compare(
    text: str,
    measure: str,
    unit: str,
    places: list[tuple[str, float]],
    usual: str = "",
    now: bool = False,
) -> str:
    """Answer which one is warmer, or whether the first one is, in a few words.

    The numbers are as they are said, so that they add up. If they are averages,
    that has to be said too.
    """
    way = way_of(text)
    if not way or len(places) < 2:
        return ""
    are, was = ("are", "is") if now else ("were", "was")
    same = f"they {are} the same{usual}."
    (name, first), *others = places
    than = THAN.search(text)
    # "Were the den and the hall warmer than the attic" asks about each of them.
    if than and (CHOOSES.search(text) or ALSO.search(text[: than.start()])):
        return ""
    if (
        not HOW_MUCH.search(text)
        and not than
        and (CHOOSES.search(text) or OR.search(text))
    ):
        order = sorted(places, key=lambda place: way * place[1], reverse=True)
        best = [place for place, value in order if value == order[0][1]]
        if len(best) == len(places):
            return same.capitalize()
        if len(best) > 1:
            return f"{_capital(join(best))}{usual}."
        ahead = say_amount(abs(order[0][1] - order[1][1]), unit)
        return f"{_capital(best[0])}, by {ahead}{usual}."
    if not (than or HOW_MUCH.search(text)):
        return ""
    # The one that it has to beat.
    rival, most = max(others, key=lambda place: way * place[1])
    ahead = way * (first - most)
    by = say_amount(abs(first - most), unit)
    if HOW_MUCH.search(text):
        if ahead > 0:
            return f"By {by}{usual}."
        if not ahead:
            return same.capitalize()
        return f"{_capital(name)} {was} {by} {WORDS[measure][-way]}{usual}."
    if ahead > 0:
        return f"Yes, by {'' if len(others) == 1 else 'at least '}{by}{usual}."
    if not ahead:
        return f"No, {same if len(others) == 1 else f'{rival} {was} the same{usual}.'}"
    if len(others) > 1:
        return f"No, {rival} {was} {WORDS[measure][way]}{usual}."
    it = "it's" if now else "it was"
    return f"No, {it} {by} {WORDS[measure][-way]}{usual}."


def compare_with_then(
    text: str, measure: str, unit: str, current: float, average: float
) -> str:
    """Answer whether it is warmer now than it was on average."""
    if not (way := way_of(text)):
        return ""
    ahead = way * (current - average)
    by, said = say_amount(abs(current - average), unit), WORDS[measure]
    if not ahead:
        return "No, it's the same as the average."
    if ahead > 0:
        lead = "" if HOW_MUCH.search(text) else "Yes, "
        return f"{lead}{by} {said[way]} than the average."
    return f"No, it's {by} {said[-way]} than the average."


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]
