"""When something last happened, from the history Home Assistant keeps."""

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .calendars import say_moment
from .forms import DOOR, JOINED, SAYS_DOOR, SAYS_WINDOW, WHEN_IT_WAS, tells
from .home import COMMON, DOORS, OPENINGS, Device, Home, words
from .periods import say_length
from .weather import WEEKDAYS

_LOGGER = logging.getLogger(__name__)

# These ask for a time, so without one the answer has to say why.
ASKS_WHEN = re.compile(
    r"\bwhen (did|was|were|has|have)\b|\b(what|is|was) the last time\b|\bhow long ago\b"
    r"|^\W*did\b.*\blast\b"
    r"|\blast (go|goes|went|open\w*|closed?|turn\w*|run|ran|used|unlock\w*|lock\w*"
    r"|on(?! (the|my|our)\b))\b",
    re.IGNORECASE,
)
# "Did the gate open" can be about now or about last night.
MAY_LOOK_BACK = re.compile(
    # "Did I leave the lights on" is about now.
    r"^\W*did (?!.*\b(leave|left)\b)"
    r"(the|my|our|his|her|their|any|anyone|anybody|someone|somebody) "
    r"|^\W*has (the|my|our|his|her|their|any) .*\b(gone off|been (open(ed)?|used|triggered"
    r"|unlocked|(turned |switched )?on))\b",
    re.IGNORECASE,
)
COUNTS = re.compile(
    r"\bhow (often|many times)\b|\bhow long (was|were|did)\b", re.IGNORECASE
)
HOW_LONG = re.compile(r"\bhow long (has|have)\b|\bsince when\b", re.IGNORECASE)
# Anything else, like "last tested", isn't something that a state can tell.
ENDS = re.compile(
    r"\b(clos(e|es|ed|ings?)|shut|lock(s|ed)?|unplug\w*|disconnect\w*|stop\w*|finish\w*|end(s|ed)?|done"
    r"|clear\w*)\b",
    re.IGNORECASE,
)
STARTS = re.compile(
    r"\b(open\w*|unlock\w*|on(?! (the|my|our|\w+day)\b)|start\w*|run\w*|ran|used?"
    r"|plug\w*|connect\w*|trigger\w*|came|come|enter\w*|walk\w*|detect(s|ed)?|leak\w*"
    r"|motion|mov\w+|charg\w*|play\w*|(go|goes|going|went|gone) off)\b",
    re.IGNORECASE,
)
CLEANS = re.compile(r"\bclean\w*\b", re.IGNORECASE)
OFF = re.compile(r"\boff\b", re.IGNORECASE)
LOCK = re.compile(r"\b(un)?lock(s|ed|ing)?\b", re.IGNORECASE)
UNLOCK = re.compile(r"\b(unlock|open)\w*\b", re.IGNORECASE)
WHICH_DOOR = re.compile(
    r"\b(?!(?:the|a|any|my|our|i|we|you|he|she|they|to)\b)\w+ (door|gate|lock)\b",
    re.IGNORECASE,
)

SAYS_OPEN = re.compile(r"\b(open\w*|clos\w+|shut|ajar)\b", re.IGNORECASE)
ANY_DOOR = re.compile(r"\b(doors?|gates?|locks|everything|place|up)\b", re.IGNORECASE)
WHEN = set("locked unlocked last yesterday today morning evening tonight".split())

EACH = re.compile(rf"{JOINED.pattern}|\s+(?:or|nor)\s+|\s*&\s*", re.IGNORECASE)
WHICH = re.compile(r"\b(which|what)\b(?! times?\b)", re.IGNORECASE)

STARTED = {"on", "open", "opening", "unlocked", "cleaning"}
ENDED = {"off", "closed", "closing", "locked", "docked", "returning", "standby"}
PLAYING = {"playing", "paused", "idle", "buffering"}
MOST_TO_LOOK_UP = 100
# Enough to find the last change, but not every move that a hallway saw in days.
RECENT = 100
# After a restart every device is stored again, some once their service answers.
STARTING_UP = timedelta(minutes=10)

ONLY_NOW = "I can only tell how things are now."
TOO_MANY = "That's too many to look up. Ask me about one room."
TOO_LONG_AGO = "Home Assistant's history doesn't go back that far."
NOT_KEPT = "Home Assistant doesn't keep a history of that."
NOT_READ = "I couldn't read Home Assistant's history."


@dataclass(frozen=True)
class Verb:
    """How to say that something changed: "last opened", "hasn't opened", "is open"."""

    last: str
    never: str
    still: str

    @property
    def way(self) -> str:
        """How it is then: "open", "not running", "no motion"."""
        way = self.still.replace("hasn't seen", "no").replace("hasn't been", "not")
        return way.removeprefix("has been ")


ON = Verb("last turned on", "hasn't turned on", "has been on")
SWITCHED = (ON, Verb("last turned off", "hasn't turned off", "has been off"))
OPENED = (
    Verb("last opened", "hasn't opened", "has been open"),
    Verb("last closed", "hasn't closed", "has been closed"),
)
WENT_OFF = (
    Verb("last went off", "hasn't gone off", "has been going off"),
    Verb("last stopped", "hasn't stopped", "has been clear"),
)
SAW_MOTION = (
    Verb("last saw motion", "hasn't seen motion", "has been seeing motion"),
    Verb("last stopped seeing motion", "hasn't stopped", "hasn't seen motion"),
)
UNLOCKED = (
    Verb("was last unlocked", "hasn't been unlocked", "has been unlocked"),
    Verb("was last locked", "hasn't been locked", "has been locked"),
)
RAN = (
    Verb("last started running", "hasn't been running", "has been running"),
    Verb("last stopped running", "hasn't stopped running", "hasn't been running"),
)
WAS_ON = (
    Verb("was last on", "hasn't been on", "has been on"),
    Verb("was last off", "hasn't been off", "has been off"),
)
# Binary sensors by device class, everything else by domain.
VERBS = {
    **dict.fromkeys(("smoke", "gas", "carbon_monoxide", "safety"), WENT_OFF),
    **dict.fromkeys(("motion", "occupancy", "presence", "moving"), SAW_MOTION),
    **dict.fromkeys(("door", "garage_door", "window", "opening", "cover"), OPENED),
    **dict.fromkeys(("light", "switch", "fan", "humidifier", "media_player"), SWITCHED),
    "lock": UNLOCKED,
    "running": RAN,
    "moisture": (
        Verb("last found water", "hasn't found water", "has been finding water"),
        Verb("last went dry", "hasn't gone dry", "has been dry"),
    ),
    "plug": (
        Verb("was last plugged in", "hasn't been plugged in", "has been plugged in"),
        Verb("was last unplugged", "hasn't been unplugged", "has been unplugged"),
    ),
    "battery_charging": (
        Verb("last started charging", "hasn't been charging", "has been charging"),
        Verb("last stopped charging", "hasn't stopped", "hasn't been charging"),
    ),
    "connectivity": (
        Verb("last connected", "hasn't connected", "has been connected"),
        Verb("last disconnected", "hasn't disconnected", "has been disconnected"),
    ),
    "vacuum": (
        Verb("last started cleaning", "hasn't cleaned", "has been cleaning"),
        Verb("last stopped cleaning", "hasn't stopped", "hasn't been cleaning"),
    ),
}


@dataclass(frozen=True)
class Change:
    """The last time something went the way they asked about."""

    # Empty if there is no record of it.
    when: datetime | None
    # It was that way already when the records start, so it did happen before.
    before: bool
    known_since: datetime
    # Empty while it still is that way.
    until: datetime | None = None


def asks_past(text: str) -> bool:
    """Whether they ask, or may ask, when something was and not how it is."""
    return _needs_time(text) or any(p.search(text) for p in (MAY_LOOK_BACK, COUNTS))


def _needs_time(text: str) -> bool:
    return any(p.search(text) for p in (ASKS_WHEN, HOW_LONG, WHEN_IT_WAS))


def is_on(state: State) -> bool | None:
    """Return which way it is, or None if it can't be known."""
    # What the recorder returns has no domain.
    if state.entity_id.startswith("media_player.") and state.state in PLAYING:
        return True
    if state.state in STARTED:
        return True
    return False if state.state in ENDED else None


def states_of(state: State, on: bool) -> list[str]:
    """Return what Home Assistant calls being that way."""
    if not on:
        return sorted(ENDED)
    return sorted(STARTED | PLAYING if state.domain == "media_player" else STARTED)


def verbs_of(state: State) -> tuple[Verb, Verb] | None:
    """Return the words for a device with two states, both ways."""
    if state.domain != "binary_sensor":
        return VERBS.get(state.domain)
    return VERBS.get(state.attributes.get("device_class") or "", WAS_ON)


def wants_on(state: State, text: str) -> bool | None:
    """Whether they ask when it started or ended, or None if it is something else."""
    is_lock = "lock" in (state.domain, state.attributes.get("device_class"))
    if LOCK.search(text) and not is_lock:
        # A door that was opened may have been unlocked for hours.
        return None
    if HOW_LONG.search(text):
        return is_on(state)
    if is_lock:
        return bool(UNLOCK.search(text))
    # A name can have such a word too, like the "End Table Lamp" and "Car Charging".
    own = set(words(state.name))
    rest = " ".join(word for word in text.split() if not set(words(word)) <= own)
    for said in (rest, text):
        # A light that went off is dark, but a detector that went off is loud.
        if state.domain != "binary_sensor" and OFF.search(said):
            return False
        if ENDS.search(said):
            return False
        if STARTS.search(said) or (state.domain == "vacuum" and CLEANS.search(said)):
            return True
    # "When was someone last in the hall": motion is all that it can tell.
    return True if verbs_of(state) == SAW_MOTION else None


def find_change(
    states: list[State], on: bool, start: datetime, restarts: list[datetime]
) -> Change:
    """Find when it last went that way. Coming back from a restart isn't a change."""
    when = until = None
    known = [state for state in states if is_on(state) is not None]
    for earlier, later in pairwise(known):
        if is_on(later) == on != is_on(earlier):
            when, until = later.last_changed, None
        elif is_on(later) != on == is_on(earlier):
            until = later.last_changed
    if when or not known or is_on(known[0]) != on:
        return Change(when, False, start, until)
    # A detector that was quiet for long has no older record: they are deleted. So the
    # first one there is may be the alarm itself.
    first = known[0].last_changed
    came_back = known[0] is not states[0] or any(
        restart <= first <= restart + STARTING_UP for restart in restarts
    )
    if came_back or first <= start:
        return Change(None, True, max(first, start))
    return Change(first, False, start, until)


def look_up(
    hass: HomeAssistant, state: State, on: bool, added: datetime | None
) -> Change:
    """Read the history of one device. Must run in the recorder's own threads."""
    from homeassistant.components.recorder import (  # noqa: PLC0415
        get_instance,
        history,
    )
    from homeassistant.components.recorder.db_schema import (  # noqa: PLC0415
        RecorderRuns,
    )
    from homeassistant.components.recorder.util import session_scope  # noqa: PLC0415

    recorder = get_instance(hass)
    # Nothing is stored while nothing changes, so no records are no reason for doubt.
    # But before the oldest one, or before it was added, anything may have happened.
    start = dt_util.utcnow() - timedelta(days=recorder.keep_days)
    limits, restarts = [start], []
    if oldest := recorder.states_manager.oldest_ts:
        limits.append(dt_util.utc_from_timestamp(oldest))
    if added:
        limits.append(added)
        restarts.append(added)
    with session_scope(hass=hass, read_only=True) as session:
        restarts += [
            run.replace(tzinfo=run.tzinfo or dt_util.UTC)
            for (run,) in session.query(RecorderRuns.start)
        ]
    for limit in (RECENT, None):
        found = history.state_changes_during_period(
            hass,
            start,
            entity_id=state.entity_id,
            no_attributes=True,
            descending=limit is not None,
            limit=limit,
            include_start_time_state=limit is None,
        )
        rows = sorted(found.get(state.entity_id, []), key=lambda s: s.last_changed)
        # The last seconds may not be stored yet.
        states = [*rows, state]
        change = find_change(states, on, start, restarts)
        if len(rows) < RECENT:
            break
        # The first of only the latest records says nothing about what came before.
        if limit and change.when and change.when != rows[0].last_changed:
            break
    if change.when or change.before:
        return change
    since = max(start, min(max(limits), states[0].last_changed))
    return Change(None, False, since)


def say_when(when: datetime) -> str:
    when, now = dt_util.as_local(when), dt_util.now()
    away = (now.date() - when.date()).days
    clock = say_moment(when, when)
    if away < 2:
        return f"{'yesterday' if away else 'today'} {clock}"
    if away < 7:
        return f"{WEEKDAYS[when.weekday()].capitalize()} {clock}"
    return say_moment(when, now).removeprefix("on ")


def say_span(since: datetime) -> str:
    """Say how far back is known, or nothing if that is next to nothing."""
    hours = (dt_util.utcnow() - since) / timedelta(hours=1)
    if hours < 2:
        return ""
    days = round(hours / 24, 1)
    return f"{int(hours)} hours" if days < 2 else f"{int(days)} days"


def say_name(home: Home, state: State) -> str:
    """Return "Hall Smoke Detector" for the "Smoke" of a detector with that name."""
    kind = set(words((state.attributes.get("device_class") or "").replace("_", " ")))
    for reading in home.readings:
        if reading.entity_id == state.entity_id:
            thing = set(words(reading.thing))
            if kind <= thing and set(words(state.name)) - thing <= kind:
                return reading.thing
    return state.name


def called(home: Home, state: State, text: str) -> str:
    """Return what they called a device: "the back door", or nothing if unsure.

    The words have to lead to this device alone, or its name has to be said.
    """
    kind = str(state.attributes.get("device_class") or "").replace("_", " ")
    name = set(words(say_name(home, state)))
    runs: list[list[str]] = [[]]
    for token in re.findall(r"[\w'’]+", text):
        if (own := set(words(token))) and own <= name:
            runs[-1].append(token)
        else:
            runs.append([])
    # "The dryer", and not the "energy" of its sensor.
    runs = [run for run in runs if set(words(" ".join(run))) - set(words(kind))] or [
        run for run in runs if run
    ]
    if not runs:
        return ""
    best = max(runs, key=len)
    said = set(words(" ".join(best)))
    others = {
        device.entity_id: set(words(f"{device.name} {device.area or ''}"))
        for device in (*home.devices, *home.others, *home.readings, *home.locks)
        if device.entity_id != state.entity_id
        and device.entity_id.split(".")[0] == state.domain
    }
    mine = {
        reading.thing
        for reading in home.readings
        if reading.entity_id == state.entity_id
    }
    for reading in home.readings:
        # The battery of the same detector is no other detector.
        if reading.thing in mine or (kind and reading.kind != kind.replace(" ", "_")):
            others.pop(reading.entity_id, None)
    if any(said <= other for other in others.values()):
        return ""
    phrase = " ".join(best)
    before = re.search(rf"\b(the|my|our)\s+{re.escape(phrase)}", text, re.IGNORECASE)
    owner = before[1].lower() if before else "the"
    return f"{ {'my': 'your', 'our': 'your'}.get(owner, owner) } {phrase}"


def _say(
    home: Home, state: State, verb: Verb, on: bool, change: Change, text: str
) -> str:
    known, span = called(home, state, text), say_span(change.known_since)
    name = known[:1].upper() + known[1:] or say_name(home, state)
    if is_on(state) == on:
        if change.when:
            since = say_when(change.when).removeprefix("today at ")
            return f"{name} {verb.still} since {since}."
        return f"{name} {verb.still} for at least {span}." if span else ""
    if change.when:
        when = say_when(change.when)
        # How long a light was off says nothing about when it went off.
        long = say_length(change.until - change.when) if on and change.until else ""
        ends = f", for {long}." if long else "."
        if known:
            return f"{when[:1].upper()}{when[1:]}{ends}"
        return f"{name} {verb.last} {when}{ends}"
    if change.before or not span:
        return ""
    return f"{name} {verb.never} in the last {span}."


def show_locks(
    hass: HomeAssistant, home: Home, text: str, among: list[Device] | None = None
) -> str:
    """Show the locks that a question is about, and say how they are now."""
    if not LOCK.search(text):
        return ""
    if among:
        states = [s for lock in among if (s := hass.states.get(lock.entity_id))]
        home.show(states)
        return " ".join(f"{state.name} is {state.state}." for state in states)
    said, shared = set(words(text)) - {"door", "lock"}, {}
    for lock in home.locks:
        own = set(words(" ".join((lock.name, *lock.aliases, lock.area or ""))))
        shared[lock] = len(own & said)
    best = max(shared.values(), default=0)
    # "Is my car locked" isn't about the front door.
    names_other = said - COMMON - WHEN and not ANY_DOOR.search(text)
    if not best and (names_other or WHICH_DOOR.search(text)):
        return ""
    states = [
        hass.states.get(lock.entity_id) for lock in shared if shared[lock] == best
    ]
    states = [state for state in states if state]
    home.show(states)
    return " ".join(f"{state.name} is {state.state}." for state in states)


def only_lock(hass: HomeAssistant, home: Home, text: str) -> str:
    """Say that a door can't be seen to open when only its lock is in the home.

    The AI would answer with another door.
    """
    called = WHICH_DOOR.search(text)
    if not called or LOCK.search(text) or not SAYS_OPEN.search(text):
        return ""
    if len(DOOR.findall(text)) > 1:
        return ""
    door = set(words(called[0]))

    def is_it(device: Device) -> bool:
        return door <= set(words(" ".join((device.name, *device.aliases)))) | {"door"}

    locks = [lock for lock in home.locks if is_it(lock)]
    if len(locks) != 1:
        return ""
    entities = er.async_get(hass)
    entry = entities.async_get(locks[0].entity_id)
    own = entry.device_id if entry else None
    for state in hass.states.async_all(("binary_sensor", "cover")):
        other = entities.async_get(state.entity_id)
        if not _opens(state) or not async_should_expose(
            hass, "conversation", state.entity_id
        ):
            continue
        if own and other and other.device_id == own:
            return ""
        if door - {"door"} <= set(words(state.name)):
            return ""
    home.show([state := hass.states.get(locks[0].entity_id)])
    return f"I can only see its lock. {state.name} is {state.state}."


def _opens(state: State) -> bool:
    """Whether this is a door, a gate or a window, and not a shade."""
    kinds = DOORS if state.domain == "cover" else OPENINGS
    return state.attributes.get("device_class") in kinds


def each_named(hass: HomeAssistant, home: Home, text: str) -> list[State]:
    """Return what "the front door and the garage" are, if each is clear."""
    parts = [part for part in EACH.split(text) if part.strip()]
    if len(parts) < 2 or WHICH.search(text) or any(map(tells, parts)):
        return []
    states = {
        device: state
        for device in (
            home.locks if LOCK.search(text) else [*home.devices, *home.others]
        )
        if (state := hass.states.get(device.entity_id)) and verbs_of(state)
    }
    about_doors = DOOR.search(text) or SAYS_WINDOW.search(text)
    openings = [d for d, state in states.items() if about_doors and _opens(state)]
    found = {}
    for part in parts:
        for among in (openings, list(states)):
            ones = home.named(part, among=among) or home.close_to(part, among)
            if len(ones) != 1:
                ones = _opening_in(home, part, among, states) if openings else []
            if len(ones) == 1:
                break
        else:
            return []
        found[ones[0]] = states[ones[0]]
    return list(found.values()) if len(found) > 1 else []


def _opening_in(
    home: Home, text: str, openings: list[Device], states: dict[Device, State]
) -> list[Device]:
    """Find the doors of a room: "the garage", or "the bedroom door"."""
    rooms = [
        *home.rooms_in(text),
        *(room for some in home.rooms_called(text).values() for room in some),
    ]
    rooms = rooms if any(d.area in rooms for d in openings) else []
    windows = bool(SAYS_WINDOW.search(text))
    return [
        device
        for device in openings
        if device.area in rooms
        and _opens(states[device])
        and (
            not (windows or SAYS_DOOR.search(text))
            or windows == (states[device].attributes["device_class"] == "window")
        )
    ]


async def async_add_time(
    hass: HomeAssistant, home: Home, text: str, speech: str, each: bool = False
) -> str:
    """Say when what the answer is about last happened, or why that isn't known.

    With each, they named every one of them, and not a room or a kind.
    """
    asked = []
    # "How long have the lights been on" isn't about the ones that are off.
    about = home.shown if HOW_LONG.search(text) else home.among | home.shown
    for state in about.values():
        verbs, on = verbs_of(state), wants_on(state, text)
        if verbs is None or on is None:
            return f"{ONLY_NOW} {speech}" if _needs_time(text) else speech
        asked.append((state, verbs[0 if on else 1], on))
    if not _needs_time(text):
        # "Did the gate close" is a no while it's open, whatever it did last week.
        if any(not on and is_on(state) is not False for state, _, on in asked):
            return speech
    found = await _async_find(hass, home, asked, text, each)
    if found in (TOO_MANY, TOO_LONG_AGO, NOT_KEPT, NOT_READ):
        return f"{found} {speech}" if _needs_time(text) else speech
    return found


async def _async_find(
    hass: HomeAssistant,
    home: Home,
    asked: list[tuple[State, Verb, bool]],
    text: str,
    each: bool = False,
) -> str:
    """Look all of these up, and say which did it last, or when each of them did."""
    if "recorder" not in hass.config.components:
        return NOT_KEPT
    if len(asked) > MOST_TO_LOOK_UP:
        return TOO_MANY
    from homeassistant.components.recorder import get_instance  # noqa: PLC0415
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    recorder = get_instance(hass)
    kept = recorder.entity_filter
    if kept and not all(kept(state.entity_id) for state, _, _ in asked):
        return NOT_KEPT
    found, entities = [], er.async_get(hass)
    try:
        for state, verb, on in asked:
            entry = entities.async_get(state.entity_id)
            added = entry.created_at if entry else None
            change = await recorder.async_add_executor_job(
                look_up, hass, state, on, added
            )
            found.append((state, verb, on, change))
    except SQLAlchemyError as err:
        _LOGGER.warning("The history couldn't be read: %s", err)
        return NOT_READ
    if len(found) == 1:
        state, _, on, change = found[0]
        if said := _say(home, *found[0], text):
            home.happened = (state, on, change.when)
        return said or TOO_LONG_AGO
    if each:
        return " ".join(
            _say(home, *one, "") or f"{say_name(home, one[0])}: {TOO_LONG_AGO}"
            for one in found
        )
    if happened := [one for one in found if one[3].when]:
        latest = max(happened, key=lambda one: one[3].when)
        home.shown = {latest[0].entity_id: latest[0]}
        home.happened = (latest[0], latest[2], latest[3].when)
        return _say(home, *latest, "")
    span = say_span(max(one[3].known_since for one in found))
    if not span or any(one[3].before for one in found):
        return TOO_LONG_AGO
    never = found[0][1].never.replace("hasn't", "has")
    return f"None of the {len(found)} {never} in the last {span}."
