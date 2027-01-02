"""What is on the to-do lists, which days it is due, and how to say so."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import State
from homeassistant.util import dt as dt_util

from .calendars import (
    COUNTS,
    MOST_READ_ALOUD,
    Stretch,
    join_all,
    say_clock,
    say_day,
    stretch,
)
from .home import COMMON, Device, words
from .periods import names_time
from .weather import DAY, WEEKDAYS, spans

SHOPPING = set(words("shopping grocery groceries"))
TO_BUY, TO_DO = "things to buy", "things to do"
TASKS = re.compile(
    r"\b(to[- ]?dos?( lists?)?$|to[- ]?do lists?|chores?|tasks?|errands?|(over)?due)\b",
    re.IGNORECASE,
)
# A list called "To-do" isn't named by "what do I need to do".
ANY_LIST = set(words("to do todo list task thing my our the"))
ARTICLES = set("a an the my our your his her their some".split())
# English verbs for chores that don't end in "ed".
DID = dict(
    pair.split(":")
    for pair in "bring:brought build:built buy:bought catch:caught cut:cut do:did"
    " draw:drew drink:drank drive:drove eat:ate feed:fed find:found fly:flew get:got give:gave"
    " go:went grind:ground hang:hung have:had hear:heard hold:held keep:kept lay:laid"
    " leave:left lend:lent light:lit make:made meet:met pay:paid put:put read:read"
    " ring:rang run:ran see:saw sell:sold send:sent set:set sew:sewed shut:shut"
    " speak:spoke spend:spent sweep:swept take:took teach:taught tell:told throw:threw"
    " wake:woke wash:washed wind:wound write:wrote".split()
)
# "I haven't called the plumber" changes nothing on a list, but "don't let me forget
# to call the plumber" does.
NOT_YET = re.compile(
    r"\b(not|never|cannot|\w+n['’]t"
    r"|(do|does|did|is|are|was|were|has|have|had|ca|wo|could|would|should)nt)\b"
    r"(?!\s+let\s+(me|us)\s+forget\b)",
    re.IGNORECASE,
)
# "I need the car washed" is still to do.
WANTS = re.compile(
    r"\b(needs?|wants?|should|must|have to|has to|got to|gotta|gonna|going to|will|would"
    r"|please)\b|['’](ll|d)\b",
    re.IGNORECASE,
)
SAYS_DONE = re.compile(
    rf"^(?!.*{NOT_YET.pattern})(?!.*({WANTS.pattern}))(?=.*\b(i|we)\b|.*\b(i|we)['’])"
    rf".*\b(\w+ed|{'|'.join(DID.values())})\b",
    re.IGNORECASE,
)
REMINDS = re.compile(r"\bremind(er)?\b", re.IGNORECASE)
# What comes before the thing itself when they want to be reminded of it.
NOT_TO_FORGET = re.compile(
    r"^.*?\b(?:remind|remember|forget)\b.*?\bto\b\s+", re.IGNORECASE
)
# "We ran out of milk" and "I used the last of the soap" call for more.
SPENT = re.compile(r"\b(out of|last of|no more|none left)\b", re.IGNORECASE)
NOT_LISTED = "I didn't find that on your lists."
LONG = re.compile(r"\b(week|month)\b", re.IGNORECASE)
WEEK = timedelta(days=7)


@dataclass(frozen=True)
class Item:
    """One thing on one list."""

    summary: str
    uid: str
    due: datetime | None = None
    has_time: bool = False
    done: bool = False

    @property
    def key(self) -> str:
        """Return what Home Assistant finds it by."""
        return self.uid or self.summary

    def is_same(self, said: str) -> bool:
        """Whether this is what they said, in any case or number."""
        own, meant = (
            sorted(word for word in words(text) if word not in ARTICLES)
            for text in (self.summary, said)
        )
        return own == meant


@dataclass
class Shown:
    """What an app that shows lists gets, next to the words."""

    entity_ids: list[str]
    added: list[str] = field(default_factory=list)
    # These were on the list already, checked off.
    reopened: list[str] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)
    days: Stretch | None = None

    def given(self) -> dict[str, Any]:
        """Return it without what is empty."""
        found = {
            "entity_ids": self.entity_ids,
            "added": self.added,
            "reopened": self.reopened,
            "checked": self.checked,
        }
        if self.days:
            found["start"] = self.days.start.isoformat()
            found["end"] = self.days.end.isoformat()
        return {key: value for key, value in found.items() if value}


def read(found: Iterable[dict[str, Any]]) -> list[Item]:
    """Read a list's items. Something due on a day has no time."""
    items = []
    for given in found:
        text = str(given.get("due") or "")
        due, has_time = None, False
        if len(text) == 10:
            if day := dt_util.parse_date(text):
                due = dt_util.start_of_local_day(day)
        elif moment := dt_util.parse_datetime(text):
            due, has_time = dt_util.as_local(moment), True
        items.append(
            Item(
                str(given.get("summary") or "").strip(),
                str(given.get("uid") or ""),
                due,
                has_time,
                given.get("status") == "completed",
            )
        )
    return [item for item in items if item.summary]


def is_for_shopping(device: Device | State) -> bool:
    """Whether this is where the groceries go."""
    return bool(SHOPPING & set(words(device.name)))


def is_named(device: Device, text: str) -> bool:
    """Whether they mean this list, and don't just say "to do"."""
    return not set(words(device.name)) <= ANY_LIST or "list" in words(text)


def wants_reminder(text: str, for_shopping: bool) -> bool:
    """Whether they expect more than to find it on a list."""
    if not REMINDS.search(text):
        return False
    # A shopping list is read at the store, so that is reminder enough.
    return not for_shopping or names_time(text) or bool(DAY.search(text.lower()))


def days_asked(text: str, now: datetime) -> Stretch | None:
    """Work out which days they ask about, or nothing when it's about all of it."""
    if not (LONG.search(text) or spans(text, "now", now)):
        return None
    asked = stretch(text, "now", now)
    start = dt_util.start_of_local_day(asked.start)
    end = asked.end
    if asked.one_day:
        end = start + timedelta(days=1)
    elif asked.said == "this week":
        # On a Saturday they don't mean only the weekend.
        end = start + WEEK
    # Not midnight plus some hours, as the clock may change.
    end = dt_util.start_of_local_day((end - timedelta(seconds=1)).date() + timedelta(1))
    return replace(asked, start=start, end=end)


def from_today(last: datetime, now: datetime) -> Stretch:
    """Return every day until the last one that something is due."""
    start = dt_util.start_of_local_day(now.date())
    end = dt_util.start_of_local_day(last.date() + timedelta(days=1))
    return Stretch(start, end, "on your lists", False)


def _due_ago(due: datetime, now: datetime) -> str:
    days = (now.date() - due.date()).days
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"on {WEEKDAYS[due.weekday()].capitalize()}"
    return f"on {due:%B} {due.day}"


def _count(count: int) -> str:
    return COUNTS[count] if count < len(COUNTS) else str(count)


def _things(count: int) -> str:
    return f"{_count(count)} {'thing' if count == 1 else 'things'}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _say(item: Item, now: datetime, asked: Stretch) -> str:
    if not item.due:
        return item.summary
    at = f" at {say_clock(item.due)}" if item.has_time else ""
    day = "" if asked.one_day else f" {say_day(item.due, now)}"
    return f"{item.summary}{day}{at}"


def answer_days(items: Iterable[Item], asked: Stretch, now: datetime) -> str:
    """Say what there is to do: what is overdue, then those days, then any time."""
    today = dt_util.start_of_local_day(now.date())
    from_today = asked.start <= today < asked.end
    items = [item for item in items if not item.done]
    due = sorted((item for item in items if item.due), key=lambda item: item.due)
    late = [item for item in due if from_today and item.due < today]
    dated = [item for item in due if asked.start <= item.due < asked.end]
    if asked.days:
        dated = [
            i for i in dated if any(p.start.date() == i.due.date() for p in asked.days)
        ]
    rest = [*dated, *(item for item in items if from_today and not item.due)]
    if not late and not rest:
        return f"Nothing to do {asked.said}."
    overdue = ""
    if len(late) == 1:
        overdue = f"{late[0].summary} was due {_due_ago(late[0].due, now)}"
    elif late:
        overdue = f"{_things(len(late)).lower()} are overdue"
    todays = [item for item in dated if item.due < today + timedelta(days=1)]
    if len(late) + len(rest) > MOST_READ_ALOUD and not asked.one_day:
        parts = [overdue] if overdue else []
        if from_today and len(todays) == 1:
            parts.append(f"{todays[0].summary} is for today")
        elif from_today and todays:
            parts.append(f"{_things(len(todays)).lower()} are for today")
        if parts:
            total = _things(len(late) + len(rest))
            return f"{total}. {_capital(', and '.join(parts))}."
    said = [_say(item, now, asked) for item in rest[:MOST_READ_ALOUD]]
    if len(rest) > MOST_READ_ALOUD:
        said.append(f"{len(rest) - MOST_READ_ALOUD} more")
    parts = [f"{_capital(overdue)}."] if overdue else []
    if rest:
        parts.append(f"{_things(len(rest))} {asked.said}: {join_all(said)}.")
    return " ".join(parts)


def answer_all(name: str, items: list[Item]) -> str:
    """Read out one whole list."""
    left = [item.summary for item in items if not item.done]
    if not left:
        return f"{name} is empty."
    said = left[:10] + ([f"{len(left) - 10} more"] if len(left) > 10 else [])
    return f"{name}: {join_all(said)}."


def find(items: list[Item], said: str) -> Item | None:
    """Find what they said, also when the list says "Coffee beans" for "coffee"."""
    meant = set(words(said))
    return next((i for i in items if i.is_same(said)), None) or next(
        (i for i in items if meant and meant <= set(words(i.summary))), None
    )


def find_done(items: Iterable[Item], text: str) -> list[Item]:
    """Find what they say they did: "Call the plumber" in "I called the plumber"."""
    said = set(words(text)) - ARTICLES
    found: dict[str, tuple[Item, int]] = {}
    for item in items:
        named = [word for word in words(item.summary) if word not in ARTICLES]
        verb, *rest = named or [""]
        known = len(said & set(rest) - COMMON) or len(said & set(rest)) // 2
        if known and _did(verb) & said:
            best = found.get(verb)
            if not best or known > best[1]:
                found[verb] = (item, known)
    return [item for item, _ in found.values()]


def without_asking(item: str) -> str:
    """Return "call grandma" for "remind me to call grandma"."""
    return NOT_TO_FORGET.sub("", item) or item


def in_their_words(item: str, text: str) -> str:
    """Return "book the dentist" for the "book dentist" that the AI made of it."""
    said, own = re.findall(r"[\w'’-]+", text), words(item)
    at = [i for i, word in enumerate(said) if set(words(word)) & set(own)]
    if not at or words(said[at[0]]) != own[:1] or at[-1] - at[0] > len(own) + 1:
        return item
    return " ".join(said[at[0] : at[-1] + 1])


def was_done(item: str, text: str) -> bool | None:
    """Whether they did this or still have to, or None if they didn't say it."""
    said = set(words(text)) - ARTICLES
    verb, *rest = [word for word in words(item) if word not in ARTICLES] or [""]
    if not rest or len(said & set(rest)) * 2 < len(rest):
        return None
    if SAYS_DONE.search(text) and (verb.endswith("ed") or verb in DID.values()):
        return True
    if verb in said or WANTS.search(text):
        return False
    return True if _did(verb) & said else None


def is_other_deed(item: str, text: str) -> bool:
    """Whether they did something else: "I paid the plumber", not "called"."""
    verb, *rest = [word for word in words(item) if word not in ARTICLES] or [""]
    return bool(rest and SAYS_DONE.search(text)) and not (
        (_did(verb) | {verb}) & set(words(text))
    )


def is_about(item: str, text: str) -> bool:
    """Whether they name all that this is about, whatever they did with it."""
    _, *rest = [word for word in words(item) if word not in ARTICLES] or [""]
    return bool(set(rest) - COMMON) and set(rest) <= set(words(text))


def as_done(item: str) -> str:
    """Return "I called the plumber" for "Call the plumber"."""
    verb, _, rest = item.partition(" ")
    verb = verb.lower()
    return f"I {DID.get(verb) or verb.removesuffix('e') + 'ed'} {rest}"


def _did(verb: str) -> set[str]:
    """Return how a verb looks once it's done."""
    if verb in DID:
        return {DID[verb]}
    short = verb.removesuffix("e")
    return {f"{short}ed", f"{verb}{verb[-1:]}ed", f"{verb.removesuffix('y')}ied"}


def _is_one(names: list[str]) -> bool:
    """Whether it takes "is": "milk" does, and "eggs" doesn't."""
    return len(names) == 1 and not re.search(r"[^sui]s$", names[0].lower())


def say_added(added: list[str], known: list[str], name: str) -> str:
    """Say what is new on a list, and what was on it already."""
    if not added:
        verb = "is" if _is_one(known) else "are"
        return f"{_capital(join_all(known))} {verb} already on {name}."
    said = f"Added {join_all(added)}."
    if known:
        verb = "was" if _is_one(known) else "were"
        said += f" {_capital(join_all(known))} {verb} already on it."
    return said


def say_checked(done: list[str], missing: list[str], left: int, name: str) -> str:
    """Say what is checked off, and how much is left."""
    if not done:
        return f"I didn't find {join_all(missing, 'or')} on {name}."
    said = f"Checked off {join_all(done)}. {left or 'Nothing'} left."
    if missing:
        said += f" I didn't find {join_all(missing, 'or')}."
    return said
