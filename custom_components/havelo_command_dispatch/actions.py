"""Turns the AI's filled-in form into service calls, and says what happened."""

import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError

from .forms import (
    CALENDAR,
    DOMAIN_KINDS,
    DOWN,
    JOINED,
    LEFT_ALONE,
    LIGHT_HINTS,
    MORE,
    ON_OFF,
    SIMPLE,
    STOPS,
    UP,
    WEATHER,
    calls_for,
    has_more_parts,
    is_one,
    is_question,
    kinds_in,
    moves_slightly,
)
from .home import KINDS, Device, Home, words
from .others import Others, busy_players, join, only_humidifiers_on, the

_LOGGER = logging.getLogger(__name__)

DOMAINS = {domain_kind: domain for domain, domain_kind in KINDS.items()}
ASK_ROOM = "Which room?"
# "All but the landing" names what to leave alone.
EXCEPT = re.compile(
    r"\b(?:except(?: for)?|excluding|besides|apart from|other than|without|but(?: not)?"
    r"|but (?:leave|keep)|leave|keep) ((?:(?!\b(?:turn|switch|shut|close|open|dim|set|but)\b)"
    r"[^,.;])+)",
    re.IGNORECASE,
)
CLEAR_EXCEPTION = re.compile(
    r"^(except|excluding|besides|apart|other than|but (not|leave|keep|do not|don['’]?t))\b",
    re.IGNORECASE,
)
MORE_OF_IT = re.compile(
    r"\b(on|open|raise|lift|brighten|brighter|set|percent|\d+)\b|%", re.IGNORECASE
)
BRIGHTER = re.compile(
    r"\b(?:brighte\w*|more|up|raise|increase|boost|higher)\b", re.IGNORECASE
)
RAISES = ("on", "open", "brighten", "set")
LESS_OF_IT = re.compile(
    r"\b(off|out|dark|darker|kill|cut|close|shut|down|lower|dim|stop|pause|quiet|bed"
    r"|sleep|asleep|leaving|night)\b",
    re.IGNORECASE,
)
LOWER = re.compile(r"\b(down(?! (here|there))|lower|dim|drop)\b", re.IGNORECASE)
LOWERS = ("off", "close", "dim")
HOT = set("hot boiling roasting baking sweating sweltering stuffy muggy warm".split())
BED = re.compile(r"\bin bed\b", re.IGNORECASE)
# Words around a name that don't say which device it is.
NOT_A_NAME = set(
    "do dont touch change the my a an that this those these one ones it all leave keep not alone please"
    " light shade blind curtain fan switch on off open closed"
    " in of for from to at is are be as".split()
)
EVERY = re.compile(r"\b(all|every\w*|other\w*|rest)\b", re.IGNORECASE)
# Said outright, the whole home is not a guess.
WHOLE_HOME = re.compile(
    r"\b(everywhere|every (single )?(light|lamp|shade|blind|curtain|fan|room)"
    r"|(whole|entire) (house|home|place|flat|apartment)|(in|of) the (house|home)|all of them)\b",
    re.IGNORECASE,
)
# "Half the brightness" is half of what it is now, not a setting of 50 percent.
HALVE = re.compile(
    r"\bhalve\b|\bhalf the (brightness|light|level)|\b(in|by) half\b", re.IGNORECASE
)
LEVEL = re.compile(
    r"\b(?:on|to|at|down|it) (low|medium|high)\b|\b(gentl[ey]|slow(?:ly)?)\b",
    re.IGNORECASE,
)
SPEEDS = {
    "fans": {"low": 33, "medium": 66, "high": 100},
    "lights": {"low": 25, "medium": 50, "high": 100},
}
WAY_DOWN = re.compile(r"\b(way|right|all the way) down\b", re.IGNORECASE)
_PART = r"(?:\d+|half|halfway|(?:a |one |three )?quarters?|(?:a |one |two )?thirds?)"
# Plurals are gone here, see words().
KIND_ON_OFF = re.compile(r"\b(?:(\w+) )?(light|lamp|fan) (on|off)\b")
ON_AND_OFF = ("climate", "humidifier", "media_player")
STOPS_AT = re.compile(
    rf"\b{_PART} ?(?:percent|%)?(?: of the way)? (?:open|up)\b"
    rf"|\bto (?:(?:about|around|roughly|like|just) )*{_PART}\b",
    re.IGNORECASE,
)
FULLY = re.compile(
    r"\b(all the way|full|fully|max|maximum|highest|brightest)\b(?! down)",
    re.IGNORECASE,
)
PART_OF_THE_WAY = re.compile(
    r"\b(three quarters|two thirds|half|quarter|third) of the way\b", re.IGNORECASE
)
PARTS = {
    "quarter": 25,
    "third": 33,
    "half": 50,
    "two thirds": 67,
    "three quarters": 75,
}
ALREADY = " already."
NONE_FOUND = "I didn't find any "
HERE = re.compile(
    r"\b(in here|this room|(?<!out )(?<!are )(?<!is )(?<!man's )here)\b", re.IGNORECASE
)
SHADE_HINTS = re.compile(
    r"\b(sun|sunny|glare|daylight|outside|privacy|open|close|shut|up|down)\b",
    re.IGNORECASE,
)
SAID_ON = re.compile(
    r"\b(turn|switch)\b(?:\W+\w+){0,5}?\W+on\b|\b(run|start)\b"
    r"|\bget\b(?:\W+\w+){1,4}?\W+(going|running|started)\b",
    re.IGNORECASE,
)
# "Everything off" and "what's on" also cover TVs and music.
ALL_OFF = re.compile(
    r"\b(everything|nothing|anything|it all|all of it|the whole \w+)\b", re.IGNORECASE
)
ANYTHING_ON = re.compile(
    r"\b(what|anything|everything|something|nothing|things?)\b.*\b(on|running)\b",
    re.IGNORECASE,
)
SUN = re.compile(r"\b(sun|sunny|sunlight|glare|daylight|outside)\b", re.IGNORECASE)
# "Leave the music on but turn off the lights" is only about the lights.
COZY = {"cozy", "cosy", "relaxing", "romantic", "mellow"}
NO_HEAT = re.compile(
    r"\b(no more|kill|cut|stop|end|done with)( the| with the)? (heat|heating|ac|cooling)\b",
    re.IGNORECASE,
)
SAID_OFF = re.compile(r"\b(turn|switch|shut)\b(?:\W+\w+){0,5}?\W+off\b", re.IGNORECASE)


@dataclass
class Outcome:
    """What to say, and whether an answer is needed first."""

    said: list[str] = field(default_factory=list)
    asks: bool = False
    changed: bool = False
    nothing_there: bool = False
    idle: list[str] = field(default_factory=list)


def _is_on(state: State) -> bool:
    return state.state in ("on", "open", "opening")


def _is_at(state: State, on: bool) -> bool:
    """Whether a device was already fully on or off, or open or closed."""
    if on and state.domain == "cover":
        return _is_on(state) and _level(state) in (None, 100)
    return _is_on(state) == on


def _level(state: State) -> int | None:
    """Return brightness, position or speed in percent."""
    if state.domain == "light":
        raw = state.attributes.get("brightness")
        return None if raw is None else round(raw / 2.55)
    key = "current_position" if state.domain == "cover" else "percentage"
    return state.attributes.get(key)


def _has_level(state: State) -> bool:
    if state.domain == "light":
        modes = state.attributes.get("supported_color_modes") or []
        return any(mode not in ("onoff", "unknown") for mode in modes)
    features = state.attributes.get("supported_features") or 0
    return bool(features & {"cover": 4, "fan": 1}.get(state.domain, 0))


def _call(
    do: str, percent: int | None, state: State
) -> tuple[str, dict[str, Any]] | None:
    """Pick the service for one device, or None when it needs no change."""
    domain, lit, now = state.domain, _is_on(state), _level(state)
    target: int | None = None
    if do in ("off", "close"):
        # "Close it 25 percent" leaves a shade three quarters open.
        target = 100 - percent if domain == "cover" and percent is not None else 0
    elif do in ("on", "open"):
        target = 100 if percent is None else percent
    elif do == "set":
        target = percent
    elif do == "nudge":
        target = min(100, max(0, (100 if now is None and lit else now or 0) + percent))
    elif do == "dim":
        if not lit:
            return None
        now = 100 if now is None else now
        # Half as bright, but never brighter than it was, and never off.
        target = max(min(5, now), now // 2, 1) if percent is None else min(percent, now)
    elif do == "brighten":
        now = (now or 0) if lit else 0
        target = min(100, max(now + 25, 50)) if percent is None else max(percent, now)
    if target is None:
        return None
    if domain == "switch":
        return ("turn_on" if target else "turn_off"), {}
    if domain == "cover":
        if target in (0, 100) or not _has_level(state):
            return ("close_cover" if target == 0 else "open_cover"), {}
        return "set_cover_position", {"position": target}
    if target == 0:
        return "turn_off", {}
    if not _has_level(state) or (do == "on" and percent is None):
        return "turn_on", {}
    key = "brightness_pct" if domain == "light" else "percentage"
    return "turn_on", {key: target}


LIGHT_UP = re.compile(r"\b(light|lit) up\b", re.IGNORECASE)


def close_devices(home: Home, text: str) -> list[Device]:
    """Find devices that may have been called by part of their name."""
    kept = exceptions(home, text)
    asks = is_question(text)
    to_do = [
        device
        for device in home.others
        if device.domain not in ("sensor", "binary_sensor", "todo", "weather", "cover")
    ]
    pool = [*home.devices, *(home.others if asks else to_do)]
    pool = [device for device in pool if device not in kept.devices]
    # A scene can only start, so "stop the noise machine" isn't one.
    if STOPS.search(text):
        pool = [device for device in pool if device.domain != "scene"]
    # A full name beats a word that some other name happens to share.
    named = home.named(kept.rest, among=pool)
    # "The whole house" is not the speaker group with that name.
    close = [d for d in named if home.is_telling(d)] or home.close_to(kept.rest, pool)
    # "The christmas lights" are not the switch that sets their effects, but an
    # exhaust fan is often a switch.
    # "Light up my little statue" doesn't say that it is a light.
    if said := kinds_in(LIGHT_UP.sub(" ", text)):
        close = [
            device
            for device in close
            if DOMAIN_KINDS[device.domain] in said
            or (
                device.domain == "switch"
                and said & {"fans", "lights"}
                and kinds_in(device.name) & said
            )
        ]
    # A full name is found without the AI, unless something else is asked as well.
    if not has_more_parts(text) and home.named(kept.rest):
        return []
    return close


def _pick(
    home: Home, action: dict[str, Any], domain: str, text: str
) -> tuple[list[Device], bool]:
    """Find the devices an action is about, and whether they were named."""
    where, skip = action.get("where") or [], action.get("except") or []
    kept = exceptions(home, text)
    if name := action.get("device"):
        same = [d for d in home.devices if d.name == name and d.domain == domain]
        return [d for d in same if not where or d.area in (*where, None)], True

    if names := action.get("devices"):
        same = [d for d in home.devices if d.name in names and d.domain == domain]
        return [d for d in same if not where or d.area in where], True

    def fits(device: Device) -> bool:
        # A bathroom fan is often a wall switch.
        return device.domain == domain or (
            domain == "fan"
            and device.domain == "switch"
            and "fan" in words(device.name)
        )

    pool = [
        device
        for device in home.devices
        if fits(device)
        and device not in kept.devices
        and device.name not in action.get("apart", ())
    ]
    if where:
        chosen = [d for d in pool if d.area in where and d.area not in skip]
        if not chosen:
            chosen = [
                d for d in pool if any(r.lower() in d.name.lower() for r in where)
            ]
    elif action["scope"] == "whole home":
        chosen = [d for d in pool if d.domain == domain and d.area not in skip]
    else:
        chosen = []
    named = [device for device in home.named(kept.rest, where) if device in pool]
    if named and not (inside := [device for device in named if device in chosen]):
        # They named it for another part of the request.
        if chosen and where and action.get("one_of_several"):
            named = []
    if named:
        return inside or named, True
    return chosen, False


def _asks_for_more(text: str) -> bool:
    """Whether something should come on or open, apart from what is left alone.

    "Leave the landing on" must never turn on, open or brighten anything else.
    """
    return bool(MORE_OF_IT.search(EXCEPT.sub(" ", text)))


@dataclass
class Exceptions:
    """What to leave alone, and what was asked apart from single devices."""

    devices: list[Device]
    rooms: list[str]
    rest: str


def exceptions(home: Home, text: str) -> Exceptions:
    """Read what follows "except": devices, or whole rooms."""
    every = EVERY.search(text)
    kept = Exceptions([], [], text)
    pool = [*home.devices, *(d for d in home.others if d.domain in MORE)]

    def read(match: re.Match[str]) -> str:
        # "Keep the lamp on" is only an exception next to something wider.
        if not (every or CLEAR_EXCEPTION.search(match[0])):
            return match[0]
        parts = re.split(r"\band\b", match[1], flags=re.IGNORECASE)
        others = []
        for part in parts:
            own = set(words(part)) - NOT_A_NAME
            devices = []
            # "This room" doesn't say which one.
            if own - {"room"} and not (rooms := home.rooms_like(own)):
                devices = [
                    device
                    for device in pool
                    if any(
                        own <= {*words(name), *words(device.area or "")}
                        for name in (device.name, *device.aliases)
                    )
                ]
            elif own - {"room"}:
                kept.rooms.extend(rooms)
            if not devices and not (own and home.rooms_like(own)):
                # "The pendants over the sink" is part of a name.
                devices = home.close_to(part, home.devices)
            kept.devices.extend(devices)
            if not devices:
                others.append(part)
        if len(others) == len(parts):
            return match[0]
        said = match[0][: match.start(1) - match.start()]
        return f"{said}{' and '.join(others)} " if any(map(str.strip, others)) else " "

    kept.rest = EXCEPT.sub(read, text)
    return kept


def _place(action: dict[str, Any]) -> str:
    where = action.get("where") or []
    if where:
        return f" in {the(where)}"
    return f" outside {the(action['except'])}" if action.get("except") else ""


@dataclass
class Step:
    """One action with the devices it is about."""

    do: str
    kind: str
    percent: int | None
    states: list[State]
    named: bool
    place: str


async def async_run(
    hass: HomeAssistant,
    home: Home,
    actions: list[dict[str, Any]],
    text: str,
    context: Context,
    here: str | None,
) -> Outcome:
    """Carry out the actions."""
    steps: list[Step] = []
    others: list[dict[str, Any]] = []
    question = None
    # "Everything off" means lights and fans. Shades close when asked to.
    if any(a["do"] == "off" and a["what"] != "shades" for a in actions):
        actions = [a for a in actions if (a["do"], a["what"]) != ("off", "shades")]
    kept = set().union(*(kinds_in(said) for said in LEFT_ALONE.findall(text)))
    kept &= set(MORE.values()) - kinds_in(LEFT_ALONE.sub(" ", text))
    actions = [a for a in actions if a["what"] not in kept] or actions
    # Someone who only says "lights" doesn't want the shades moved as well.
    kinds_said = kinds_in(text)
    hinted = {"lights"} if LIGHT_HINTS.search(text) else set()
    asked = (
        [
            a
            for a in actions
            if is_one(a) or a["what"] in {*kinds_said, *hinted, "everything"}
        ]
        if kinds_said
        else []
    )
    if asked:
        # "Tom's radiator" next to "lights" has a room that nothing else is about.
        covered = {room for a in asked for room in a.get("where") or ()}
        apart = set(home.rooms_in(text)) - covered
        asked += [
            a
            for a in actions
            if a not in asked
            and (
                a["what"] in (WEATHER, CALENDAR)
                or calls_for(text, a)
                or apart & set(a.get("where") or ())
            )
        ]
    # Nor does someone who never mentions the sun, or opening and closing.
    if not asked and len(actions) > 1 and not SHADE_HINTS.search(text):
        actions = [a for a in actions if a["what"] != "shades"] or actions
    # One question about the weather is enough, and the exact one is best.
    skies = [a for a in actions if a["what"] == WEATHER]
    if len(skies) > 1:
        best = next((a for a in skies if a.get("about") != "general"), skies[0])
        actions = [a for a in actions if a["what"] != WEATHER or a is best]
    outdoors = all(a["what"] in (WEATHER, CALENDAR) for a in actions)
    # "Is the back door open, there's a draught in here" is about that door.
    known = all(is_one(a) for a in actions) or (
        is_question(text) and home.named(text, among=[*home.devices, *home.others])
    )
    if HERE.search(text) and not (home.rooms_in(text) or outdoors or known):
        if here is None and home.rooms:
            return Outcome([ASK_ROOM], asks=True)
        if here:
            actions = asked = [
                a if is_one(a) else {**a, "where": [here]} for a in asked or actions
            ]
    actions = settle_conflicts(asked or actions, text)
    kept = exceptions(home, text)
    if kept.devices or kept.rooms:
        if not (actions := drop_excepted(actions, text)):
            return Outcome(["I haven't changed anything."])
    if not (kinds_said or hinted) and ANYTHING_ON.search(text):
        if all(a["do"] == "check" and a["what"] in SIMPLE for a in actions):
            actions = [{**actions[0], "what": "everything"}]
    if not (kinds_said or hinted) and ALL_OFF.search(text):
        actions = _merge_off(actions)
    single, extras = len(actions) == 1, []
    apart = {action["device"] for action in actions if "device" in action}
    apart |= {name for action in actions for name in action.get("devices", ())}
    for action in actions:
        if not is_one(action):
            taken = rooms_of(actions, action)
            action = settle_rooms(home, action, text, taken)
            action |= {"apart": apart, "one_of_several": not single}
            # "Which is warmer, the attic or the garage" is about both.
            said = home.rooms_in(text)
            if single and action["do"] == "check" and set(action["where"]) < set(said):
                action["where"] = said
        if single:
            action = _obey_on_off(action, text)
        if action["what"] not in (*DOMAINS, "everything"):
            others.append(action)
            continue
        kinds = [action["what"]]
        if action["what"] == "everything":
            kinds = ["lights", "fans"]
            if action["do"] == "check":
                kinds += ["switches", "shades"]
                extras = [
                    ("TVs and speakers", busy_players(hass, home, action)),
                    ("humidifiers", only_humidifiers_on(hass, home, action)),
                ]
        if action["do"] == "off" and not (kinds_said or hinted or is_one(action)):
            players = {**action, "what": "TV or speaker", "do": "all off"}
            whole = action["what"] == "everything" or ALL_OFF.search(text)
            if whole and players not in others:
                others.append(players)
        for kind in kinds:
            step = _plan(hass, home, action, kind, text, here)
            if isinstance(step, Step):
                step = _dim_instead(hass, home, action, step, text, here)
            if isinstance(step, str):
                question = question or step
            elif step not in steps:
                steps.append(step)
    if question and not steps and not others:
        return Outcome([question], asks=True)
    found = any(step.states for step in steps) or any(on for _, on in extras)
    if not others and not found:
        place = steps[0].place if steps else ""
        kind = steps[0].kind if steps else "devices"
        return Outcome([f"{NONE_FOUND}{kind}{place}."], nothing_there=True)
    outcome = Outcome()
    checks = [step for step in steps if step.do == "check"]
    if len(checks) > 1:
        outcome.said.append(_overview(home, checks, extras, text))
        steps = [step for step in steps if step.do != "check"]
    for step in steps:
        await _async_carry_out(hass, home, step, text, context, outcome)
    for action in others:
        reply = await Others(hass, home, action, text, context, here).async_run()
        if reply.said and reply.said not in outcome.said:
            outcome.said.append(reply.said)
        outcome.asks = outcome.asks or reply.asks
        outcome.changed = outcome.changed or reply.changed
    # "Everything off" covers lights and fans; don't also report the idle ones.
    if (
        len(outcome.said) > 1
        and outcome.changed
        and len(kinds_said | hinted) < 2
        and len(home.rooms_in(text)) < 2
    ):
        outcome.said = [said for said in outcome.said if said not in outcome.idle]
    elif len(outcome.said) > 1 and set(outcome.said) == set(outcome.idle):
        if steps[0].do == "off" and not (kinds_said or hinted):
            outcome.said = [f"Everything{steps[0].place} is off already."]
    home.changed = home.changed or outcome.changed
    return outcome


def drop_excepted(actions: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Drop what was only said about an exception, which says nothing of the rest."""
    if not _asks_for_more(text):
        actions = [a for a in actions if a["do"] not in RAISES]
    if not LESS_OF_IT.search(EXCEPT.sub(" ", text)):
        actions = [a for a in actions if a["do"] not in LOWERS]
    return actions


def drop_left_alone(
    home: Home, actions: list[dict[str, Any]], text: str
) -> list[dict[str, Any]]:
    """Drop what the AI wants to do in a room that was only named to leave alone."""
    alone, rest = " ".join(LEFT_ALONE.findall(text)), LEFT_ALONE.sub(" ", text)
    # "Leave the telly on" is about the lounge, where that is.
    pool = [*home.devices, *home.others] if alone else []
    areas = {device.area for device in home.named(alone, among=pool)}
    ways = {way.lower() for way in ON_OFF.findall(alone)}
    ways -= {way.lower() for way in ON_OFF.findall(rest)}
    kinds = kinds_in(alone)
    # Leaving the TV on is nothing to do, next to stopping the music in that room.
    actions = [
        action
        for action in actions
        if is_one(action) or action["what"] not in kinds or action["do"] not in ways
    ] or actions
    kept = [
        action
        for action in actions
        if is_one(action)
        # "Keep the kitchen lights at 50 percent" is something to do.
        or action["do"] not in ("on", "off", "open", "close", "pause")
        or not (where := action.get("where"))
        or not alone
        or any(
            home.points_to(rest, room)
            or not (home.points_to(alone, room) or room in areas)
            for room in where
        )
    ]
    return kept or actions


def add_named(
    home: Home, actions: list[dict[str, Any]], text: str
) -> list[dict[str, Any]]:
    """Add "telly off" when the AI missed it among everything else."""
    kept, said = exceptions(home, LEFT_ALONE.sub(" ", text)), words(text)
    pool = [*home.devices, *(d for d in home.others if d.domain in ON_AND_OFF)]
    missed: list[dict[str, Any]] = []
    for device in home.named(kept.rest, among=pool):
        what, where = DOMAIN_KINDS[device.domain], [device.area] if device.area else []
        if any(
            action["what"] in (what, "everything")
            and device.name
            in action.get("devices", [action.get("device", device.name)])
            and set(where) <= set(action.get("where") or where)
            for action in (*actions, *missed)
        ):
            continue
        name = " ".join(words(device.name))
        if found := re.search(rf"\b{re.escape(name)} (on|off)\b", " ".join(said)):
            action = {"device": device.name, "what": what, "do": found[1]}
            missed.append({**action, "scope": "rooms", "where": where})
    # "Light on, shades closed and the fan on low" in one room.
    rooms = home.rooms_in(kept.rest)
    for match in KIND_ON_OFF.finditer(" ".join(words(kept.rest))):
        what = "fans" if match[2] == "fan" else "lights"
        # "Christmas lights off" is one of them, not the lights in that room.
        if home.hints_at(match[1] or "", " ".join(d.name for d in home.devices)):
            continue
        if len(rooms) == 1 and not any(
            action["what"] in (what, "everything")
            or what in kinds_in(action.get("device") or "")
            for action in (*actions, *missed)
        ):
            place = {"scope": "rooms", "where": rooms}
            missed.append({"what": what, "do": match[3], **place})
    return [*actions, *missed]


def drop_unasked_lights(
    actions: list[dict[str, Any]], text: str
) -> list[dict[str, Any]]:
    """Drop the light that the AI turns on to get a room "nice and warm"."""
    if kinds_in(text) or LIGHT_HINTS.search(text) or SAID_ON.search(text):
        return actions
    kept = [a for a in actions if (a["what"], a["do"]) != ("lights", "on")]
    return kept if any(calls_for(text, action) for action in kept) else actions


def settle_conflicts(actions: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Drop an "off" the AI added next to the "on" the person asked for."""
    on, off = bool(SAID_ON.search(text)), bool(SAID_OFF.search(text))
    if on == off:
        if LESS_OF_IT.search(text):
            return actions
        lit = {action["what"] for action in actions if action["do"] == "on"}
        return [a for a in actions if a["do"] != "off" or a["what"] not in lit]
    want, other = ("on", "off") if on else ("off", "on")

    def target(action: dict[str, Any]) -> tuple[Any, ...]:
        where = tuple(action.get("where") or ())
        return action["what"], action.get("device"), where

    wanted = {target(action) for action in actions if action["do"] == want}
    return [a for a in actions if a["do"] != other or target(a) not in wanted]


def _merge_off(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn "shut it all down" into one action, whatever parts the AI listed.

    Plugs stay on unless they are mentioned: one may run a fridge or a purifier.
    """
    merged: list[dict[str, Any]] = []
    for action in actions:
        simple = action["what"] in SIMPLE and not is_one(action)
        if action["do"] == "off" and simple:
            action = {**action, "what": "everything"}
        if action not in merged:
            merged.append(action)
    return merged


def _dim_instead(
    hass: HomeAssistant,
    home: Home,
    action: dict[str, Any],
    step: Step,
    text: str,
    here: str | None,
) -> Step:
    """When a room is too bright and its shades are closed, it's the lights."""
    if (
        (step.kind, step.do) != ("shades", "close")
        or not {"bright", "brightness"} & set(words(text))
        or "shades" in kinds_in(text)
        or SUN.search(text)
        or any(_is_on(state) for state in step.states)
    ):
        return step
    lights = {**action, "what": "lights", "do": "dim"}
    instead = _plan(hass, home, lights, "lights", text, here)
    if isinstance(instead, Step) and any(_is_on(state) for state in instead.states):
        return instead
    return step


def _obey_on_off(action: dict[str, Any], text: str) -> dict[str, Any]:
    """Trust a plain "turn on" or "turn off" over the AI's reading of it."""
    on, off = bool(SAID_ON.search(text)), bool(SAID_OFF.search(text))
    if on != off and action["do"] == ("off" if on else "on"):
        return {**action, "do": "on" if on else "off"}
    if off and not on and action["do"] in ("warmer", "cooler"):
        return {**action, "do": "off"}
    said = set(words(text))
    if action["what"] == "fans" and action["do"] == "off" and HOT & said:
        if not LESS_OF_IT.search(BED.sub("", text)):
            return {**action, "do": "on"}
    up, down = bool(UP & said), bool(DOWN & said)
    if action["what"] == "thermostat" and NO_HEAT.search(text):
        if not (up or down or re.search(r"\d", text)):
            return {**action, "do": "off"}
    # Turning the AC down can mean making it warmer, so that is left to the AI.
    if up != down and not {"ac", "air"} & said:
        for higher, lower in (("warmer", "cooler"), ("louder", "quieter")):
            if action["do"] in (higher, lower):
                return {**action, "do": higher if up else lower}
    return action


def rooms_of(actions: list[dict[str, Any]], but: dict[str, Any]) -> set[str]:
    """Return the rooms that the other actions are about."""
    others = (action for action in actions if action is not but)
    return {room for other in others for room in other.get("where") or ()}


def settle_rooms(
    home: Home, action: dict[str, Any], text: str, taken: set[str] | None = None
) -> dict[str, Any]:
    """Check the AI's rooms against the person's own words."""
    where = [room for room in action.get("where") or [] if room in home.rooms]
    kept = exceptions(home, text)
    # The den in "except the den lamp" isn't a room to skip.
    named = home.rooms_in(kept.rest)
    skip = [room for room in action.get("except") or [] if room in named]
    skip += [room for room in dict.fromkeys(kept.rooms) if room not in skip]
    said = [room for room in named if room not in skip]
    simple = any(device.domain in KINDS for device in kept.devices)
    if simple and not said:
        # The room of what is left alone isn't where the rest is.
        where = [room for room in where if home.points_to(kept.rest, room)]
    where = said if simple and said else [room for room in where if room not in skip]
    # A room without this kind of device isn't on the AI's list, so it may have
    # picked another one. "Bedroom" for "Spare Bedroom" is fine.
    fits = any(
        set(words(room)) <= set(words(other)) for room in said for other in where
    )
    # Those rooms may be about another part: "the heating to 18 and the kitchen
    # music off", or "porch lights on and the chandelier in the dining room".
    apart = bool(taken) and set(said) <= taken
    if apart and where:
        # "Back" in "the study, back blinds closed" is about those, not the back porch.
        pool = [*home.devices, *home.others]
        inside = [d for d in pool if d.area in said and d.area not in where]
        named = home.named(kept.rest, said, inside)
        used = {word for device in named for word in words(device.name)}
        left = " ".join(word for word in words(kept.rest) if word not in used)
        apart = all(home.points_to(left, room) for room in where)
    else:
        apart = apart and action["what"] in MORE.values()
    if said and not (skip or fits or apart):
        where = said
    elif len(where) > 3 and not said:
        where = []
    scope = "rooms" if where else "whole home"
    return {**action, "scope": scope, "where": where, "except": skip}


def _plan(
    hass: HomeAssistant,
    home: Home,
    action: dict[str, Any],
    kind: str,
    text: str,
    here: str | None,
) -> Step | str:
    """Find the devices, or return the question to ask first."""
    do, percent, domain = action["do"], action.get("percent"), DOMAINS[kind]
    devices, named = _pick(home, action, domain, text)
    leaves = EXCEPT.search(text)
    whole = WHOLE_HOME.search(text) or (
        EVERY.search(text) and (leaves or not home.rooms)
    )
    if leaves and not _asks_for_more(text):
        whole = None
    broad = not action["where"] and not named and not (whole and devices)
    # One guess must not light the whole home, or cut power to every plug in it.
    risky = do in RAISES and (domain != "cover" or bool(leaves and not whole))
    if do != "check" and broad and (risky or domain == "switch" or not devices):
        if here is None:
            return ASK_ROOM if home.rooms else f"Which {kind}?"
        action = {**action, "where": [here]}
        devices, named = _pick(home, action, domain, text)
    # Two rooms may each have a "Reading Lamp".
    rooms = list(dict.fromkeys(d.area for d in devices if d.area))
    twins = named and len({d.name for d in devices}) == 1 and len(rooms) > 1
    if twins and do in RAISES and not home.rooms_in(text):
        if here not in rooms:
            home.choices = home.choices or rooms
            return f"Which one: {join(rooms, 'or')}?"
        devices = [d for d in devices if d.area in (here, None)]
    if (
        (kind in SPEEDS and do in ("on", "set", "dim", "brighten"))
        and (level := LEVEL.search(_part_about(kind, text)))
        and not re.search(r"\d|\bpercent\b", text)
    ):
        do, percent = "set", SPEEDS[kind][(level[1] or "low").lower()]
    if domain == "switch":
        do, percent = "on" if do == "set" else do, None
    if do == "set" and percent is None:
        return "To what percent?"
    if home.only is not None:
        devices = [d for d in devices if d.entity_id in home.only]
    states = [s for d in devices if (s := hass.states.get(d.entity_id))]
    if kind == "shades" and do != "check" and percent is None and moves_slightly(text):
        step = 10 if re.search(r"\b(crack|inch)\b", text, re.IGNORECASE) else 25
        percent = step if do in ("on", "open", "brighten") else -step
        do = "nudge"
    # "Lower them a third of the way" starts from where they are.
    if kind == "shades" and (part := PART_OF_THE_WAY.search(text)):
        if way := {"raise", "lower"} & set(words(text)):
            percent = PARTS[part[1].lower()] * (1 if way == {"raise"} else -1)
            do = "nudge"
    if kind == "shades" and percent in (0, 100) and do in ("set", "open"):
        do, percent = "open" if percent else "close", None
    # "Down to a quarter open" says where to stop, not how much to close.
    if kind == "shades" and do == "close" and percent and STOPS_AT.search(text):
        do = "set"
    # The AI may write closed as 0 or as 100 percent.
    if kind == "shades" and do in ("off", "close") and percent in (0, 100):
        percent = None
    if do == "brighten" and percent is None and FULLY.search(text):
        percent = 100
    if kind == "lights" and do in ("set", "dim", "brighten") and HALVE.search(text):
        do, percent = "dim", None
    elif kind == "lights" and do == "dim" and percent is None and WAY_DOWN.search(text):
        percent = 10
    # "Take the lights down to 20 percent" doesn't turn on the one that is off.
    if kind == "lights" and do == "set" and percent and not named:
        if LOWER.search(text):
            states = [state for state in states if _is_on(state)] or states
    if kind == "lights" and not named and percent is None:
        do, percent, states = _read_mood(do, states, text)
    place = _place(action)
    skip, where = action.get("except") or [], action.get("where")
    left = [
        d.name
        for d in exceptions(home, text).devices
        if d.domain == domain and d.area not in skip and (not where or d.area in where)
    ]
    if left and not named:
        place += f" except {join(left) if len(left) < 4 else 'the ones you named'}"
    return Step(do, kind, percent, states, named, place)


def _part_about(kind: str, text: str) -> str:
    """Leave out the parts about other kinds: "lights on and the fan on low"."""
    parts = JOINED.split(text)
    return " ".join(p for p in parts if not kinds_in(p) or kind in kinds_in(p))


def _read_mood(
    do: str, states: list[State], text: str
) -> tuple[str, int | None, list[State]]:
    """Pick what helps when someone describes a room instead of asking for lights."""
    lit = [state for state in states if _is_on(state)]
    if do in ("on", "brighten") and COZY & set(words(text)):
        return ("dim", None, lit) if lit else ("set", 30, states)
    ready = [state for state in states if state.state not in ("unavailable", "unknown")]
    # In a mostly dark room, "help me out" means lights on. "More light" is a level.
    if do == "brighten" and len(lit) * 2 <= len(ready) and not BRIGHTER.search(text):
        return "on", None, states
    # "It's gloomy in here" with most lights on means they are too dim.
    if (
        do == "on"
        and len(lit) * 2 > len(ready)
        and "lights" not in kinds_in(text)
        and not re.search(r"\bon\b", text, re.IGNORECASE)
        and any(_has_level(state) and (_level(state) or 0) < 95 for state in lit)
    ):
        return "brighten", None, lit
    return do, None, states


async def _async_carry_out(
    hass: HomeAssistant,
    home: Home,
    step: Step,
    text: str,
    context: Context,
    outcome: Outcome,
) -> None:
    do, kind, percent, place = step.do, step.kind, step.percent, step.place
    ready = [s for s in step.states if s.state not in ("unavailable", "unknown")]
    # A switch that never reports its state can still be used.
    ready += [s for s in step.states if s.state == "unknown" and do != "check"]
    if not step.states:
        outcome.said.append(f"{NONE_FOUND}{kind}{place}.")
        outcome.idle.append(outcome.said[-1])
        return
    if not ready:
        one = len(step.states) == 1
        names = step.states[0].name if one else f"The {kind}{place}"
        outcome.said.append(f"{names} {'is' if one else 'are'}n't responding.")
        home.failed |= {state.entity_id: state for state in step.states}
        return
    if do == "check":
        outcome.said.append(_answer(home, ready, kind, place, text))
        return

    calls: dict[tuple[str, str, tuple], list[State]] = defaultdict(list)
    for state in ready:
        if call := _call(do, percent, state):
            calls[(state.domain, call[0], tuple(call[1].items()))].append(state)
    if not calls:
        idle = f"No {kind} are on{place}."
        outcome.said.append(idle)
        outcome.idle.append(idle)
        return
    done: list[State] = []
    failed: list[State] = []
    for (domain, service, data), targets in calls.items():
        try:
            await hass.services.async_call(
                domain,
                service,
                {"entity_id": [state.entity_id for state in targets], **dict(data)},
                blocking=True,
                context=context,
            )
            done += targets
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("%s.%s failed: %s", domain, service, err)
            failed += targets
    if done:
        said = _report(step, done)
        outcome.said.append(said)
        if said.endswith(ALREADY):
            outcome.idle.append(said)
            home.unchanged |= {state.entity_id: state for state in done}
        else:
            outcome.changed = True
            on = do in ("on", "open")
            # "Lights on" isn't about the ones that were fully on.
            moves = percent is None and do in ("on", "open", "off", "close")
            still = [s for s in done if moves and _is_at(s, on)]
            still = [s for s in still if not on or _level(s) in (None, 100)]
            home.show([s for s in done if s not in still])
    if failed:
        names = (
            join([s.name for s in failed])
            if len(failed) < 4
            else f"{len(failed)} {kind}"
        )
        outcome.said.append(f"{names} didn't respond.")
        home.failed |= {state.entity_id: state for state in failed}


def _name_and_position(state: State) -> str:
    """Name a shade with how far it is open, when that is only part of the way."""
    level = _level(state) if state.domain == "cover" else None
    return f"{state.name} at {level}%" if level not in (None, 0, 100) else state.name


def _answer(home: Home, states: list[State], kind: str, place: str, text: str) -> str:
    """Answer a question about one kind of device."""
    on = [state for state in states if _is_on(state)]
    # A room's worth of devices is worth showing, even when nothing is on.
    home.show(on or (states if len(states) < 9 else []), among=states)
    word = "open" if states[0].domain == "cover" else "on"
    if len(states) == 1:
        state = states[0]
        off = "closed" if word == "open" else "off"
        part = _name_and_position(state) != state.name
        how = f"{_level(state)}% open" if on and part else word if on else off
        return f"{state.name} is {how}."
    if not on:
        return f"No {kind} are {word}{place}."
    how_many = re.search(r"\bhow many\b", text, re.IGNORECASE)
    if len(on) == 1:
        return f"{'One: ' if how_many else ''}{on[0].name} is {word}."
    said = f"{len(on)} {kind} are {word}{place}"
    which = re.search(r"\b(which|what)\b", text, re.IGNORECASE)
    if len(on) < 5 or ((place or which) and len(on) < 8 and not how_many):
        return f"{said}: {join([_name_and_position(state) for state in on])}."
    if place or how_many:
        return f"{said}."
    # Eighteen names are too many to listen to, so say where they are.
    areas = {device.entity_id: device.area for device in home.devices}
    counts = Counter(areas.get(state.entity_id) for state in on)
    elsewhere = counts.pop(None, 0)
    rooms = [f"{count} in {the([room])}" for room, count in counts.most_common(7)]
    if (
        elsewhere := elsewhere
        + sum(counts.values())
        - sum(count for _, count in counts.most_common(7))
    ):
        rooms.append(f"{elsewhere} elsewhere")
    return f"{said}: {join(rooms)}."


def _overview(
    home: Home, steps: list[Step], extras: list[tuple[str, list[State]]], text: str
) -> str:
    """Answer a question about several kinds of device at once."""
    said = set(words(text))
    shades = bool(said & {"open", "closed", "shut", "shade", "blind"})
    on = [
        (step.kind, [state for state in step.states if _is_on(state)])
        for step in steps
        if step.kind != "shades"
    ] + extras
    opened = [
        (step.kind, [state for state in step.states if _is_on(state)])
        for step in steps
        if step.kind == "shades" and shades
    ]
    if shades and "on" not in said:
        on = []

    def describe(groups: list[tuple[str, list[State]]], word: str) -> str | None:
        parts, one = [], False
        for kind, states in groups:
            home.show(states)
            # One TV is often listed more than once under the same name.
            names = list(dict.fromkeys(state.name for state in states))
            one = one or len(names) == 1
            parts += names if len(names) < 4 else [f"{len(names)} {kind}"]
        if not parts:
            return None
        return f"{join(parts)} {'is' if one and len(parts) == 1 else 'are'} {word}"

    parts = [part for part in (describe(on, "on"), describe(opened, "open")) if part]
    place = steps[0].place
    if not parts:
        return f"Nothing is {'on' if not shades or 'on' in said else 'open'}{place}."
    return f"{', and '.join(parts)}{place}."


def _report(step: Step, done: list[State]) -> str:
    """Say what changed, in the fewest words."""
    do, percent, cover = step.do, step.percent, done[0].domain == "cover"
    fan = done[0].domain == "fan"
    one = len({state.name for state in done}) == 1
    names = step.named and len(done) < 4 or len(done) == 1
    what = (
        join([state.name for state in done])
        if names
        else f"{'the' if step.place else 'all the'} {step.kind}{step.place}"
    )
    if do == "nudge":
        if all(_is_at(s, percent > 0) for s in done):
            verb = "is" if one else "are"
            word = "open" if percent > 0 else "closed"
            return f"{what[0].upper()}{what[1:]} {verb} {word}{ALREADY}"
        how = "a little" if abs(percent) <= 25 else f"by {abs(percent)}%"
        return f"{'Raised' if percent > 0 else 'Lowered'} {what} {how}."
    if percent is not None and do not in ("off", "close"):
        return f"Set {what} to {percent}%."
    if percent is not None and cover:
        return f"Set {what} to {100 - percent}% open."
    if do == "dim" and percent is None and all((_level(s) or 100) <= 1 for s in done):
        verb = "is" if one else "are"
        return f"{what[0].upper()}{what[1:]} {verb} as low as possible{ALREADY}"
    if (
        do == "brighten"
        and not cover
        and all(_is_on(s) and (_level(s) or 100) >= 100 for s in done)
    ):
        return f"{what[0].upper()}{what[1:]} {'is' if one else 'are'} at full brightness{ALREADY}"
    on = do in ("on", "open")
    if do in ("on", "open", "off", "close") and all(_is_at(s, on) for s in done):
        word = ("open" if on else "closed") if cover else ("on" if on else "off")
        verb = "is" if one else "are"
        return f"{what[0].upper()}{what[1:]} {verb} {word}{ALREADY}"
    verb = {
        "on": "Opened" if cover else "Turned on",
        "off": "Closed" if cover else "Turned off",
        "open": "Opened" if cover else "Turned on",
        "close": "Closed" if cover else "Turned off",
        "dim": "Lowered" if cover else "Turned down" if fan else "Dimmed",
        "brighten": "Raised" if cover else "Turned up" if fan else "Brightened",
    }[do]
    return f"{verb} {what}."
