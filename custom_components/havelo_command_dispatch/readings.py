"""Answers about any sensor that was exposed, when what it belongs to is named."""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass, async_rounded_state
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_translate_state
from homeassistant.util import dt as dt_util

from .calendars import say_moment
from .home import COMMON, DAYS, READINGS, Home, Reading, words

MOTION = ("motion", "occupancy", "presence")
# Words in any sentence that can still say which sensor of a device is meant.
PARTS = set(
    "temperature door window light plug power time air fan heat open warm hot cold".split()
)
# What the home's own questions are about. "The temperature" names no device.
MEASURED = {word for kind in READINGS for word in words(kind)} | set(
    "temp temps humid air quality co2 carbon degree warm cold sensor meter level".split()
)
# Every other kind of sensor Home Assistant has: battery, energy, pressure.
OTHER_KINDS = {
    word: str(kind)
    for kind in SensorDeviceClass
    if kind not in READINGS
    for word in words(str(kind).replace("_", " "))
    if word not in COMMON | MEASURED
}
# "Which batteries are low", but not "the battery of my bike".
ALL_OF_KIND = re.compile(r"\b(which|any|all|every|lowest|batteries)\b", re.IGNORECASE)
# How people ask for a sensor without using its name, its kind or its unit.
ALSO_CALLED = {
    "battery": "charge full percent percentage",
    "temperature": "cold warm hot",
    "range": "far",
    "odometer": "mileage driven done",
    "odo": "mileage driven done odometer",
    "pressure": "air flat",
    "mi": "mile",
    "km": "kilometer kilometre mile",
    "V": "volt",
    "W": "watt",
    "gal": "gallon",
    "L": "liter litre",
    "min": "minute",
    "h": "hour",
}
# Of those, the ones that people also say about anything else.
VAGUE = set("done driven air flat full percent minute hour cold warm hot".split())
# How something is set or should be, not how it is: a car has a charge and its limit.
SETTINGS = set("target limit goal minimum maximum recommended placard".split())
# Some integrations have the same sensor once for each of two units.
UNITS = set(
    "km mi mile kilometer psi kpa bar gal gallon liter litre fahrenheit".split()
)
AMERICAN = {"mi", "psi", "gal", "°F", "mph", "ft", "mi/kWh", "mpg"}
# To the AI a sprinkler and a leak sensor are both a sensor.
ANYTHING = set("sensor device detector appliance machine system unit".split())
VEHICLES = set("car vehicle automobile suv truck pickup van minivan jeep ev".split())
# "How much is left" and "right now" say nothing about a side.
SIDE = re.compile(r"\b(front|rear|back|driver|passenger)\b", re.IGNORECASE)
SIDES = {"left", "right", "front", "rear", "back", "driver", "passenger"}
# "Are there any leaks" and "is the smoke detector okay", and the sensor that knows.
ALARM = re.compile(
    r"\b(?:any|there|detect\w*)\b[^,.?]*?\b(?:gas|carbon monoxide|smoke|leak|leaks|leaking)\b"
    r"|\b(?:gas|carbon monoxide|co|smoke|fire|leak|water|flood) (?:detector|alarm|sensor)s?\b",
    re.IGNORECASE,
)
ALARM_KINDS = {
    "gas": "gas",
    "monoxide": "carbon_monoxide",
    "co": "carbon_monoxide",
    "smoke": "smoke",
    "fire": "smoke",
}
MOST_AT_ONCE = 4
# The same as in Havelo.
LOW_BATTERY = 20
LOW = re.compile(
    r"\b(low|empty|dead|dying|flat|charging|charge|replac\w+)\b", re.IGNORECASE
)
FULL = re.compile(
    r"\bhow (full|empty)\b|\b(is|are)\b.*\b(full|empty)\b"
    r"|\bneeds? (emptying|refilling|a refill|to be (emptied|refilled))\b",
    re.IGNORECASE,
)
# More than any car has, and still quick to read for the AI.
MOST_TO_PICK_FROM = 40


@dataclass(frozen=True)
class Asked:
    """The sensors of what they named."""

    # Empty if that is several things.
    thing: str
    # The ones that the words lead to, or else all it has.
    readings: tuple[Reading, ...]
    exact: bool
    # More than one word of its name was said.
    sure: bool

    @property
    def missing(self) -> str:
        """Say that it has no such sensor."""
        return f"I can't find that{f' for {self.thing}' if self.thing else ''}."


def _alike(word: str, other: str) -> bool:
    """Whether two words are the same but for their ending: "plugged" and "plug"."""
    if min(len(word), len(other)) < 4:
        return word == other
    return word.startswith(other) or other.startswith(word)


def _is_named(reading: Reading, said: set[str]) -> bool:
    """Whether they said all of a sensor's own name, and that's more than one word."""
    name = set(words(reading.name))
    own = name - set(words(reading.thing)) or name
    # A phone's "Battery level" is not what "the battery level of my car" is about.
    kinds = MEASURED | set(OTHER_KINDS)
    if own <= kinds and said - COMMON - kinds:
        return False
    return reading.kind not in READINGS and len(own - COMMON) > 1 and own <= said


def _own_words(reading: Reading, shared: set[str]) -> set[str]:
    """Return the words that lead to a sensor, without those of what it belongs to."""
    known_by = {reading.kind, reading.unit, *words(reading.name)}
    also = (ALSO_CALLED.get(of or "", "") for of in known_by)
    name = " ".join((reading.name, *reading.aliases, reading.kind or "", *also))
    return set(words(name.replace("_", " "))) - shared


def owners(home: Home, text: str, every: bool = False) -> list[str]:
    """Return everything with a sensor of the kind they ask about.

    "The charge of my car" doesn't say its name, but few things have a charge. With
    every, all of them, for a question that no sensor's words lead to.
    """
    said = set(words(text)) - (COMMON - PARTS) - VAGUE - MEASURED
    found = {
        reading.thing
        for reading in home.readings
        if every
        or reading.kind not in READINGS
        and any(
            _alike(a, b)
            for b in _own_words(reading, set(words(reading.thing)))
            for a in said
        )
    }
    # Whatever has the most to tell is asked about the most.
    size = Counter(reading.thing for reading in home.readings)
    return sorted(found, key=lambda thing: (-size[thing], thing))[:MOST_TO_PICK_FROM]


def is_same_kind(answer: dict[str, str]) -> bool:
    """Whether the AI found what they mean, going by the two kinds that it named."""
    meant, found = (set(words(answer[box])[-1:]) for box in ("means a", "which is a"))
    if found & VEHICLES:
        # To the AI a pickup truck isn't a car. To its owner it often is.
        found = set(VEHICLES)
    found -= ANYTHING
    said = set(words(answer["said"])) - COMMON
    # "My car battery" is a battery to the AI, and it is the car's.
    of_it = said & found and said - found <= MEASURED | set(OTHER_KINDS)
    return answer["same kind"] == "yes" or bool(meant & found or of_it)


def is_part(home: Home, thing: str, said: str) -> bool:
    """Whether they named what a sensor of this thing is about, like its tires."""
    own = {
        word
        for reading in home.readings
        if reading.thing == thing
        for word in _own_words(reading, set(words(thing)))
    }
    meant = set(words(said)) - COMMON
    return bool(meant) and all(any(_alike(a, b) for b in own) for a in meant)


def find(home: Home, text: str, thing: str = "") -> Asked | None:
    """Find what they named, and which of its sensors their words lead to.

    The thing is known when they called it something else, like "my car".
    """
    said = set(words(text))
    room_words = {word for room in home.rooms for word in words(room)}
    telling = said - COMMON - DAYS - MEASURED - set(OTHER_KINDS) - room_words
    things: dict[str, set[str]] = {}
    for reading in home.readings:
        names = " ".join((reading.thing, *reading.aliases))
        if shared := telling & set(words(names)):
            things[reading.thing] = things.get(reading.thing, set()) | shared
    if thing:
        things = {thing: set(words(thing))}
    most = max(map(len, things.values()), default=0)
    best = [thing for thing, shared in things.items() if len(shared) == most]
    if not best:
        # "The download speed" names a sensor, whatever device it's on.
        named = tuple(r for r in home.readings if _is_named(r, said))
        return Asked("", named[:MOST_TO_PICK_FROM], True, True) if named else None
    left = said - set().union(*(things[thing] for thing in best)) - (COMMON - PARTS)
    if not SIDE.search(text):
        left -= {"left", "right"}
    if left - room_words == {"last"}:
        # "When did it last go off" isn't about its last self-test.
        left -= {"last"}
    own = {
        # The room in "Kitchen Smoke Detector" says nothing about which sensor.
        reading: _own_words(
            reading,
            things[reading.thing] | (room_words & set(words(reading.thing))),
        )
        for reading in home.readings
        if reading.thing in best
    }
    # The "charge level" is not the "Target Charge Level" because of the last word.
    for asked in (left - {"level"}, left):
        scores = {
            reading: sum(any(_alike(a, b) for b in known) for a in asked)
            for reading, known in own.items()
        }
        if top := max(scores.values()):
            break
    found = tuple(reading for reading in scores if scores[reading] == top)
    # Sensors without a device are each a thing of their own. "The car" can be many.
    if len(best) > MOST_AT_ONCE and not top:
        return None
    owner = best[0] if len(best) == 1 else ""
    # "The range of the car" may be the whole name of a sensor without a device.
    whole = len(found) == 1 and found[0].thing == found[0].name and most > 1
    sure = most > 1 or bool(thing)
    return Asked(owner, found[:MOST_TO_PICK_FROM], top > 0 or whole, sure)


def levels_of(hass: HomeAssistant, home: Home, owners: Iterable[str]) -> list[State]:
    """Return how full something is: a litter box has its litter and its waste."""
    entities = er.async_get(hass)

    def device_of(entity_id: str) -> str | None:
        entry = entities.async_get(entity_id)
        return entry.device_id if entry else None

    things = {device_of(entity_id) for entity_id in owners} - {None}
    found = [
        state
        for reading in home.readings
        # A battery says how charged it is, and has its own kind.
        if reading.unit == "%" and not reading.kind
        if not SETTINGS & set(words(reading.name))
        if device_of(reading.entity_id) in things
        if (state := hass.states.get(reading.entity_id))
    ]
    return found if len(found) <= MOST_AT_ONCE else []


def as_it_is(
    home: Home, readings: tuple[Reading, ...], text: str
) -> tuple[Reading, ...]:
    """Leave out settings, and all but one of the same sensor in several units."""
    # "The charge limit" may be called "Target Charge Level", so any such word will do.
    wants = bool(SETTINGS & set(words(text)))
    fit = tuple(r for r in readings if bool(SETTINGS & set(words(r.name))) == wants)
    readings = fit or readings

    def fits(reading: Reading) -> bool:
        return (reading.unit in AMERICAN) != home.celsius

    same: dict[object, Reading] = {}
    for reading in sorted(readings, key=lambda r: len(r.name)):
        name = frozenset(set(words(reading.name)) - UNITS)
        first = same.setdefault((reading.thing, reading.kind, name), reading)
        if fits(reading) and not fits(first):
            same[reading.thing, reading.kind, name] = reading
    return tuple(r for r in readings if r in same.values())


def are_sides(readings: tuple[Reading, ...]) -> bool:
    """Whether they differ only in their place, like the pressure of four tires."""
    return len({frozenset(set(words(r.name)) - SIDES) for r in readings}) == 1


def other_kind(text: str) -> str:
    """Return a kind of sensor they named that isn't about a room, like "battery"."""
    said = ["battery" if word == "batterie" else word for word in words(text)]
    return next((word for word in said if word in OTHER_KINDS), "")


def only_of_kind(readings: tuple[Reading, ...], text: str) -> tuple[Reading, ...]:
    """Keep the only one of the kind they named, or else keep them all.

    A car's battery or charge is how full it is, not the voltage of its other battery.
    """
    said = words(text)
    if word := other_kind(text):
        kinds = {OTHER_KINDS[word]}
    else:
        kinds = {
            kind
            for kind, others in ALSO_CALLED.items()
            if any(_alike(a, b) for a in said for b in others.split())
        }
    own = tuple(reading for reading in readings if reading.kind in kinds)
    return own if len(own) == 1 else readings


def _left(state: State) -> float:
    try:
        return float(state.state)
    except ValueError:
        return 101


def alarms(hass: HomeAssistant, home: Home, text: str) -> tuple[str, list[State]]:
    """Say whether anything leaks or smokes, from every sensor for that."""
    if not (said := ALARM.search(text)):
        return "", []
    kinds = (ALARM_KINDS[word] for word in words(said[0]) if word in ALARM_KINDS)
    kind = next(kinds, "moisture")
    readings = [
        reading
        for reading in home.readings
        if reading.kind == kind and reading.entity_id.startswith("binary_sensor.")
    ]
    rooms = home.rooms_in(text)
    near = [r for r in readings if r.area in rooms or home.rooms_in(r.name) == rooms]
    states = [
        state
        for reading in (rooms and near) or readings
        if (state := hass.states.get(reading.entity_id))
    ]
    # One that doesn't respond is no proof that all is well.
    if news := [state for state in states if state.state != "off"]:
        return " ".join(say(hass, state) for state in news), news
    if len(states) == 1:
        return say(hass, states[0]), states
    all_of_them = "both" if len(states) == 2 else f"all {len(states)}"
    return f"No, {all_of_them} sensors are clear." if states else "", states


def low_batteries(hass: HomeAssistant, home: Home) -> list[State]:
    """Return the batteries to charge or replace soon, the emptiest first."""
    return [s for s in _of_kind(hass, home, "battery") if _left(s) <= LOW_BATTERY]


def of_kind(hass: HomeAssistant, home: Home, text: str) -> list[State]:
    """Find every sensor of a kind they named, the emptiest battery first."""
    word = other_kind(text) if ALL_OF_KIND.search(text) else ""
    return _of_kind(hass, home, word)[:MOST_AT_ONCE]


def _of_kind(hass: HomeAssistant, home: Home, word: str) -> list[State]:
    found = [
        state
        for reading in home.readings
        if word and reading.kind == OTHER_KINDS[word]
        if (state := hass.states.get(reading.entity_id))
        and state.state not in ("unavailable", "unknown")
    ]
    return sorted(found, key=_left) if word == "battery" else found


def _name(state: State, known: str) -> str:
    """Return a sensor's name without the unit, or what it belongs to if that's known."""
    name = state.name
    unit = str(state.attributes.get("unit_of_measurement") or "").lstrip("°")
    if unit and name.lower().endswith(f" {unit.lower()}"):
        name = name[: -len(unit) - 1]
    rest = name.removeprefix(f"{known} ")
    # An iPhone keeps its small letter.
    return name if rest == name else rest[:1].upper() + rest[1:]


def say_each(hass: HomeAssistant, states: list[State], thing: str) -> str:
    """Say the sensors of one thing, with its name only once."""
    said = (say(hass, s, thing if number else "") for number, s in enumerate(states))
    return " ".join(said)


def say(hass: HomeAssistant, state: State, known: str = "") -> str:
    """Say what one sensor reports, the way Home Assistant shows it."""
    kind, name = state.attributes.get("device_class"), _name(state, known)
    if state.state in ("unavailable", "unknown"):
        return f"{name} isn't responding."
    if state.domain != "sensor":
        on = state.state in ("on", "open", "opening")
        if kind in MOTION:
            return f"{name} is {'' if on else 'not '}seeing motion."
        if state.domain == "cover" or kind in READINGS:
            return f"{name} is {'open' if on else 'closed'}."
    if kind == SensorDeviceClass.TIMESTAMP and (
        moment := dt_util.parse_datetime(state.state)
    ):
        return f"{name} is {say_moment(dt_util.as_local(moment), dt_util.now())}."
    if unit := state.attributes.get("unit_of_measurement"):
        value = async_rounded_state(hass, state.entity_id, state)
        space = "" if re.match(r"[%°]", unit) else " "
        return f"{name} is {value}{space}{unit}."
    entry = er.async_get(hass).async_get(state.entity_id)
    value = async_translate_state(
        hass,
        state.state,
        state.domain,
        entry.platform if entry else None,
        entry.translation_key if entry else None,
        kind,
    )
    # "Plugged in" is the start of a line there, not of a sentence.
    lower = value[1:] == value[1:].lower()
    return f"{name} is {value[:1].lower() + value[1:] if lower else value}."
