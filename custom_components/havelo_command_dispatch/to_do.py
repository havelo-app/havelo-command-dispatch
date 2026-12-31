"""What is on the to-do lists, which days it is due, and how to say so."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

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
from .home import Device, words
from .weather import WEEKDAYS, spans

SHOPPING = set(words("shopping grocery groceries"))
TO_BUY, TO_DO = "things to buy", "things to do"
TASKS = re.compile(
    r"\b(to[- ]?dos?( lists?)?$|to[- ]?do lists?|chores?|tasks?|errands?|(over)?due)\b",
    re.IGNORECASE,
)
# A list called "To-do" isn't named by "what do I need to do".
ANY_LIST = set(words("to do todo list task thing my our the"))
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
        return sorted(words(self.summary)) == sorted(words(said))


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


def is_for_shopping(device: Device) -> bool:
    """Whether this is where the groceries go."""
    return bool(SHOPPING & set(words(device.name)))


def is_named(device: Device, text: str) -> bool:
    """Whether they mean this list, and don't just say "to do"."""
    return not set(words(device.name)) <= ANY_LIST or "list" in words(text)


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
