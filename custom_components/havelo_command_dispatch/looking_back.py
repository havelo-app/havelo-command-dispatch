"""Sentences about the past, and what an app needs to draw the same."""

import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .home import Home
from .over_time import (
    ADDS_UP,
    AVERAGE,
    FIRST,
    HIGH,
    HOW_LONG,
    HOW_OFTEN,
    LAST,
    LIMIT,
    LOW,
    STATE_IS,
    WHAT,
    WHEN,
    Asked,
    Points,
    Source,
    Time,
    async_read,
    async_read_times,
    look_up_numbers,
    look_up_totals,
)
from .past import NOT_KEPT, Verb, called, say_name, states_of, verbs_of, wants_on
from .periods import (
    Period,
    around,
    day_of,
    on_day,
    past_period,
    say_clock,
    say_date,
    say_length,
)

COUNTED = "no one two three four five six seven eight nine ten".split()
MOST_POINTS = 200
MOST_TIMES = 500
MOST_NAMED = 4


def say_often(count: int) -> str:
    return {1: "once", 2: "twice"}.get(count, f"{count} times")


def at_moment(when: datetime, period: Period | None, now: datetime) -> str:
    """Say a time, with its day if the period has several."""
    if period and not period.is_long:
        return f"at {say_clock(when)}"
    return f"{on_day(dt_util.as_local(when), now)} at {say_clock(when)}"


def _from_to(time: Time, period: Period, now: datetime) -> str:
    start, end = say_clock(time.start), say_clock(time.end)
    if period.is_long:
        return f"{at_moment(time.start, None, now)}"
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


def say_did(verb: Verb) -> str:
    """Return "opened" for "last opened"."""
    return verb.last.replace("last ", "", 1)


def _the_one(asked: Asked, times: list[Time]) -> Time | None:
    """Return the only time they ask for, if that is the first or the last."""
    began = [time for time in times if not time.before]
    if not (began and asked.says(WHEN)):
        return None
    if asked.says(LAST):
        return began[-1]
    return began[0] if asked.says(FIRST) else None


def _say_one(
    asked: Asked, period: Period, verb: Verb, on: bool, time: Time, name: str
) -> str:
    """Say that time: "last opened at 6:22 PM", or "at 6:22 PM" without a name."""
    moment = at_moment(time.start, period, dt_util.now())
    if name:
        did = verb.last if asked.says(LAST) else verb.last.replace("last", "first", 1)
        moment = f"{name} {did} {moment}"
    # How long a door was closed says nothing about when it closed.
    ended = on and time.end < dt_util.as_utc(period.end)
    return f"{moment}, for {say_length(time.length)}" if ended else moment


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
    # "When were the garage door openings" isn't about how many.
    often = asked.says(HOW_OFTEN) and not asked.says(WHEN)
    whole = len(times) == 1 and times[0].length >= period.end - period.start
    if period.at:
        at = dt_util.as_utc(period.at)
        then = next((time for time in times if time.start <= at < time.end), None)
        if not then:
            return f"No, it {_was(other)} at {say_clock(at)}."
        return f"Yes, it {_was(verb)} {_from_to(then, period, now)}."
    if not times:
        if often:
            return f"Not once {said}."
        stayed = f"{known or name} {_stayed(other)} {said}"
        yes_or_no = not (asked.says(HOW_LONG) or asked.says(WHEN))
        return f"No, {stayed}." if yes_or_no else f"{_capital(stayed)}."
    if whole:
        if often and not began:
            return f"{subject} {_stayed(verb)} {said}."
        return f"{subject} {_was(verb)} the whole time."
    if one := _the_one(asked, times):
        only = _say_one(asked, period, verb, on, one, "" if known else name)
        return f"{_capital(only)}."
    total = sum((time.length for time in times), timedelta())
    if often:
        if not began:
            return f"Not once {said}. {subject} {_was(verb)} already."
        count = say_count(began, period, now, "" if asked.period else f" {said}")
        if not known:
            count = f"{name} {say_did(verb)} {count[:1].lower() + count[1:]}"
        return f"{count}."
    if asked.says(HOW_LONG):
        start = "It" if known else name
        long = f"{start} {_was(verb)} for {say_length(total)}"
        if len(times) == 1:
            return f"{long}, {_from_to(times[0], period, now)}."
        number = COUNTED[len(times)] if len(times) < len(COUNTED) else len(times)
        return f"{long}, in {number} stretches."
    first = "" if known else f"{name} {say_did(verb)} "
    if asked.says(WHEN) and began:
        if len(began) > 4:
            last = at_moment(began[-1].start, period, now)
            if period.is_long:
                return f"{_capital(f'{first}{say_often(len(began))}')}, last {last}."
            begins = at_moment(began[0].start, period, now)
            return f"{_capital(f'{first}{say_often(len(began))}')}, first {begins} and last {last}."
        moments = join_moments([at_moment(time.start, period, now) for time in began])
        long = f", for {say_length(began[0].length)}" if len(began) == 1 else ""
        return f"{_capital(first + moments)}{'' if began[0].ongoing else long}."
    if STATE_IS.search(asked.about) or not began:
        if len(times) == 1:
            return f"Yes, {_from_to(times[0], period, now)}."
        return f"Yes, for {say_length(total)} in total."
    if len(began) == 1:
        time = began[0]
        long = "" if time.ongoing else f", for {say_length(time.length)}"
        return f"Yes, {at_moment(time.start, period, now)}{long}."
    last = at_moment(began[-1].start, period, now)
    return f"Yes, {say_often(len(began))}, last {last}."


def say_count(began: list[Time], period: Period, now: datetime, said: str) -> str:
    """Say how many times, and on which day the most."""
    count = _capital(say_often(len(began))) + said
    if len(began) == 1:
        return f"{count}, {at_moment(began[0].start, period, now)}"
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


def join_moments(parts: list[str]) -> str:
    """Join times, with "at" only once: "at 7:42 AM, 12:15 PM and 5:36 PM"."""
    if all(part.startswith("at ") for part in parts):
        parts = [parts[0], *(part.removeprefix("at ") for part in parts[1:])]
    return " and ".join(filter(None, (", ".join(parts[:-1]), parts[-1])))


@dataclass(frozen=True)
class Numbers:
    """What a sensor did over a period."""

    points: Points
    low: tuple[datetime, float]
    high: tuple[datetime, float]
    average: float


def sum_up(points: Points, end: datetime) -> Numbers | None:
    """Find the lowest, the highest and the average, by how long each lasted."""
    known = [(when, value) for when, value in points if value is not None]
    if not known:
        return None
    weights = total = 0.0
    for (when, value), (until, _) in pairwise([*points, (end, None)]):
        if value is not None:
            lasted = max((until - when).total_seconds(), 0)
            weights += lasted
            total += value * lasted
    average = total / weights if weights else known[-1][1]
    low = min(known, key=lambda point: point[1])
    return Numbers(points, low, max(known, key=lambda point: point[1]), average)


def _value_at(found: Numbers, at: datetime) -> float | None:
    before = [value for when, value in found.points if when <= dt_util.as_utc(at)]
    return before[-1] if before else None


def as_said(value: float, unit: str) -> float:
    """Round it the way it is said."""
    return round(value, 0 if unit == "%" or abs(value) >= 1000 else 1)


def _bare(value: float, unit: str) -> str:
    return f"{as_said(value, unit):,.1f}".removesuffix(".0")


def say_amount(value: float, unit: str) -> str:
    """Return "70.6 °F" or "44%"."""
    return f"{_bare(value, unit)}{unit if unit in ('%', '°') else f' {unit}' if unit else ''}"


def say_numbers(
    asked: Asked, period: Period, source: Source, found: Numbers, name: str
) -> str:
    """Answer a question about how high or low something was."""
    now, unit, place = dt_util.now(), source.unit, source.place
    subject = name or "it"
    start = f"{_capital(subject)} "

    def extreme(way: str, point: tuple[datetime, float]) -> str:
        when = at_moment(point[0], period, now)
        return f"{way} to {say_amount(point[1], unit)}{place} {when}"

    if period.at:
        value = _value_at(found, period.at)
        if value is None:
            return "I don't have a reading from then."
        return f"{start}was {say_amount(value, unit)}{place} at {say_clock(period.at)}."
    limit = LIMIT.search(asked.about)
    if limit and asked.says(HOW_LONG):
        below = limit["how"].lower() in ("below", "under")
        value, end = float(limit["number"]), dt_util.as_utc(period.end)
        lasted = sum(
            (
                until - when
                for (when, one), (until, _) in pairwise([*found.points, (end, None)])
                if one is not None and (one < value if below else one > value)
            ),
            timedelta(),
        )
        long = f"for {say_length(lasted)}" if lasted else f"never {period.said}"
        if name:
            return f"{start}was {long}."
        return f"{_capital(long.removeprefix('for '))}{' in total' if lasted else ''}."
    got_up = extreme("got up", found.high)
    got_down = extreme("got down", found.low)
    if limit:
        value = float(limit["number"])
        if limit["how"].lower() in ("below", "under"):
            yes = found.low[1] < value
            return f"{'Yes' if yes else 'No'}, {subject} {got_down}."
        yes = found.high[1] > value or (
            found.high[1] == value and limit["how"].lower() not in ("above", "over")
        )
        return f"{'Yes' if yes else 'No'}, {subject} {got_up}."
    low, high = _bare(found.low[1], unit), _bare(found.high[1], unit)
    if low == high:
        return f"{start}stayed at {say_amount(found.high[1], unit)}{place}."
    if asked.says(AVERAGE):
        return f"{start}was {say_amount(found.average, unit)}{place} on average."
    if asked.says(HIGH):
        return f"{start}{got_up}."
    if asked.says(LOW):
        return f"{start}{got_down}."
    first = f"{low}%" if unit == "%" else low
    middle = say_amount(found.average, unit)
    between = f"between {first} and {say_amount(found.high[1], unit)}{place}"
    was = f"{start}was {between}" if name else _capital(between)
    return f"{was}, and {middle} on average."


def say_total(
    period: Period, unit: str, bars: list[tuple[datetime, float]], name: str
) -> str:
    """Say how much was used, and on which day the most."""
    now, total = dt_util.now(), sum(amount for _, amount in bars)
    said = f"{f'{_capital(name)} used ' if name else ''}{say_amount(total, unit)}"
    if not round(total, 2):
        return (
            f"{f'{_capital(name)} used nothing' if name else 'Nothing'} {period.said}."
        )
    if period.is_long and len(bars) > 1:
        day, most = max(bars, key=lambda bar: bar[1])
        when = on_day(dt_util.as_local(day), now)
        if most > total * 0.9:
            return f"{said}, almost all of it {when}."
        if most > total / 2:
            return f"{said}, more than half of it {when}."
        return f"{said}, the most {when}."
    return f"{said}."


def _drawn(state: State, period: Period, **more: Any) -> dict[str, Any]:
    label = {"label": period.label} if period.label else {}
    return {
        "entity_id": state.entity_id,
        "start": period.start.isoformat(),
        "end": period.end.isoformat(),
        **label,
        **more,
    }


def draw_times(
    state: State, verbs: tuple[Verb, Verb], on: bool, period: Period, times: list[Time]
) -> dict[str, Any]:
    """Return the times it was on or open, for an app that draws them."""
    way, states = verbs[0 if on else 1].way, states_of(state, on)
    return _drawn(state, period, way=way, states=states, times=_given(times))


def draw_places(
    state: State, way: str, place: str, period: Period, times: list[Time]
) -> dict[str, Any]:
    """Return the same for when someone was at one place."""
    return _drawn(state, period, way=way, states=[place], times=_given(times))


def _given(times: list[Time]) -> list[dict[str, Any]]:
    return [
        {
            "start": dt_util.as_local(time.start).isoformat(),
            "end": dt_util.as_local(time.end).isoformat(),
            **({"before": True} if time.before else {}),
            **({"ongoing": True} if time.ongoing else {}),
        }
        for time in times[-MOST_TIMES:]
    ]


def _thin_out(points: Points, period: Period) -> Points:
    """Keep the shape with fewer points."""
    if len(points) <= MOST_POINTS:
        return points
    start = dt_util.as_utc(period.start)
    step = (dt_util.as_utc(period.end) - start) / MOST_POINTS
    kept: dict[int, list[tuple[datetime, float | None]]] = {}
    for point in points:
        kept.setdefault(int((point[0] - start) / step), []).append(point)
    thin: Points = []
    for group in kept.values():
        values = [value for _, value in group if value is not None]
        thin.append(
            (group[0][0], round(sum(values) / len(values), 2) if values else None)
        )
        if values and group[-1][1] is None:
            thin.append(group[-1])
    return thin


def draw_numbers(
    asked: Asked, source: Source, period: Period, found: Numbers
) -> dict[str, Any]:
    """Return a graph's points, and which of them the answer is about."""
    shown = {found.low, found.high}
    points = sorted(
        {*_thin_out(found.points, period), *shown}, key=lambda point: point[0]
    )
    marks = [
        mark
        for mark, form, other in (("low", LOW, HIGH), ("high", HIGH, LOW))
        if asked.says(form)
        or not (asked.says(other) or asked.says(AVERAGE) or period.at)
    ]

    def one(point: tuple[datetime, float]) -> dict[str, Any]:
        at = dt_util.as_local(point[0]).isoformat()
        return {"value": as_said(point[1], source.unit), "at": at}

    return _drawn(
        source.state,
        period,
        unit=source.unit,
        points=[[round(when.timestamp()), value] for when, value in points],
        low=one(found.low),
        high=one(found.high),
        average=as_said(found.average, source.unit),
        marks=marks,
    )


def _bars(hours: dict[datetime, float], period: Period) -> list[tuple[datetime, float]]:
    """Add the hours up by day, or keep them for a single day."""
    bars: list[tuple[datetime, float]] = []
    start = dt_util.as_local(period.start).replace(minute=0, second=0, microsecond=0)
    if period.is_long:
        start = dt_util.start_of_local_day(start)
    while start < period.end:
        end = (
            dt_util.start_of_local_day(start.date() + timedelta(days=1))
            if period.is_long
            else start + timedelta(hours=1)
        )
        used = [amount for when, amount in hours.items() if start <= when < end]
        bars.append((start, round(sum(used), 3)))
        start = end
    return bars


def say_cut_off(period: Period, since: datetime) -> str:
    """Say how far back the history goes, if that isn't far enough."""
    if since <= period.start + timedelta(hours=1):
        return ""
    date = say_date(dt_util.as_local(since), dt_util.now())
    return f"I can only see back to {date}."


def _with(said: str, more: str) -> str:
    return " ".join(filter(None, (said, more)))


async def async_answer_times(
    hass: HomeAssistant,
    home: Home,
    asked: Asked,
    states: list[State],
    each: bool = False,
) -> str:
    """Answer about devices that are on or off, open or closed. Empty if it can't.

    With each, they named every one of them, so also say which didn't.
    """
    if asked.says(WHAT) and not asked.says(WHEN):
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
    if not asked.says(STATE_IS):
        # "Did it open at 3" is about around then, "was it open at 3" isn't.
        period = around(period, now)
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
        return say_cut_off(period, since)
    cut = say_cut_off(period, since)
    if len(found) == 1:
        state, verbs, on, times, _ = found[0]
        name = say_name(home, state)
        said = say_times(
            asked, period, verbs, on, times, name, called(home, state, asked.text)
        )
        home.history += [draw_times(state, verbs, on, period, times)]
        return _with(said, cut)
    if each and any(times for *_, times, _ in found):
        return _with(_say_each(home, asked, period, found), cut)
    return _with(_say_several(home, asked, period, found), cut)


type Found = list[tuple[State, tuple[Verb, Verb], bool, list[Time], datetime]]


def _say_each(home: Home, asked: Asked, period: Period, found: Found) -> str:
    """Answer about each device that they named, in the same order."""
    parts = []
    for state, verbs, on, times, _ in found:
        verb, name = verbs[0 if on else 1], say_name(home, state)
        home.show([state])
        home.history.append(draw_times(state, verbs, on, period, times))
        if not times and not period.at:
            stayed = _stayed(verbs[1 if on else 0])
            parts.append(f"{name} {stayed} {period.said}.")
            continue
        said = say_times(asked, period, verbs, on, times, name, "")
        said = re.sub(r"^(Yes|No), it\b", name, said)
        if said.startswith("Yes, "):
            still = asked.says(STATE_IS) or all(time.before for time in times)
            did = _was(verb) if still else say_did(verb)
            said = f"{name} {did} {said.removeprefix('Yes, ')}"
        parts.append(said)
    return " ".join(parts)


def _say_several(home: Home, asked: Asked, period: Period, found: Found) -> str:
    """Answer about more than one device, with only those that did it."""
    now = dt_util.now()
    did = [one for one in found if one[3]]
    if not did:
        verb = found[0][1][0 if found[0][2] else 1]
        none = "neither" if len(found) == 2 else f"none of the {len(found)}"
        way = _was(verb) if asked.says(STATE_IS) else say_did(verb)
        return f"No, {none} {way} {period.said}."
    home.shown = {one[0].entity_id: one[0] for one in did}
    if len(did) == 1:
        state, verbs, on, times, _ = did[0]
        home.history += [draw_times(state, verbs, on, period, times)]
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
        if one := _the_one(asked, times):
            parts.append(_say_one(asked, period, verb, on, one, name))
        elif asked.says(HOW_LONG):
            parts.append(
                f"{name} {_was(verb)} for {say_length(total[state.entity_id])}"
            )
        elif asked.says(STATE_IS) and len(times) == 1:
            parts.append(f"{name} {_was(verb)} {_from_to(times[0], period, now)}")
        elif len(times) == 1:
            parts.append(
                f"{name} {say_did(verb)} {at_moment(times[0].start, period, now)}"
            )
        else:
            parts.append(f"{name} {say_did(verb)} {say_often(len(times))}")
    if (more := len(did) - MOST_NAMED) > 0:
        parts.append(f"{more} more did too")
    return f"{', '.join(parts[:-1])} and {parts[-1]}."


async def async_answer_number(
    hass: HomeAssistant, home: Home, asked: Asked, source: Source, alone: bool
) -> str:
    """Answer about a sensor with a number: how high, how low or how much."""
    now, state = dt_util.now(), source.state
    period = asked.period or past_period("past 24 hours", now)[0]
    name = source.place or called(home, state, asked.text) or home.rooms_in(asked.text)
    name = "" if name and alone and not source.elsewhere else source.room or state.name
    adds_up = state.attributes.get("device_class") in ADDS_UP
    if adds_up and not (asked.says(HIGH) or asked.says(LOW) or asked.says(AVERAGE)):
        read = await async_read(hass, look_up_totals, state.entity_id, source, period)
        if isinstance(read, str):
            return read
        hours, since = read
        if hours is None or since >= period.end:
            return say_cut_off(period, since) or NOT_KEPT
        bars = _bars(hours, period)
        home.history += [
            _drawn(
                state,
                period,
                unit=source.unit,
                by="day" if period.is_long else "hour",
                totals=[
                    {"start": start.isoformat(), "value": amount}
                    for start, amount in bars
                ],
            )
        ]
        return _with(
            say_total(period, source.unit, bars, name), say_cut_off(period, since)
        )
    read = await async_read(hass, look_up_numbers, state.entity_id, source, period)
    if isinstance(read, str):
        return read
    points, since = read
    found = sum_up(points, dt_util.as_utc(period.end))
    if not found or since >= period.end:
        return say_cut_off(period, since) or NOT_KEPT
    current = source.read(state) if period.than else None
    if current is not None:
        is_now = f"{_capital(name)} is" if name else "It's"
        is_now = f"{is_now} {say_amount(current, source.unit)}{source.place} now."
        said = f"{is_now} {say_numbers(asked, period, source, found, 'it')}"
    else:
        said = say_numbers(asked, period, source, found, name)
    if not asked.period or current is not None:
        said = f"{said.removesuffix('.')} {period.said}."
    home.history += [draw_numbers(asked, source, period, found)]
    number = _value_at(found, period.at) if period.at else found.average
    if number is not None:
        home.numbers.append(as_said(number, source.unit))
    return _with(said, say_cut_off(period, since))


async def async_draw_last(hass: HomeAssistant, home: Home) -> None:
    """Show the day that something last happened, or a week in which it didn't."""
    if not home.happened:
        return
    state, on, when = home.happened
    now = dt_util.now()
    period = (
        day_of(dt_util.as_local(when), now) if when else past_period("week", now)[0]
    )
    period = period or day_of(now, now)
    read = await async_read_times(hass, state, on, period)
    if not isinstance(read, str):
        home.history.append(draw_times(state, verbs_of(state), on, period, read[0]))
