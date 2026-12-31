"""What made a device change, from what Home Assistant stores with each change."""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.ulid import bytes_to_ulid_or_none, ulid_to_bytes_or_none

from .over_time import look_up_times
from .past import look_up
from .periods import Period

AUTOMATION = "automation"
SCRIPT = "script"
SCENE = "scene"
PERSON = "person"
SPEAKER = "speaker"
APP = "app"
UNKNOWN = "unknown"

RAN = {"automation_triggered": AUTOMATION, "script_started": SCRIPT}
APPS = {
    "homekit_state_change": "Apple Home",
    "alexa_smart_home": "Alexa",
    "google_assistant_command": "Google Home",
}
ENTITY_ID = re.compile(r"\b[a-z_]+\.[a-z0-9_]+\b")
TURNS_ON = re.compile(r"turn_on|toggle|open|unlock|start|play|set_|activate|press")
TURNS_OFF = re.compile(r"turn_off|toggle|close|(?<!un)lock$|stop|pause|return|set_")
# Some devices only answer after Home Assistant forgot that it asked, like a big shade.
SLOW = timedelta(seconds=60)
# How far before a period something may have begun that was still so in it.
BEFORE = timedelta(days=3)
MOST_LINKED = 200
MOST_STEPS = 4


@dataclass(frozen=True)
class Origin:
    """The numbers that Home Assistant stores with a change to say where it came from."""

    context: str | None
    user: str | None = None
    parent: str | None = None


@dataclass(frozen=True)
class Trigger:
    """What set an automation off, in its own words and as a device if it was one."""

    source: str = ""
    entity_id: str = ""
    state: str = ""
    when: datetime | None = None


@dataclass(frozen=True)
class Cause:
    """Who or what changed something."""

    kind: str
    # The automation, script, scene or speaker.
    entity_id: str = ""
    name: str = ""
    user: str | None = None
    trigger: Trigger | None = None
    at: datetime | None = None
    context: str | None = None
    item_id: str = ""
    run_id: str = ""

    @property
    def key(self) -> tuple[str, str]:
        """What two changes share that have the same cause."""
        return self.kind, self.entity_id or self.user or self.name


@dataclass(frozen=True)
class Found:
    """A change of one device, and its cause. Without a time there is no record of it."""

    state: State
    on: bool
    when: datetime | None = None
    until: datetime | None = None
    cause: Cause = Cause(UNKNOWN)
    # What a lock says about that itself, such as "Keypad".
    by: str = ""


@dataclass(frozen=True)
class Sought:
    """A device to look up, with everything that a command can call it by."""

    state: State
    on: bool
    ids: frozenset[str]
    added: datetime | None = None


def seek(hass: HomeAssistant, state: State, on: bool) -> Sought:
    """Read from the registries what the recorder's threads need to know."""
    entry = er.async_get(hass).async_get(state.entity_id)
    if not entry:
        return Sought(state, on, frozenset({state.entity_id}))
    device = dr.async_get(hass).async_get(entry.device_id or "")
    area = entry.area_id or (device and device.area_id)
    ids = {state.entity_id, entry.id, entry.device_id, area}
    return Sought(
        state, on, frozenset(one for one in ids if one is not None), entry.created_at
    )


def does(service: str, on: bool) -> bool:
    """Whether an action like "light.turn_on" makes something go that way."""
    return bool((TURNS_ON if on else TURNS_OFF).search(service.rpartition(".")[2]))


def look_up_causes(
    hass: HomeAssistant, sought: list[Sought], period: Period | None
) -> list[Found]:
    """Find when each last went that way, and why. Runs in the recorder's own threads."""
    from homeassistant.components.recorder.util import session_scope  # noqa: PLC0415

    found = []
    for one in sought:
        when, until = _change(hass, one, period)
        found.append(Found(one.state, one.on, when, until))
    with session_scope(hass=hass, read_only=True) as session:
        return [
            replace(
                change,
                cause=_cause_at(session, one, change.when),
                by=_changed_by(session, one.state, change.when),
            )
            if change.when
            else change
            for one, change in zip(sought, found, strict=True)
        ]


def look_up_state(hass: HomeAssistant, one: Sought) -> Found:
    """Find why a device got the state it has now."""
    from homeassistant.components.recorder.util import session_scope  # noqa: PLC0415

    when = one.state.last_changed
    with session_scope(hass=hass, read_only=True) as session:
        return Found(one.state, one.on, when, None, _cause_at(session, one, when))


def _change(
    hass: HomeAssistant, one: Sought, period: Period | None
) -> tuple[datetime | None, datetime | None]:
    if not period:
        change = look_up(hass, one.state, one.on, one.added)
        return change.when, change.until
    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    longer = replace(period, start=period.start - BEFORE, parts=())
    times, _ = look_up_times(hass, one.state, one.on, longer, one.added)
    times = [time for time in times if time.end > start and time.start < end]
    if period.at:
        at = dt_util.as_utc(period.at)
        # "Why did it turn on at 6:42" can be a minute off.
        close = [time for time in times if time.start <= at + timedelta(minutes=5)]
        times = close[-1:]
    if not times or times[-1].before:
        return None, None
    last = times[-1]
    return last.start, None if last.ongoing else last.end


def look_up_setting(hass: HomeAssistant, one: Sought, attribute: str | None) -> Found:
    """Find when a thermostat got the setting or the mode it has now, and why."""
    from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415
    from homeassistant.components.recorder.util import session_scope  # noqa: PLC0415

    def read(state: State) -> Any:
        return state.attributes.get(attribute) if attribute else state.state

    entity_id, now = one.state.entity_id, dt_util.utcnow()
    start = now - timedelta(days=get_instance(hass).keep_days)
    rows = history.get_significant_states(
        hass, start, now, [entity_id], significant_changes_only=False
    ).get(entity_id, [])
    value, when, was = read(one.state), None, None
    for row in rows:
        setting = read(row)
        if setting in (None, "unavailable", "unknown"):
            continue
        if setting == value and was not in (None, value):
            when = row.last_updated
        was = setting
    if not when:
        return Found(one.state, one.on)
    with session_scope(hass=hass, read_only=True) as session:
        cause = _cause_at(session, one, when)
    return Found(one.state, one.on, when, None, cause)


def _cause_at(session: Any, one: Sought, when: datetime) -> Cause:
    origin = _origin_at(session, one.state, when)
    cause = _resolve(session, origin) if origin else Cause(UNKNOWN)
    if cause.kind == UNKNOWN and (call := _call_before(session, one, when)):
        cause = _resolve(session, call)
    return replace(cause, at=cause.at or when)


def _changed_by(session: Any, state: State, when: datetime) -> str:
    """Return who a lock says it was. Nothing else keeps track of that."""
    if state.domain != "lock":
        return ""
    if state.last_changed == when:
        return str(state.attributes.get("changed_by") or "")
    from homeassistant.components.recorder.db_schema import (  # noqa: PLC0415
        StateAttributes,
    )

    stored = _stored_at(session, state, when, StateAttributes.shared_attrs)
    about = json.loads(stored[0]) if stored and stored[0] else {}
    return str(about.get("changed_by") or "")


def _stored_at(session: Any, state: State, when: datetime, *columns: Any) -> Any:
    """Return what was stored with one change, give or take how times are rounded."""
    from homeassistant.components.recorder.db_schema import (  # noqa: PLC0415
        StateAttributes,
        States,
        StatesMeta,
    )
    from sqlalchemy import select  # noqa: PLC0415

    moment = when.timestamp()
    return session.execute(
        select(*columns)
        .select_from(States)
        .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
        .outerjoin(
            StateAttributes, States.attributes_id == StateAttributes.attributes_id
        )
        .where(StatesMeta.entity_id == state.entity_id)
        .where(States.last_updated_ts.between(moment - 0.002, moment + 0.002))
    ).first()


def _origin_at(session: Any, state: State, when: datetime) -> Origin | None:
    from homeassistant.components.recorder.db_schema import States  # noqa: PLC0415

    columns = (
        States.context_id_bin,
        States.context_user_id_bin,
        States.context_parent_id_bin,
    )
    if row := _stored_at(session, state, when, *columns):
        return _origin(*row)
    # The last seconds may not be stored yet.
    if state.last_updated == state.last_changed == when:
        context = state.context
        return Origin(context.id, context.user_id, context.parent_id)
    return None


def _origin(context: bytes | None, user: bytes | None, parent: bytes | None) -> Origin:
    from homeassistant.components.recorder.models import (  # noqa: PLC0415
        bytes_to_uuid_hex_or_none,
    )

    return Origin(
        bytes_to_ulid_or_none(context),
        bytes_to_uuid_hex_or_none(user),
        bytes_to_ulid_or_none(parent),
    )


@dataclass(frozen=True)
class _Event:
    kind: str
    data: dict[str, Any]
    when: datetime
    origin: Origin


@dataclass(frozen=True)
class _Row:
    entity_id: str
    state: str
    when: datetime
    origin: Origin


def _events(session: Any, *where: Any) -> list[_Event]:
    from homeassistant.components.recorder.db_schema import (  # noqa: PLC0415
        EventData,
        Events,
        EventTypes,
    )
    from sqlalchemy import select  # noqa: PLC0415

    rows = session.execute(
        select(
            EventTypes.event_type,
            EventData.shared_data,
            Events.time_fired_ts,
            Events.context_id_bin,
            Events.context_user_id_bin,
            Events.context_parent_id_bin,
        )
        .join(EventTypes, Events.event_type_id == EventTypes.event_type_id)
        .outerjoin(EventData, Events.data_id == EventData.data_id)
        .where(*where)
        .order_by(Events.time_fired_ts)
        .limit(MOST_LINKED)
    )
    return [
        _Event(
            kind,
            json.loads(data) if data else {},
            dt_util.utc_from_timestamp(when),
            _origin(*origin),
        )
        for kind, data, when, *origin in rows
    ]


def _linked(session: Any, context: str) -> tuple[list[_Event], list[_Row]]:
    """Find everything that happened for the same reason."""
    from homeassistant.components.recorder.db_schema import (  # noqa: PLC0415
        Events,
        States,
        StatesMeta,
    )
    from sqlalchemy import select  # noqa: PLC0415

    stored = ulid_to_bytes_or_none(context)
    rows = session.execute(
        select(
            StatesMeta.entity_id,
            States.state,
            States.last_updated_ts,
            States.context_id_bin,
            States.context_user_id_bin,
            States.context_parent_id_bin,
        )
        .join(StatesMeta, States.metadata_id == StatesMeta.metadata_id)
        .where(States.context_id_bin == stored)
        .order_by(States.last_updated_ts)
        .limit(MOST_LINKED)
    )
    states = [
        _Row(entity_id, state or "", dt_util.utc_from_timestamp(when), _origin(*origin))
        for entity_id, state, when, *origin in rows
    ]
    return _events(session, Events.context_id_bin == stored), states


def _first(states: Iterable[_Row], domain: str) -> _Row | None:
    return next((s for s in states if s.entity_id.startswith(f"{domain}.")), None)


def _resolve(session: Any, origin: Origin, steps: int = 0) -> Cause:
    if not origin.context:
        return Cause(UNKNOWN)
    events, states = _linked(session, origin.context)
    users = (origin.user, *(one.origin.user for one in (*events, *states)))
    user = next(filter(None, users), None)
    about = {"user": user, "context": origin.context}
    # An automation that starts a script is what did it.
    for kind, name in RAN.items():
        if run := next((event for event in events if event.kind == kind), None):
            if name == AUTOMATION:
                trigger, about["user"] = _trigger(session, run)
                about["trigger"] = trigger
            return Cause(
                name,
                str(run.data.get("entity_id") or ""),
                str(run.data.get("name") or ""),
                at=run.when,
                item_id=str(run.data.get("item_id") or ""),
                run_id=str(run.data.get("run_id") or ""),
                **about,
            )
    if scene := _first(states, "scene"):
        return Cause(SCENE, scene.entity_id, at=scene.when, **about)
    if user:
        return Cause(PERSON, **about)
    if speaker := _first(states, "assist_satellite"):
        return Cause(SPEAKER, speaker.entity_id, **about)
    if app := next((event for event in events if event.kind in APPS), None):
        return Cause(APP, name=APPS[app.kind], **about)
    if _first(states, "conversation"):
        return Cause(SPEAKER, **about)
    parents = (origin.parent, *(one.origin.parent for one in (*events, *states)))
    parent = next(filter(None, parents), None)
    if parent and steps < MOST_STEPS:
        return _resolve(session, Origin(parent), steps + 1)
    return Cause(UNKNOWN, **about)


def _trigger(session: Any, run: _Event) -> tuple[Trigger, str | None]:
    """Find what set an automation off, or who ran it by hand."""
    source = str(run.data.get("source") or "")
    named = ENTITY_ID.search(source)
    trigger = Trigger(source, named[0] if named else "")
    if not run.origin.parent:
        return trigger, None
    events, states = _linked(session, run.origin.parent)
    if not source:
        users = (one.origin.user for one in (*events, *states))
        return trigger, next(filter(None, users), None)
    for state in states:
        if state.entity_id == trigger.entity_id:
            return Trigger(source, state.entity_id, state.state, state.when), None
    return trigger, None


def _call_before(session: Any, one: Sought, when: datetime) -> Origin | None:
    """Find a command that it may have been slow to carry out."""
    from homeassistant.components.recorder.db_schema import (  # noqa: PLC0415
        Events,
        EventTypes,
    )

    calls = _events(
        session,
        EventTypes.event_type == "call_service",
        Events.time_fired_ts.between((when - SLOW).timestamp(), when.timestamp()),
    )
    for call in reversed(calls):
        about = call.data.get("service_data")
        if not isinstance(about, dict) or not does(
            str(call.data.get("service")), one.on
        ):
            continue
        called: set[str] = set()
        for key in ("entity_id", "device_id", "area_id"):
            ids = about.get(key) or ()
            called.update([ids] if isinstance(ids, str) else map(str, ids))
        if called & one.ids:
            return call.origin
    return None
