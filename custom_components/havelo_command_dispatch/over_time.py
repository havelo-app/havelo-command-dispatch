"""How long, how often, how high and how much, from Home Assistant's history."""

import logging
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .forms import COUNTED, JOINED, STARTS_ASKING, is_question
from .home import COMMON, Home, words
from .past import (
    NOT_KEPT,
    NOT_READ,
    STARTING_UP,
    is_on,
)
from .periods import Period, past_period

_LOGGER = logging.getLogger(__name__)

HOW_LONG = re.compile(r"\bhow (long|much time|many (hours|minutes))\b", re.IGNORECASE)
HOW_OFTEN = re.compile(
    rf"\bhow (often|many times|frequently)\b|\bnumber of times\b|{COUNTED.pattern}",
    re.IGNORECASE,
)
WHEN = re.compile(
    r"\b(when|what times?|what (was|is) the (last|first) time)\b", re.IGNORECASE
)
# They ask for only one of the times. "The first floor" isn't one.
LAST = re.compile(r"\b(last|latest|most recent(ly)?)\b", re.IGNORECASE)
FIRST = re.compile(r"\b(first(?! floor)|earliest)\b", re.IGNORECASE)
HIGH = re.compile(
    r"\b(high|highest|max(imum)?|peak\w*|most|warmest|hottest|(warm|hot|humid|high|full) (did|does|has)"
    r"|above|over|exceed\w*|(got|get|gotten) (above|over|up))\b",
    re.IGNORECASE,
)
LOW = re.compile(
    r"\b(low|lowest|min(imum)?|least|coldest|coolest|(cold|cool|chilly|low|dry|empty) (did|does|has)"
    r"|below|under|(got|get|gotten) (below|under|down))\b",
    re.IGNORECASE,
)
AVERAGE = re.compile(r"\b(average|mean|typical(ly)?|usual(ly)?)\b", re.IGNORECASE)
TOTAL = re.compile(
    r"\b(use[ds]?|using|usage|consum\w+|total|generat\w+|produc\w+)\b", re.IGNORECASE
)
LIMIT = re.compile(
    r"\b(?P<how>above|over|below|under|past|exceed\w*|to|reach\w*|hit) (?P<number>-?\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
# To most people, the power that a dryer used is its energy.
POWER = re.compile(r"\b(power|electricity)\b", re.IGNORECASE)
HOW_MUCH = re.compile(r"^\W*(how|what)\b|\btell me (how|what)\b", re.IGNORECASE)
WHAT = re.compile(r"\bwhat\b(?! times?\b)", re.IGNORECASE)
# Nothing here has a past, or something else answers it.
NOT_THIS = re.compile(
    r"^\W*(who|why|where)\b|\b(will|won['’]?t|going to|gonna|tomorrow|next|should|rain\w*|snow\w*|windy?|forecast|weather"
    r"|did you|have you|were you|cost\w*|spend|spent|how long (will|does|until|till))\b",
    re.IGNORECASE,
)
WAS = re.compile(
    r"\b(did|was|were|been|(has|have|had)\b.*\b(gone|\w+ed))\b"
    # "Which doors opened", but not "which doors are closed".
    r"|^(?!.*\b(is|are|isn['’]?t|aren['’]?t)\b).*"
    r"\b(opened|closed|turned|went|ran|locked|unlocked|triggered|tripped)\b",
    re.IGNORECASE,
)
# "What's the high on Friday" is about the forecast, "what's the high of last week"
# isn't.
IS_OVER = re.compile(
    r"\b(yesterday|last|past|previous|ago|since|overnight|so far)\b", re.IGNORECASE
)
STATE_IS = re.compile(
    r"^\W*(was|were|has|have)\b(?!.*\b(opened|closed|turned|gone|used|triggered)\b)",
    re.IGNORECASE,
)
# What each word measures, for a room or for outside.
MEASURES = {
    "temperature": re.compile(
        r"\b(temperatures?|temps?|degrees?|warm\w*|hot\w*|cold\w*|cool\w*|chilly|freez(e|ing))\b",
        re.IGNORECASE,
    ),
    "humidity": re.compile(
        r"\b(humid\w*|damp\w*|muggy|dry|drier|driest)\b", re.IGNORECASE
    ),
}
# Without a question, only these ask for it. "Make it warm like last night" doesn't.
SPEAKS_OF = re.compile(
    r"\b(temperatures?|temps?|degrees|humidity|how|difference|compar\w+|versus|vs)\b",
    re.IGNORECASE,
)
COMPARES = re.compile(r"\b(compar\w+|versus|vs|differences?)\b", re.IGNORECASE)
# What is left when two things are compared, and says nothing about which.
_OF_COMPARING = set(
    words(
        "than compare compared comparison comparing versus vs difference different between"
        " average outside outdoors inside more less much higher lower tell know whether"
        " do does did"
    )
)
OUTSIDE_AIR = re.compile(r"\b(outside|outdoors)\b", re.IGNORECASE)
IT_WAS = re.compile(r"\b(did|was|has) it\b", re.IGNORECASE)
PERCENT = re.compile(r"%|\bper ?cent\b", re.IGNORECASE)
INSIDE = re.compile(r"\b(inside|indoors|house|home|thermostat)\b", re.IGNORECASE)
# What thermostats and weather services call it.
ATTRIBUTES = {
    "climate": {
        "temperature": "current_temperature",
        "humidity": "current_humidity",
    },
    "weather": {"temperature": "temperature", "humidity": "humidity"},
}
ADDS_UP = ("energy", "gas", "water")
DEAD = ("unavailable", "unknown")


@dataclass(frozen=True)
class Asked:
    """A question about the past, and what is left of it without the period."""

    text: str
    about: str
    # Nothing if they didn't say.
    period: Period | None

    def says(self, form: re.Pattern[str]) -> bool:
        """Whether the question has such words."""
        return bool(form.search(self.about))


@dataclass(frozen=True)
class Time:
    """One time that something was open, on or going off."""

    start: datetime
    end: datetime
    # It was so already when the period began.
    before: bool = False
    ongoing: bool = False

    @property
    def length(self) -> timedelta:
        return self.end - self.start


@dataclass(frozen=True)
class Source:
    """Where a number comes from: a sensor, a thermostat or a weather service."""

    state: State
    attribute: str | None = None
    unit: str = ""
    # Said after the number, when it isn't clear from the question.
    place: str = ""
    # The room it was found for, such as "the nursery".
    room: str = ""
    # They named another room, so the answer has to say which one this is.
    elsewhere: bool = False

    def read(self, state: State) -> float | None:
        """Return the number in one stored state."""
        value = state.attributes.get(self.attribute) if self.attribute else state.state
        try:
            return float(value) if value is not None else None
        except TypeError, ValueError:
            return None


def _asks_reading(text: str, period: Period, named: bool, inside: bool) -> bool:
    """Whether they ask for a number, in whatever words."""
    asks = is_question(text) or bool(COMPARES.search(text))
    # "How did the den compare to the attic" is about how warm they were.
    named = named or bool(inside and COMPARES.search(text))
    if not (measure_of(text) or (asks and (named or TOTAL.search(text)))):
        return False
    if period.than and not asks:
        # "The same temperature as last night" is something to do.
        return False
    return asks or bool(SPEAKS_OF.search(text))


def ask(
    text: str,
    now: datetime,
    inside: bool = False,
    named: bool = False,
    away: bool = False,
) -> Asked | None:
    """Read a question about how things were, or nothing if it isn't one.

    Inside means that a room is named, where no forecast can tell anything. Named
    means that a sensor is, and away that it is about when they were out.
    """
    if NOT_THIS.search(text):
        return None
    period, about = past_period(text, now)
    often = HOW_OFTEN.search(about)
    sums_up = AVERAGE.search(about) or HIGH.search(about) or LOW.search(about)
    # "How do they compare today" is about all of it, "how warm is it today" is not.
    is_over = period and (
        away
        or IS_OVER.search(text)
        or COMPARES.search(text)
        or (inside and period.end < now)
    )
    over = period and sums_up and (inside or is_over)
    # "How is the nursery compared to the den last night" says "is", but it's over.
    reads = is_over and _asks_reading(text, period, named, inside)
    if not (WAS.search(about) or often or over or reads):
        return None
    if TOTAL.search(about) and not sums_up:
        about = POWER.sub("energy", about)
    if period:
        return Asked(text, about, period)
    # "How long has it been open" and "when did it last open" have no period.
    if re.search(r"\bhow long (has|have)\b", about, re.IGNORECASE):
        return None
    number = re.search(r"\bhow \w+ (did|has|have) .*\b(get|got|gotten)\b", about, re.I)
    counts = often or HOW_LONG.search(about)
    return Asked(text, about, None) if counts or number else None


def questions(text: str, now: datetime) -> list[str]:
    """Split two questions about the past, which can each have their own dates."""
    parts = [part for part in JOINED.split(text) if part.strip()]
    if len(parts) > 1 and all(
        STARTS_ASKING.search(part) and ask(part, now) for part in parts
    ):
        return parts
    return [text]


def find_times(
    states: list[State],
    on: bool,
    start: datetime,
    end: datetime,
    restarts: list[datetime],
    since: datetime,
    read: Callable[[State], bool | None] = is_on,
) -> tuple[list[Time], datetime]:
    """Find every time it was that way, and from when on that is known.

    A lost connection or a restart in between doesn't make it two times.
    """
    known = [
        (state.last_changed, way)
        for state in states
        if (way := read(state)) is not None and state.last_changed < end
    ]
    if not known:
        return [], end
    first, way = known[0]
    if first > start:
        came_back = read(states[0]) is None or any(
            restart <= first <= restart + STARTING_UP for restart in restarts
        )
        if came_back or states[0].last_changed <= since:
            known[0] = (min(first, max(start, since)), way)
        elif not way:
            # It ended then, but when it began was deleted.
            since = first
        # A detector that was quiet for long has no older record: they are deleted.
    times, began, before = [], None, False
    for when, way in known:
        if way == on and began is None:
            began, before = max(when, start), when <= start
        elif way != on and began is not None:
            if when > start:
                times.append(Time(began, when, before))
            began = None
    if began is not None:
        now = dt_util.utcnow()
        times.append(Time(began, end, before, now - end < timedelta(seconds=5)))
    return times, max(start, since)


def _limits(hass: HomeAssistant, start: datetime) -> tuple[datetime, list[datetime]]:
    """Return how far back the records go, and when Home Assistant restarted.

    Must run in the recorder's own threads.
    """
    from homeassistant.components.recorder import get_instance  # noqa: PLC0415
    from homeassistant.components.recorder.db_schema import (  # noqa: PLC0415
        RecorderRuns,
        States,
    )
    from homeassistant.components.recorder.util import session_scope  # noqa: PLC0415
    from sqlalchemy import func  # noqa: PLC0415

    since = dt_util.utcnow() - timedelta(days=get_instance(hass).keep_days)
    with session_scope(hass=hass, read_only=True) as session:
        oldest = session.query(func.min(States.last_updated_ts)).scalar()
        restarts = [
            run.replace(tzinfo=run.tzinfo or dt_util.UTC)
            for (run,) in session.query(RecorderRuns.start)
        ]
    if oldest:
        since = max(since, dt_util.utc_from_timestamp(oldest))
    return max(since, dt_util.as_utc(start)), restarts


def _rows(
    hass: HomeAssistant, source: Source, start: datetime, end: datetime
) -> list[State]:
    """Read what was stored, with the state it had when the period began."""
    from homeassistant.components.recorder import history  # noqa: PLC0415

    entity_id = source.state.entity_id
    if source.attribute:
        found = history.get_significant_states(
            hass, start, end, [entity_id], significant_changes_only=False
        )
    else:
        found = history.state_changes_during_period(
            hass, start, end, entity_id, no_attributes=True
        )
    rows = [row for row in found.get(entity_id, []) if isinstance(row, State)]
    rows.sort(key=lambda state: state.last_updated)
    # The last seconds may not be stored yet.
    if source.state.last_updated < end:
        rows.append(source.state)
    return rows


def in_parts(times: list[Time], period: Period) -> list[Time]:
    """Keep what falls in the parts of a period that count, if it has any."""
    if not period.parts:
        return times
    return [
        replace(
            time,
            start=max(time.start, start),
            end=min(time.end, end),
            before=time.before or time.start < start,
            ongoing=time.ongoing and time.end <= end,
        )
        for start, end in (tuple(map(dt_util.as_utc, part)) for part in period.parts)
        for time in times
        if time.start < end and time.end > start
    ]


def look_up_times(
    hass: HomeAssistant,
    state: State,
    on: bool,
    period: Period,
    added: datetime | None,
    read: Callable[[State], bool | None] = is_on,
) -> tuple[list[Time], datetime]:
    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    since, restarts = _limits(hass, start)
    if since >= end:
        return [], since
    rows = _rows(hass, Source(state), start, end)
    # Before it was added, anything may have happened.
    if added and not any(row.last_changed < added for row in rows):
        since = max(since, added)
        restarts.append(added)
    times, since = find_times(rows, on, start, end, restarts, since, read)
    return in_parts(times, period), since


def look_up_stays(
    hass: HomeAssistant, state: State, period: Period
) -> dict[str, list[Time]]:
    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    since, restarts = _limits(hass, start)
    if since >= end:
        return {}
    rows = _rows(hass, Source(state), start, end)

    def times_at(place: str) -> list[Time]:
        def is_there(row: State) -> bool | None:
            return None if row.state in DEAD else row.state == place

        found, _ = find_times(rows, True, start, end, restarts, since, is_there)
        return in_parts(found, period)

    places = dict.fromkeys(row.state for row in rows if row.state not in DEAD)
    return {place: times for place in places if (times := times_at(place))}


@dataclass(frozen=True)
class Watched:
    """One device of many to look up, and how to read whether it was that way."""

    state: State
    read: Callable[[State], bool | None] = is_on
    added: datetime | None = None


def look_up_every(
    hass: HomeAssistant, asked: list[Watched], period: Period
) -> tuple[dict[str, list[Time]], datetime]:
    """Find the times of many devices at once, and from when on they are known."""
    from homeassistant.components.recorder import history  # noqa: PLC0415

    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    since, restarts = _limits(hass, start)
    times: dict[str, list[Time]] = {one.state.entity_id: [] for one in asked}
    if since >= end:
        return times, since
    # What changed at that very moment, as when the last person left, is left out.
    just_before = start - timedelta(seconds=1)
    found = history.get_significant_states(
        hass, just_before, end, list(times), no_attributes=True
    )
    for one in asked:
        entity_id, added = one.state.entity_id, one.added
        rows = [row for row in found.get(entity_id, []) if isinstance(row, State)]
        rows.sort(key=lambda state: state.last_updated)
        if one.state.last_updated < end:
            rows.append(one.state)
        known, back = since, restarts
        if added and not any(row.last_changed < added for row in rows):
            known, back = max(since, added), [*restarts, added]
        read, _ = find_times(rows, True, start, end, back, known, one.read)
        times[entity_id] = in_parts(read, period)
    return times, since


type Points = list[tuple[datetime, float | None]]


def look_up_numbers(
    hass: HomeAssistant, source: Source, period: Period
) -> tuple[Points, datetime]:
    since, _ = _limits(hass, period.start)
    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    points: Points = []
    if since >= end:
        return points, since
    for row in _rows(hass, source, start, end):
        value, when = source.read(row), max(row.last_updated, start)
        if points and points[-1][0] == when:
            points.pop()
        if value is not None or not points or points[-1][1] is not None:
            points.append((when, value))
    while points and points[0][1] is None:
        points.pop(0)
    # A sensor that hardly changes was stored before the period, or is new.
    return points, max(start, points[0][0] if points else end)


def look_up_totals(
    hass: HomeAssistant, source: Source, period: Period
) -> tuple[dict[datetime, float] | None, datetime]:
    """Return what was used in each hour, the way the Energy dashboard counts it."""
    from homeassistant.components.recorder import statistics  # noqa: PLC0415

    entity_id = source.state.entity_id
    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    known = statistics.get_metadata(hass, statistic_ids={entity_id})
    if entity_id in known and known[entity_id][1]["has_sum"]:

        def read(since: datetime, step: str) -> list[tuple[datetime, float]]:
            found = statistics.statistics_during_period(
                hass, since, end, {entity_id}, step, None, {"change"}
            )
            return [
                (dt_util.utc_from_timestamp(row["start"]), row.get("change") or 0)
                for row in found.get(entity_id, [])
            ]

        hours = read(start.replace(minute=0, second=0, microsecond=0), "hour")
        if hours:
            # The hour that isn't over yet is only there in parts of five minutes.
            latest = hours[-1][0] + timedelta(hours=1)
            hours += read(latest, "5minute") if latest < end else []
            return dict(_by_hour(hours)), max(start, hours[0][0])
    points, since = look_up_numbers(hass, source, period)
    used = [
        # It starts over at zero, so what it says then is what was used since.
        (when, after - before if after >= before else after)
        for (_, before), (when, after) in pairwise(
            point for point in points if point[1] is not None
        )
        if before is not None and after is not None
    ]
    return (dict(_by_hour(used)) if points else None), since


def _by_hour(used: list[tuple[datetime, float]]) -> Counter[datetime]:
    hours: Counter[datetime] = Counter()
    for when, amount in used:
        hours[when.replace(minute=0, second=0, microsecond=0)] += amount
    return hours


async def async_read(
    hass: HomeAssistant, read: Callable[..., Any], entity_id: str, *args: Any
) -> Any:
    """Run this in the recorder's threads, or say why there is no history."""
    if "recorder" not in hass.config.components:
        return NOT_KEPT
    from homeassistant.components.recorder import get_instance  # noqa: PLC0415
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    recorder = get_instance(hass)
    if recorder.entity_filter and not recorder.entity_filter(entity_id):
        return NOT_KEPT
    try:
        return await recorder.async_add_executor_job(read, hass, *args)
    except SQLAlchemyError as err:
        _LOGGER.warning("The history couldn't be read: %s", err)
        return NOT_READ


async def async_read_times(
    hass: HomeAssistant,
    state: State,
    on: bool,
    period: Period,
    read: Callable[[State], bool | None] = is_on,
) -> tuple[list[Time], datetime] | str:
    entry = er.async_get(hass).async_get(state.entity_id)
    added = entry.created_at if entry else None
    return await async_read(
        hass, look_up_times, state.entity_id, state, on, period, added, read
    )


async def async_read_stays(
    hass: HomeAssistant, state: State, period: Period
) -> dict[str, list[Time]] | str:
    """Return each place that someone was at, and when."""
    return await async_read(hass, look_up_stays, state.entity_id, state, period)


def source_of(state: State) -> Source | None:
    """Return a sensor's number, or nothing if it has no number."""
    source = Source(state, None, str(state.attributes.get("unit_of_measurement") or ""))
    if state.domain != "sensor":
        return None
    if source.read(state) is None and not (source.unit and state.state in DEAD):
        return None
    return source


def asks_number(asked: Asked) -> bool:
    """Whether a number answers it. "Was the dryer running" needs more than its power."""
    amounts = asked.says(HOW_MUCH) and not (
        asked.says(HOW_LONG) or asked.says(HOW_OFTEN)
    )
    kinds = (HIGH, LOW, AVERAGE, TOTAL, LIMIT)
    return bool(
        amounts or measure_of(asked.about) or any(asked.says(kind) for kind in kinds)
    )


def measure_of(text: str) -> str:
    """Return what they ask the height of: "temperature", "humidity" or nothing."""
    return next((name for name, form in MEASURES.items() if form.search(text)), "")


def measure_of_room(text: str) -> str:
    """Return the same for a room, which "did it get above 80" and "how does it compare
    to the den" leave out."""
    measure = measure_of(text)
    compares = COMPARES.search(text) and not TOTAL.search(text)
    if measure or not (compares or (LIMIT.search(text) and IT_WAS.search(text))):
        return measure
    return "humidity" if PERCENT.search(text) else "temperature"


def source_elsewhere(
    hass: HomeAssistant, home: Home, text: str, measure: str
) -> Source | None:
    """Find a thermostat for the house, or a weather service for outside."""
    domains = ("climate",) if INSIDE.search(text) else ("weather",)
    for device in home.others:
        attribute = ATTRIBUTES.get(device.domain, {}).get(measure)
        state = hass.states.get(device.entity_id)
        if device.domain not in domains or not (state and attribute):
            continue
        source = from_device(hass, state, measure)
        if source:
            place = "" if device.domain == "climate" else " outside"
            return replace(source, place=place)
    return None


def from_device(hass: HomeAssistant, state: State, measure: str) -> Source | None:
    """Return the temperature or humidity that a thermostat or service reports."""
    attribute = ATTRIBUTES.get(state.domain, {}).get(measure)
    if not attribute or state.attributes.get(attribute) is None:
        return None
    unit = "%"
    if measure == "temperature":
        unit = str(
            state.attributes.get("temperature_unit")
            or hass.config.units.temperature_unit
        )
    return Source(state, attribute, unit)


def compares_with_other(home: Home, text: str, rooms: list[str]) -> bool:
    """Whether a room is compared with something that isn't one of these rooms."""
    if not (COMPARES.search(text) or re.search(r"\bthan\b", text, re.IGNORECASE)):
        return False
    known = COMMON | _OF_COMPARING
    known = known.union(*(home.room_words(room) for room in rooms))
    return any(
        not any(form.search(word) for form in MEASURES.values())
        for word in set(words(text)) - known
        if not word.isdigit()
    )


def is_about_nothing(text: str) -> bool:
    """Whether no thing or room is named: "how cold did it get"."""
    left = set(words(text)) - COMMON - set(words("outside outdoors inside it get got"))
    return not {
        word for word in left if not any(f.search(word) for f in MEASURES.values())
    } - set(words("high low highest lowest average mean maximum minimum peak last"))
