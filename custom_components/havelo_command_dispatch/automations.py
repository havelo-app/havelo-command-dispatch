"""What automations would do to a device, and what stopped them."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)
from homeassistant.util import dt as dt_util

from .causes import ENTITY_ID, Trigger, does
from .looking_back import say_did
from .others import join, the
from .past import SAW_MOTION, is_on, verbs_of
from .periods import say_clock
from .weather import WEEKDAYS

TARGETS = ("entity_id", "device_id", "area_id", "floor_id", "label_id")
SUN_EVENT = re.compile(r"\b(sunset|sunrise|dawn|dusk)\b", re.IGNORECASE)
GROUPS = ("and", "or", "not")
STOPPED = ("failed_conditions", "aborted")
AWAY, HOME, EVERYONE = "not_home", "home", "zone.home"
WORKDAYS, WEEKEND = ["mon", "tue", "wed", "thu", "fri"], ["sat", "sun"]
MOST_NESTED = 4


@dataclass(frozen=True)
class Check:
    """What an automation needs before it does anything, and how that was."""

    # "when everyone's away" or "after sunset". Empty if it can't be put in words.
    needs: str = ""
    # "Alex was home".
    was: str = ""
    # What its owner calls it.
    alias: str = ""


@dataclass(frozen=True)
class Stopped:
    """A run that a check put an end to."""

    automation: State
    at: datetime
    trigger: Trigger
    check: Check
    item_id: str
    run_id: str


def _config(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    """Return an automation or script as it was written."""
    component = hass.data.get(entity_id.split(".")[0])
    entity = component.get_entity(entity_id) if component else None
    return dict(getattr(entity, "raw_config", None) or {})


def _listed(config: Any) -> list[Any]:
    if config is None:
        return []
    return config if isinstance(config, list) else [config]


def _part(config: dict[str, Any], name: str) -> list[Any]:
    """Return its triggers, conditions or actions: older ones are called "trigger"."""
    return _listed(config.get(f"{name}s", config.get(name)))


def _steps(config: Any) -> Iterator[dict[str, Any]]:
    """Return everything that is written inside, however deep."""
    if isinstance(config, dict):
        yield config
        config = list(config.values())
    if isinstance(config, list):
        for one in config:
            yield from _steps(one)


def _moves(
    hass: HomeAssistant, actions: Any, wanted: set[str], on: bool, nested: int = 0
) -> bool:
    """Whether these actions make one of the devices go that way."""
    if nested > MOST_NESTED:
        return False
    registry = er.async_get(hass)
    for step in _steps(actions):
        # {"device_id": ..., "type": "turn_on"} is how the device picker writes it.
        action = str(step.get("action") or step.get("service") or step.get("type"))
        about = [step, step.get("target"), step.get("data")]
        ids = {
            name: [
                one
                for part in about
                if isinstance(part, dict)
                for one in _listed(part.get(name))
                if isinstance(one, str) and "{" not in one
            ]
            for name in TARGETS
        }
        ids["entity_id"] = [
            er.async_resolve_entity_id(registry, one) or one for one in ids["entity_id"]
        ]
        # {"scene": "scene.movie"} is short for turning it on.
        ids["entity_id"] += [
            s for s in _listed(step.get("scene")) if isinstance(s, str)
        ]
        found = async_extract_referenced_entity_ids(hass, TargetSelection(ids))
        called = {*found.referenced, *found.indirectly_referenced}
        if called & wanted and does(action, on):
            return True
        for entity_id in {action, *ids["entity_id"]}:
            domain = entity_id.split(".")[0]
            if domain == "script" and (script := _config(hass, entity_id)):
                if _moves(hass, script.get("sequence"), wanted, on, nested + 1):
                    return True
            # Nothing tells which way a scene moves something.
            scene = hass.states.get(entity_id) if domain == "scene" else None
            if scene and wanted & set(scene.attributes.get("entity_id") or ()):
                return True
    return False


def find_automations(hass: HomeAssistant, devices: set[str], on: bool) -> list[State]:
    """Find the automations that would make one of these devices go that way."""
    return [
        state
        for state in hass.states.async_all("automation")
        if _moves(hass, _part(_config(hass, state.entity_id), "action"), devices, on)
    ]


async def async_find_stopped(
    hass: HomeAssistant, automations: list[State], start: datetime, end: datetime
) -> Stopped | None:
    """Find the last time that a check stopped one of them. Only a few runs are kept."""
    if "trace" not in hass.config.components:
        return None
    from homeassistant.components.trace.const import DATA_TRACE  # noqa: PLC0415
    from homeassistant.components.trace.util import (  # noqa: PLC0415
        async_restore_traces,
    )

    await async_restore_traces(hass)
    found = []
    for state in automations:
        item_id = str(state.attributes.get("id") or "")
        buckets = hass.data[DATA_TRACE].get(f"automation.{item_id}")
        for run in buckets.runs.values() if buckets else ():
            trace = run.as_extended_dict()
            at = trace["timestamp"]["start"]
            at = dt_util.parse_datetime(at) if isinstance(at, str) else at
            if trace.get("script_execution") in STOPPED and at and start <= at <= end:
                found.append((at, state, trace))
    if not found:
        return None
    at, state, trace = max(found, key=lambda one: one[0])
    checked = Checks(hass, trace).stopped_by()
    if checked is None:
        return None
    return Stopped(
        state, at, _trigger_of(trace, at), checked, trace["item_id"], trace["run_id"]
    )


def _trigger_of(trace: dict[str, Any], at: datetime) -> Trigger:
    source = str(trace.get("trigger") or "")
    named = ENTITY_ID.search(source)
    if not named:
        return Trigger(source)
    value = ""
    for path, steps in trace["trace"].items():
        if path.startswith("trigger") and steps:
            about = (steps[0].get("changed_variables") or {}).get("trigger") or {}
            new = about.get("to_state") if isinstance(about, dict) else None
            value = (
                new.get("state") if isinstance(new, dict) else getattr(new, "state", "")
            )
    return Trigger(source, named[0], str(value or ""), at)


class Checks:
    """The checks of one run, and what each of them found."""

    def __init__(self, hass: HomeAssistant, trace: dict[str, Any]) -> None:
        self.hass, self.steps = hass, trace["trace"]
        self.config = trace.get("config") or {}

    def _result(self, path: str) -> dict[str, Any]:
        steps = self.steps.get(path)
        return (steps[-1].get("result") if steps else None) or {}

    def stopped_by(self) -> Check | None:
        """Return the check that ended this run, or nothing if something else did."""
        for name in ("condition", "action"):
            for index, config in enumerate(_part(self.config, name)):
                path = f"{name}/{index}"
                if self._result(path).get("result") is False and (
                    name == "condition" or "condition" in config or _group(config)
                ):
                    return self._read(config, path)
        return None

    def _read(self, config: Any, path: str) -> Check:
        if not isinstance(config, dict):
            return Check()
        if alias := config.get("alias"):
            return Check(alias=str(alias))
        if group := _group(config):
            kind, parts = group
            read = [
                (one, f"{path}/conditions/{index}") for index, one in enumerate(parts)
            ]
            if kind == "or":
                checks = [self._read(*one) for one in read]
                if len(checks) > 2 or not all(check.needs for check in checks):
                    return Check()
                either = " or ".join(check.needs for check in checks)
                return Check(either, join([c.was for c in checks if c.was] or [""]))
            wanted = kind == "not"
            for one, inside in read:
                if self._result(inside).get("result") is wanted:
                    check = self._read(one, inside)
                    return Check(_opposite(check.needs), check.was) if wanted else check
            return Check()
        return self._read_one(config, path)

    def _read_one(self, config: dict[str, Any], path: str) -> Check:
        kind = str(config.get("condition") or "")
        if kind == "sun":
            return Check(_sun(config))
        if kind == "time":
            return Check(_time(config))
        ids = _listed(config.get("entity_id"))
        for index, entity_id in enumerate(ids):
            found = self._result(f"{path}/entity_id/{index}")
            if len(ids) > 1 and found.get("result") is not False:
                continue
            return self._read_state(kind, config, entity_id, found)
        if "." in kind:
            # Newer ones say it themselves: "light.is_on" with a target.
            target = config.get("target") or {}
            ids, way = _listed(target.get("entity_id")), kind.split(".")[1]
            if len(ids) == 1 and way.startswith("is_"):
                name = _name(self.hass, ids[0])
                return Check(f"when {name} {way.replace('_', ' ')}")
        return Check()

    def _read_state(
        self, kind: str, config: dict[str, Any], entity_id: str, found: dict[str, Any]
    ) -> Check:
        value = found.get("state")
        if kind == "zone":
            zone = _name(self.hass, str(_listed(config.get("zone"))[0]))
            return Check(f"when {_name(self.hass, entity_id)} is at {zone}")
        if config.get("attribute") or kind not in ("state", "numeric_state"):
            return Check()
        told = value is not None and async_should_expose(
            self.hass, "conversation", entity_id
        )
        if kind == "numeric_state":
            return self._read_number(config, entity_id, value if told else None)
        wanted = [str(one) for one in _listed(config.get("state"))]
        if any(ENTITY_ID.fullmatch(one) for one in wanted) or len(wanted) > 2:
            return Check()
        ways = [_way(self.hass, entity_id, one) for one in wanted]
        ways = [ways[0], *(way.removeprefix("is ") for way in ways[1:])]
        name = _name(self.hass, entity_id)
        if entity_id == EVERYONE:
            return Check("when everyone's away" if wanted == ["0"] else "")
        was = _was(_way(self.hass, entity_id, str(value))) if told else ""
        return Check(f"when {name} {' or '.join(ways)}", f"{name} {was}" if was else "")

    def _read_number(self, config: dict[str, Any], entity_id: str, value: Any) -> Check:
        above, below = config.get("above"), config.get("below")
        if entity_id == EVERYONE:
            nobody = str(below) == "1" and above is None
            someone = str(above) == "0" and below is None
            needs = {nobody: "when everyone's away", someone: "when someone's home"}
            return Check(needs.get(True, ""))
        limits = [limit for limit in (above, below) if limit is not None]
        if any(_number(limit) is None for limit in limits) or not limits:
            return Check()
        name = _name(self.hass, entity_id)
        low, high = (
            None if limit is None else say_number(self.hass, entity_id, limit)
            for limit in (above, below)
        )
        needs = f"above {low}" if high is None else f"below {high}"
        if low and high:
            needs = f"between {low} and {high}"
        was = "" if value is None else say_number(self.hass, entity_id, value)
        return Check(f"when {name} is {needs}", f"it was {was}" if was else "")


def _group(config: Any) -> tuple[str, list[Any]] | None:
    """Return "and", "or" or "not" with its conditions, in both ways to write it."""
    if not isinstance(config, dict):
        return None
    if (kind := config.get("condition")) in GROUPS:
        return kind, _listed(config.get("conditions"))
    return next(((k, _listed(config[k])) for k in GROUPS if k in config), None)


def _opposite(needs: str) -> str:
    """Return "when Alex isn't home" for "when Alex is home"."""
    return needs.replace(" is ", " isn't ", 1) if needs.count(" is ") == 1 else ""


def _was(way: str) -> str:
    return way.replace("is ", "was ", 1).replace("sees ", "saw ", 1)


def _name(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    return state.name if state else entity_id.split(".")[-1].replace("_", " ")


def area_of(hass: HomeAssistant, entity_id: str) -> str:
    """Return the room of a device, as in "the Hallway"."""
    entry = er.async_get(hass).async_get(entity_id)
    device = dr.async_get(hass).async_get(entry.device_id or "") if entry else None
    area_id = (entry and entry.area_id) or (device and device.area_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return the([area.name]) if area else ""


def _way(hass: HomeAssistant, entity_id: str, value: str) -> str:
    """Return "is away", "is open" or "sees motion" for what Home Assistant stores."""
    domain = entity_id.split(".")[0]
    if domain in ("person", "device_tracker"):
        places = {HOME: "home", AWAY: "away"}
        return f"is {places.get(value) or f'at {value}'}"
    state = hass.states.get(entity_id)
    verbs = verbs_of(state) if state else None
    on = is_on(State(entity_id, value or "unknown"))
    if verbs is None or on is None:
        return f"is {value.replace('_', ' ')}"
    if verbs == SAW_MOTION:
        return "sees motion" if on else "sees no motion"
    return f"is {verbs[0 if on else 1].way}"


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def say_number(hass: HomeAssistant, entity_id: str, value: Any) -> str:
    """Say "67°F" or "120 W"."""
    state = hass.states.get(entity_id)
    unit = str(state.attributes.get("unit_of_measurement") or "") if state else ""
    number = _number(value)
    if number is None:
        return str(value)
    space = "" if not unit or unit[0] in "°%" else " "
    return f"{round(number, 1):g}{space}{unit}"


def _offset(config: dict[str, Any], name: str = "offset") -> bool:
    return bool(re.search(r"[1-9]", str(config.get(name) or "")))


def _sun(config: dict[str, Any]) -> str:
    if _offset(config, "after_offset") or _offset(config, "before_offset"):
        return ""
    after, before = config.get("after"), config.get("before")
    if (after, before) == ("sunset", "sunrise"):
        return "when it's dark"
    if (after, before) == ("sunrise", "sunset"):
        return "during the day"
    if after and before:
        return ""
    return f"after {after}" if after else f"before {before}"


def _time(config: dict[str, Any]) -> str:
    clocks = []
    for name in ("after", "before"):
        value = config.get(name)
        clock = dt_util.parse_time(str(value)) if value else None
        if value and not clock:
            return ""
        now = dt_util.now()
        clocks.append(
            clock and say_clock(now.replace(hour=clock.hour, minute=clock.minute))
        )
    after, before = clocks
    days = [str(day).lower()[:3] for day in _listed(config.get("weekday"))]
    names = {day[:3]: f"{day.capitalize()}s" for day in WEEKDAYS}
    on_days = ""
    if days:
        on_days = {tuple(WORKDAYS): "weekdays", tuple(WEEKEND): "weekends"}.get(
            tuple(sorted(days, key=list(names).index))
        ) or join([names[day] for day in days])
        on_days = f"on {on_days}"
    if after and before:
        return " ".join(filter(None, (f"between {after} and {before}", on_days)))
    clock = f"after {after}" if after else f"before {before}" if before else ""
    return " ".join(filter(None, (clock, on_days)))


def say_trigger(hass: HomeAssistant, trigger: Trigger | None) -> str:
    """Say what set an automation off: "when there was motion in the hallway".

    Nothing for a time, and for what isn't exposed to Assist.
    """
    if not trigger:
        return ""
    if trigger.source == "Home Assistant starting":
        return "when Home Assistant started"
    entity_id, value = trigger.entity_id, trigger.state
    state = hass.states.get(entity_id) if entity_id else None
    if not (state and value) or state.domain == "sun":
        return ""
    if not async_should_expose(hass, "conversation", entity_id):
        return ""
    if state.domain in ("person", "device_tracker"):
        places = {HOME: "came home", AWAY: "left"}
        return f"when {state.name} {places.get(value) or f'got to {value}'}"
    if state.domain in ("event", "button", "input_button"):
        return f"when {state.name} was pressed"
    if "numeric state" in trigger.source or _number(value) is not None:
        return f"when {state.name} was {say_number(hass, entity_id, value)}"
    verbs, on = verbs_of(state), is_on(State(entity_id, value))
    if verbs is None or on is None:
        return f"when {state.name} changed to {value.replace('_', ' ')}"
    if verbs == SAW_MOTION and (place := area_of(hass, entity_id)):
        return f"when {'there was motion' if on else 'the motion stopped'} in {place}"
    return f"when {state.name} {say_did(verbs[0 if on else 1])}"


def say_sun(hass: HomeAssistant, automation: str, trigger: Trigger | None) -> str:
    """Return "at sunset" for an automation that starts at that very moment."""
    if not trigger or not (event := SUN_EVENT.search(trigger.source)):
        return ""
    triggers = _part(_config(hass, automation), "trigger")
    if any(_offset(step) for step in _steps(triggers)):
        return ""
    return f"at {event[1].lower()}"
