"""Answers about what is on the calendars, for any calendar in Home Assistant."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .home import COMMON, words
from .weather import WEEKDAYS, Span, say_days, spans

NEXT = re.compile(
    r"\bnext (events?|appointments?|meetings?|thing|one|up)\b|\b(up next|next on)\b",
    re.IGNORECASE,
)
WHEN_IS = re.compile(r"\bwhen\b|\bwhat (time|day|date)\b", re.IGNORECASE)
BEFORE = re.compile(
    r"\b(yesterday|last (night|week|month|year|(mon|tues|wednes|thurs|fri|satur|sun)day))\b",
    re.IGNORECASE,
)
# Words about plans in general. Any other word may be in an event's name.
ABOUT_PLANS = set(
    words(
        "calendar agenda appointment event meeting schedule scheduled plan planned free busy"
        " anything something nothing next upcoming coming happening going today tonight"
        " tomorrow week weekend month morning afternoon evening later date many much"
        " tell know check see show read there here got been about after before until"
    )
) | set(WEEKDAYS)
COUNTS = "No One Two Three Four Five Six Seven Eight Nine".split()
MOST_READ_ALOUD = 5
SOON, FAR = timedelta(days=90), timedelta(days=366)


@dataclass(frozen=True)
class Stretch:
    """The days they ask about, and how to say them."""

    start: datetime
    end: datetime
    said: str
    one_day: bool
    # Several days that they named, which may have others between them.
    days: tuple[Span, ...] = ()

    def has(self, event: "Event") -> bool:
        """Whether an event is on one of these days."""
        return any(
            event.start < part.end and event.end > part.start
            for part in self.days or (self,)
        )


@dataclass(frozen=True)
class Event:
    """One event on one calendar."""

    calendar_id: str
    calendar_name: str
    summary: str
    start: datetime
    end: datetime
    all_day: bool
    # As Home Assistant gave it, for apps that show it.
    given: dict[str, Any]

    def shown(self) -> dict[str, Any]:
        """Return it for an app that shows events next to the words."""
        kept = ("summary", "start", "end", "location")
        return {
            "calendar_id": self.calendar_id,
            "calendar_name": self.calendar_name,
            **{key: self.given[key] for key in kept if self.given.get(key)},
        }


def read(calendar_id: str, name: str, found: Iterable[dict[str, Any]]) -> list[Event]:
    """Read one calendar's events. An all-day event has dates without a time."""
    events = []
    for given in found:
        moments = []
        for key in ("start", "end"):
            text = str(given.get(key) or "")
            if day := dt_util.parse_date(text) if len(text) == 10 else None:
                moments.append(dt_util.start_of_local_day(day))
            elif moment := dt_util.parse_datetime(text):
                moments.append(dt_util.as_local(moment))
        if len(moments) == 2:
            summary = str(given.get("summary") or "Something").strip()
            all_day = len(str(given["start"])) == 10
            events.append(Event(calendar_id, name, summary, *moments, all_day, given))
    return events


def say_clock(when: datetime) -> str:
    """Say a time without its day."""
    if not when.minute and when.hour in (0, 12):
        return "noon" if when.hour else "midnight"
    minutes = f":{when.minute:02}" if when.minute else ""
    return f"{(when.hour - 1) % 12 + 1}{minutes} {'AM' if when.hour < 12 else 'PM'}"


def say_day(when: datetime, now: datetime) -> str:
    """Say a day that is still to come."""
    away = (when.date() - now.date()).days
    if away in (0, 1):
        return ("today", "tomorrow")[away]
    if 1 < away < 7:
        return f"on {WEEKDAYS[when.weekday()].capitalize()}"
    year = f", {when.year}" if when.year != now.year and abs(away) > 180 else ""
    return f"on {when:%B} {when.day}{year}"


def say_moment(when: datetime, now: datetime) -> str:
    """Say a time, with its day unless that is today."""
    if when.date() == now.date():
        return f"at {say_clock(when)}"
    return f"{say_day(when, now)} at {say_clock(when)}"


def stretch(text: str, guess: str, now: datetime) -> Stretch:
    """Work out which days they ask about. Without any, it's the coming week."""
    said = text.lower()
    today = dt_util.start_of_local_day(now.date())

    def midnight(days: int) -> datetime:
        return dt_util.start_of_local_day(now.date() + timedelta(days=days))

    if "next week" in said:
        monday = 7 - now.weekday()
        return Stretch(midnight(monday), midnight(monday + 7), "next week", False)
    if re.search(r"\bweek\b", said) and "weekend" not in said:
        # On a Sunday, this week is the one about to start.
        left = 7 - now.weekday() if now.weekday() < 6 else 8
        return Stretch(now, midnight(left), "this week", False)
    if re.search(r"\bmonth\b", said):
        return Stretch(now, midnight(31), "in the next month", False)
    asked = spans(text, "today" if guess == "now" and "today" in said else guess, now)
    if not asked:
        return Stretch(now, midnight(8), "in the next week", False)
    first, last = asked[0], asked[-1]
    if len(asked) == 1:
        # What began this morning is still on today's calendar.
        start = first.start if first.start > today else now
        return Stretch(start, first.end, first.said, True)
    if len(asked) == 2 and ("weekend" in said or guess == "weekend"):
        return Stretch(first.start, last.end, "this weekend", False)
    if len(asked) == 5 and (guess == "next few days" or re.search(r"\bdays\b", said)):
        return Stretch(first.start, last.end, "in the next few days", False)
    named = say_days(asked, "and")
    return Stretch(first.start, last.end, named, False, tuple(asked))


def _say(event: Event, now: datetime, asked: Stretch | None) -> str:
    """Say one event, without a day that they named themselves."""
    begun = event.start < now
    if event.all_day:
        if asked and asked.one_day:
            return f"{event.summary} all day"
        first = max(event.start, asked.start if asked else now)
        return f"{event.summary} {say_day(first, now)}"
    if begun:
        return f"{event.summary} until {say_moment(event.end, now).removeprefix('at ')}"
    if asked and asked.one_day:
        return f"{event.summary} at {say_clock(event.start)}"
    return f"{event.summary} {say_day(event.start, now)} at {say_clock(event.start)}"


def join_all(said: list[str], word: str = "and") -> str:
    """Join for speech, and keep what is said twice."""
    return f" {word} ".join(filter(None, (", ".join(said[:-1]), said[-1])))


def _in_order(events: Iterable[Event]) -> list[Event]:
    """Sort events, and keep one of those that several calendars share."""
    order = sorted(events, key=lambda event: (event.start, not event.all_day))
    once = {(event.summary.lower(), event.start): event for event in reversed(order)}
    return [event for event in order if event in once.values()]


def telling(text: str, names: Iterable[str]) -> set[str]:
    """Return the words that may be in the name of the event they mean."""
    known = {word for name in names for word in words(name)}
    return set(words(text)) - COMMON - ABOUT_PLANS - known


def _matching(events: list[Event], said: set[str]) -> list[Event]:
    """Return the events that share the most words with what they said."""

    def shared(event: Event) -> int:
        own = words(event.summary)
        return sum(
            any(
                word == other
                or (min(len(word), len(other)) > 3 and other.startswith(word))
                for other in own
            )
            for word in said
        )

    most = max(map(shared, events), default=0)
    return [event for event in events if most and shared(event) == most]


def looks_for_one(text: str) -> bool:
    """Whether they ask when something is, and not what is on some day."""
    return bool(WHEN_IS.search(text) or NEXT.search(text))


def answer_when(
    text: str, events: Iterable[Event], names: list[str], now: datetime
) -> tuple[str, list[Event]] | None:
    """Say when an event is: the one they name, or else the next one."""
    events = [event for event in _in_order(events) if event.end > now]
    if said := telling(text, names):
        if not (events := _matching(events, said)):
            return None
        event = events[0]
        when = _say(event, now, None).removeprefix(event.summary).strip()
        # "Dentist until 3 PM" is about one that has begun.
        verb = "is on" if when.startswith("until") else "is"
        return f"{event.summary} {verb} {when}.", [event]
    events = [e for e in events if e.start > now and not e.all_day] or events
    if not events:
        return None
    return f"Next is {_say(events[0], now, None)}.", events[:1]


def answer_days(
    text: str, events: Iterable[Event], names: list[str], asked: Stretch, now: datetime
) -> tuple[str, list[Event]]:
    """Say what is on, or only the events they ask for."""
    events = [event for event in _in_order(events) if asked.has(event)]
    events = _matching(events, telling(text, names)) or events
    if not events:
        said = say_days(list(asked.days), "or") if asked.days else asked.said
        return f"Nothing is on the calendar {said}.", []
    count, more = len(events), len(events) - MOST_READ_ALOUD
    said = [_say(event, now, asked) for event in events[:MOST_READ_ALOUD]]
    if more > 0:
        said.append(f"{more} more")
    how_many = COUNTS[count] if count < len(COUNTS) else str(count)
    noun = "event" if count == 1 else "events"
    return f"{how_many} {noun} {asked.said}: {join_all(said)}.", events
