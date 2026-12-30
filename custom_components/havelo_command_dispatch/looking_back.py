"""Sentences about the past."""

from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .home import Home
from .over_time import (
    HOW_LONG,
    HOW_OFTEN,
    STATE_IS,
    WHAT,
    WHEN,
    Asked,
    Time,
    async_read_times,
)
from .past import Verb, called, say_name, verbs_of, wants_on
from .periods import Period, on_day, past_period, say_date, say_length

COUNTED = "no one two three four five six seven eight nine ten".split()
MOST_NAMED = 4


def _times(count: int) -> str:
    return {1: "once", 2: "twice"}.get(count, f"{count} times")


def _clock(when: datetime) -> str:
    when = dt_util.as_local(when)
    return f"{when.hour % 12 or 12}:{when.minute:02} {'AM' if when.hour < 12 else 'PM'}"


def _moment(when: datetime, period: Period | None, now: datetime) -> str:
    """Say a time, with its day if the period has several."""
    if period and not period.is_long:
        return f"at {_clock(when)}"
    return f"{on_day(dt_util.as_local(when), now)} at {_clock(when)}"


def _from_to(time: Time, period: Period, now: datetime) -> str:
    start, end = _clock(time.start), _clock(time.end)
    if period.is_long:
        return f"{_moment(time.start, None, now)}"
    if start[-2:] == end[-2:]:
        start = start[:-3]
    return f"from {start} to {end}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _was(verb: Verb) -> str:
    """Return "was open" for "has been open"."""
    return (
        verb.still.replace("has been", "was")
        .replace("hasn't been", "wasn't")
        .replace("hasn't seen", "didn't see")
    )


def _stayed(verb: Verb) -> str:
    """Return "stayed closed" for "has been closed"."""
    was = _was(verb)
    return was.replace("was ", "stayed ", 1) if was.startswith("was ") else was


def _did(verb: Verb) -> str:
    """Return "opened" for "last opened"."""
    return verb.last.replace("last ", "", 1)


def say_times(
    asked: Asked,
    period: Period,
    verbs: tuple[Verb, Verb],
    on: bool,
    times: list[Time],
    name: str,
    known: str,
) -> str:
    """Answer a question about when or how long one device was some way."""
    now = dt_util.now()
    verb, other = verbs if on else verbs[::-1]
    began = [time for time in times if not time.before]
    subject = _capital(known) if known else name
    said = period.said
    whole = len(times) == 1 and times[0].length >= period.end - period.start
    if period.at:
        at = dt_util.as_utc(period.at)
        then = next((time for time in times if time.start <= at < time.end), None)
        if not then:
            return f"No, it {_was(other)} at {_clock(at)}."
        return f"Yes, it {_was(verb)} {_from_to(then, period, now)}."
    if not times:
        if asked.says(HOW_OFTEN):
            return f"Not once {said}."
        stayed = f"{known or name} {_stayed(other)} {said}"
        yes_or_no = not (asked.says(HOW_LONG) or asked.says(WHEN))
        return f"No, {stayed}." if yes_or_no else f"{_capital(stayed)}."
    if whole:
        if asked.says(HOW_OFTEN) and not began:
            return f"{subject} {_stayed(verb)} {said}."
        return f"{subject} {_was(verb)} the whole time."
    total = sum((time.length for time in times), timedelta())
    if asked.says(HOW_OFTEN):
        if not began:
            return f"Not once {said}. {subject} {_was(verb)} already."
        count = _say_count(began, period, now, "" if asked.period else f" {said}")
        if not known:
            count = f"{name} {_did(verb)} {count[:1].lower() + count[1:]}"
        return f"{count}."
    if asked.says(HOW_LONG):
        start = "It" if known else name
        long = f"{start} {_was(verb)} for {say_length(total)}"
        if len(times) == 1:
            return f"{long}, {_from_to(times[0], period, now)}."
        number = COUNTED[len(times)] if len(times) < len(COUNTED) else len(times)
        return f"{long}, in {number} stretches."
    first = "" if known else f"{name} {_did(verb)} "
    if asked.says(WHEN) and began:
        if len(began) > 4:
            last = _moment(began[-1].start, period, now)
            if period.is_long:
                return f"{_capital(f'{first}{_times(len(began))}')}, last {last}."
            begins = _moment(began[0].start, period, now)
            return f"{_capital(f'{first}{_times(len(began))}')}, first {begins} and last {last}."
        moments = _join([_moment(time.start, period, now) for time in began])
        long = f", for {say_length(began[0].length)}" if len(began) == 1 else ""
        return f"{_capital(first + moments)}{'' if began[0].ongoing else long}."
    if STATE_IS.search(asked.about) or not began:
        if len(times) == 1:
            return f"Yes, {_from_to(times[0], period, now)}."
        return f"Yes, for {say_length(total)} in total."
    if len(began) == 1:
        time = began[0]
        long = "" if time.ongoing else f", for {say_length(time.length)}"
        return f"Yes, {_moment(time.start, period, now)}{long}."
    last = _moment(began[-1].start, period, now)
    return f"Yes, {_times(len(began))}, last {last}."


def _say_count(began: list[Time], period: Period, now: datetime, said: str) -> str:
    """Say how many times, and on which day the most."""
    count = _capital(_times(len(began))) + said
    if len(began) == 1:
        return f"{count}, {_moment(began[0].start, period, now)}"
    if not period.is_long:
        return count
    days = Counter(dt_util.as_local(time.start).date() for time in began)
    (day, most), *rest = days.most_common(2)
    when = on_day(dt_util.start_of_local_day(day), now)
    if not rest:
        return f"{count}, {'both' if most == 2 else 'all'} {when}"
    if most == rest[0][1] or most == 1:
        return count
    return f"{count}, {most} of them {when}"


def _join(parts: list[str]) -> str:
    """Join times, with "at" only once: "at 7:42 AM, 12:15 PM and 5:36 PM"."""
    if all(part.startswith("at ") for part in parts):
        parts = [parts[0], *(part.removeprefix("at ") for part in parts[1:])]
    return " and ".join(filter(None, (", ".join(parts[:-1]), parts[-1])))


def _cut_off(period: Period, since: datetime) -> str:
    """Say how far back the history goes, if that isn't far enough."""
    if since <= period.start + timedelta(hours=1):
        return ""
    date = say_date(dt_util.as_local(since), dt_util.now())
    return f"I can only see back to {date}."


def _with(said: str, more: str) -> str:
    return " ".join(filter(None, (said, more)))


async def async_answer_times(
    hass: HomeAssistant, home: Home, asked: Asked, states: list[State]
) -> str:
    """Answer about devices that are on or off, open or closed. Empty if it can't."""
    if asked.says(WHAT):
        # "What was playing" isn't about when.
        return ""
    about = []
    for state in states:
        verbs, on = verbs_of(state), wants_on(state, asked.about)
        if verbs is None or on is None:
            return ""
        about.append((state, verbs, on))
    now = dt_util.now()
    period = asked.period or replace(
        past_period("past week", now)[0], said="in the past week"
    )
    if not asked.period and asked.says(HOW_LONG):
        # "How long was it open" is about the last time.
        return ""
    found = []
    for state, verbs, on in about:
        read = await async_read_times(hass, state, on, period)
        if isinstance(read, str):
            return read
        found.append((state, verbs, on, *read))
    since = min(since for *_, since in found)
    if since >= period.end:
        return _cut_off(period, since)
    cut = _cut_off(period, since)
    if len(found) == 1:
        state, verbs, on, times, _ = found[0]
        name = say_name(home, state)
        said = say_times(
            asked, period, verbs, on, times, name, called(home, state, asked.text)
        )
        return _with(said, cut)
    return _with(_say_several(home, asked, period, found), cut)


def _say_several(
    home: Home,
    asked: Asked,
    period: Period,
    found: list[tuple[State, tuple[Verb, Verb], bool, list[Time], datetime]],
) -> str:
    """Answer about more than one device, with only those that did it."""
    now = dt_util.now()
    did = [one for one in found if one[3]]
    if not did:
        verb = found[0][1][0 if found[0][2] else 1]
        none = "neither" if len(found) == 2 else f"none of the {len(found)}"
        way = _was(verb) if asked.says(STATE_IS) else _did(verb)
        return f"No, {none} {way} {period.said}."
    home.shown = {one[0].entity_id: one[0] for one in did}
    if len(did) == 1:
        state, verbs, on, times, _ = did[0]
        return say_times(asked, period, verbs, on, times, say_name(home, state), "")
    total = {
        one[0].entity_id: sum((time.length for time in one[3]), timedelta())
        for one in did
    }
    did.sort(
        key=lambda one: (
            total[one[0].entity_id] if asked.says(HOW_LONG) else len(one[3])
        ),
        reverse=True,
    )
    parts = []
    for state, verbs, on, times, _ in did[:MOST_NAMED]:
        verb, name = verbs[0 if on else 1], say_name(home, state)
        if asked.says(HOW_LONG):
            parts.append(
                f"{name} {_was(verb)} for {say_length(total[state.entity_id])}"
            )
        elif asked.says(STATE_IS) and len(times) == 1:
            parts.append(f"{name} {_was(verb)} {_from_to(times[0], period, now)}")
        elif len(times) == 1:
            parts.append(f"{name} {_did(verb)} {_moment(times[0].start, period, now)}")
        else:
            parts.append(f"{name} {_did(verb)} {_times(len(times))}")
    if (more := len(did) - MOST_NAMED) > 0:
        parts.append(f"{more} more did too")
    return f"{', '.join(parts[:-1])} and {parts[-1]}."
