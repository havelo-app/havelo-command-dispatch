"""How long and how often, from Home Assistant's history."""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .forms import JOINED, STARTS_ASKING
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
    r"\bhow (often|many times|frequently)\b|\bnumber of times\b", re.IGNORECASE
)
WHEN = re.compile(r"\b(when|what times?)\b", re.IGNORECASE)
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
# To most people, the power that a dryer used is its energy.
POWER = re.compile(r"\b(power|electricity)\b", re.IGNORECASE)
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


def ask(text: str, now: datetime, inside: bool = False) -> Asked | None:
    """Read a question about how things were, or nothing if it isn't one.

    Inside means that a room is named, where no forecast can tell anything.
    """
    if NOT_THIS.search(text):
        return None
    period, about = past_period(text, now)
    often = HOW_OFTEN.search(about)
    sums_up = AVERAGE.search(about) or HIGH.search(about) or LOW.search(about)
    over = period and sums_up and (inside or IS_OVER.search(text))
    if not (WAS.search(about) or often or over):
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
) -> tuple[list[Time], datetime]:
    """Find every time it was that way, and from when on that is known.

    A lost connection or a restart in between doesn't make it two times.
    """
    known = [
        (state.last_changed, way)
        for state in states
        if (way := is_on(state)) is not None and state.last_changed < end
    ]
    if not known:
        return [], end
    first, way = known[0]
    if first > start:
        came_back = is_on(states[0]) is None or any(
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
    hass: HomeAssistant, state: State, start: datetime, end: datetime
) -> list[State]:
    """Read what was stored, with the state it had when the period began."""
    from homeassistant.components.recorder import history  # noqa: PLC0415

    entity_id = state.entity_id
    found = history.state_changes_during_period(
        hass, start, end, entity_id, no_attributes=True
    )
    rows = [row for row in found.get(entity_id, []) if isinstance(row, State)]
    rows.sort(key=lambda row: row.last_updated)
    # The last seconds may not be stored yet.
    if state.last_updated < end:
        rows.append(state)
    return rows


def _look_up_times(
    hass: HomeAssistant, state: State, on: bool, period: Period, added: datetime | None
) -> tuple[list[Time], datetime]:
    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    since, restarts = _limits(hass, start)
    if since >= end:
        return [], since
    rows = _rows(hass, state, start, end)
    # Before it was added, anything may have happened.
    if added and not any(row.last_changed < added for row in rows):
        since = max(since, added)
        restarts.append(added)
    return find_times(rows, on, start, end, restarts, since)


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
    hass: HomeAssistant, state: State, on: bool, period: Period
) -> tuple[list[Time], datetime] | str:
    entry = er.async_get(hass).async_get(state.entity_id)
    added = entry.created_at if entry else None
    return await async_read(
        hass, _look_up_times, state.entity_id, state, on, period, added
    )
