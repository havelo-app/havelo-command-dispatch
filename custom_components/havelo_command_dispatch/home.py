"""What is in the home right now. Nothing here is saved or written by hand."""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.const import ATTR_ENTITY_ID, UnitOfTemperature
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.group import get_group_entities

from .cameras import Camera, Look, async_read_cameras

if TYPE_CHECKING:
    from .happened import Missed
    from .play import Wish

KINDS = {"light": "lights", "cover": "shades", "fan": "fans", "switch": "switches"}
# Doors that let someone in are never moved by a guess.
DOORS = {"door", "garage", "gate"}
# Binary sensors of anything that opens, and of what should wake everyone up.
OPENINGS = {"door", "garage_door", "window", "opening"}
ALARMS = {"smoke", "gas", "carbon_monoxide", "moisture"}
OTHER_KINDS = (
    *("climate", "humidifier", "media_player", "vacuum", "scene", "todo"),
    "weather",
)
READINGS = {
    *("temperature", "humidity", "carbon_dioxide", "pm25", "pm10", "aqi"),
    *("motion", "occupancy", "presence", "door", "window", "opening", "garage_door"),
}
# Words that say what a device is, not which one it is.
GENERIC = {"light", "shade", "blind", "fan", "switch", "lamp", "the", "main"}
# Words in any sentence, or in the name of any product.
COMMON = set(
    "a an and are as at be but by can could did do does for from get go going had has have he"
    " her him his how i if im in into is it just let like make me my no not now of off on one"
    " open or our out over please put room she so some start stop that their them then there"
    " the these they this those to too turn under up us very want was we were what when where which"
    " who will with would you your down close shut set all any every home house time day night"
    " smart power toggle media player mini max pro plus light shade blind curtain fan switch"
    " plug outlet tv television speaker sensor temperature thermostat vacuum scene list main"
    " music air warm hot cold back whole door window".split()
)
# These end the names of rooms that have nothing in common.
PLAIN_ENDS = COMMON | {"area", "floor", "side"}
# These places are "on the patio", and not "in" it.
ON_IT = set("patio deck balcony terrace roof street stairs step".split())
# "Rain Gauge Today" isn't what someone means by "today".
DAYS = {"today", "tomorrow", "yesterday"}
# A word in more names than this doesn't point to one of them.
TOO_COMMON = 8
# About half of what the AI can read at once, in characters. The tasks need the rest.
ROOM_TO_READ = 15000


@dataclass(frozen=True)
class Device:
    """One light, shade, fan or switch."""

    entity_id: str
    domain: str
    name: str
    aliases: tuple[str, ...]
    area: str | None


@dataclass(frozen=True)
class Reading:
    """A sensor of any kind, and what it belongs to."""

    entity_id: str
    name: str
    aliases: tuple[str, ...]
    # The device's name: "Bolt" for "Bolt Battery level".
    thing: str
    kind: str | None
    unit: str | None
    area: str | None = None


def words(text: str) -> list[str]:
    """Split into lowercase words without plural endings."""
    return [
        word[:-1]
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss")
        else word
        for word in re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))
    ]


def join(names: list[str], word: str = "and") -> str:
    """Join names for speech."""
    # One TV is often listed more than once under the same name.
    names = list(dict.fromkeys(names))
    return (
        names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"
    )


def _inside(part: list[str], whole: list[str]) -> bool:
    return bool(part) and any(
        whole[at : at + len(part)] == part for at in range(len(whole) - len(part) + 1)
    )


def _is_segment(entry: er.RegistryEntry, registry: er.EntityRegistry) -> bool:
    """Whether this is one strip section of a light that is also listed whole."""
    if entry.platform == "wled":
        return entry.translation_key == "segment" and any(
            other.platform == "wled" and other.translation_key == "main"
            for other in er.async_entries_for_device(registry, entry.device_id or "")
        )
    # Govee2MQTT names a section with its light's unique ID and a number.
    match = re.fullmatch(r"(gv2mqtt-.+)-\d+", str(entry.unique_id))
    return bool(
        match
        and entry.platform == "mqtt"
        and registry.async_get_entity_id(entry.domain, "mqtt", match[1])
    )


class Home:
    """A snapshot of the rooms and the devices exposed to Assist."""

    def __init__(
        self,
        devices: list[Device],
        others: list[Device],
        aliases: dict[str, list[str]],
        doors: list[Device],
        readings: list[Reading],
        calendars: list[Device],
        celsius: bool = False,
        cameras: list[Camera] | None = None,
    ) -> None:
        """Keep the devices and the rooms they are in."""
        self.celsius = celsius
        self.cameras = cameras or []
        self._doors = doors
        self.readings = readings
        self.calendars = calendars
        self.devices = devices
        self.others = others
        self.rooms = sorted({d.area for d in (*devices, *others) if d.area})
        self._aliases = {room: aliases.get(room, []) for room in self.rooms}
        # What the answer is about, for apps that show devices next to the words.
        self.shown: dict[str, State] = {}
        # What the answer leaves out too, like the closed doors.
        self.among: dict[str, State] = {}
        self.failed: dict[str, State] = {}
        self.unchanged: dict[str, State] = {}
        # Whether anything was done, and not only looked at.
        self.changed = False
        self.choices: list[str] = []
        self.events: list[dict[str, Any]] = []
        self.todo: dict[str, Any] | None = None
        # What the AI made of a question about cameras.
        self.look: Look | None = None
        # And of one about all that happened.
        self.missed: Missed | None = None
        # The user who asks, if Home Assistant knows.
        self.asker: str | None = None
        # What they want in plain words, for when the answer to a question comes.
        self.restated = ""
        # What to do when that answer is yes.
        self.offer = ""
        # They told about something that is for no list.
        self.only_told = False
        # The only devices to change, when those were just asked about.
        self.only: set[str] | None = None
        # What an app needs to draw what the answer says about the past.
        self.history: list[dict[str, Any]] = []
        # The same for what happened in the whole home.
        self.activity: dict[str, Any] = {}
        # And for why something changed.
        self.cause: dict[str, Any] = {}
        # And for what plays, or played.
        self.music: dict[str, Any] = {}
        # What to play, for when they answer where or which one.
        self.wish: Wish | None = None
        # Each average or reading of the past that is said, to compare them.
        self.numbers: list[float] = []
        # What last happened, which way it went and when.
        self.happened: tuple[State, bool, datetime | None] | None = None

    @classmethod
    @callback
    def async_read(cls, hass: HomeAssistant) -> Home:
        """Read the registries."""
        entities, areas = er.async_get(hass), ar.async_get(hass)
        device_registry = dr.async_get(hass)
        groups = get_group_entities(hass)
        devices, others, doors, readings, calendars = [], [], [], [], []
        sensors = ("sensor", "binary_sensor")
        domains = (*KINDS, *OTHER_KINDS, *sensors, "lock", "calendar")
        for state in hass.states.async_all(domains):
            kind = state.attributes.get("device_class")
            if not async_should_expose(hass, "conversation", state.entity_id):
                continue
            if state.entity_id in groups or ATTR_ENTITY_ID in state.attributes:
                continue
            entry = entities.async_get(state.entity_id)
            owner = device_registry.async_get(entry.device_id or "") if entry else None
            aliases = entry.aliases if entry else ()
            aliases = tuple(a for a in aliases if isinstance(a, str))
            area_id = (entry and entry.area_id) or (owner and owner.area_id)
            area = areas.async_get_area(area_id) if area_id else None
            if state.domain in sensors:
                thing = (owner.name_by_user or owner.name) if owner else None
                readings.append(
                    Reading(
                        state.entity_id,
                        state.name,
                        aliases,
                        thing or state.name,
                        kind,
                        state.attributes.get("unit_of_measurement"),
                        area.name if area else None,
                    )
                )
                if kind not in READINGS:
                    continue
            # A door can be asked about, but not moved.
            simple = state.domain in KINDS and not (
                state.domain == "cover" and kind in DOORS
            )
            if entry and (entry.entity_category or _is_segment(entry, entities)):
                continue
            device = Device(
                state.entity_id,
                state.domain,
                state.name,
                aliases,
                area.name if area else None,
            )
            if state.domain == "calendar":
                calendars.append(device)
                continue
            if state.domain == "lock" or (state.domain == "cover" and not simple):
                doors.append(device)
            if state.domain != "lock":
                (devices if simple else others).append(device)
        # A steady order lets the AI server reuse what it already read.
        for found in (devices, others, readings, calendars):
            found.sort(key=lambda device: (device.name, device.entity_id))
        return cls(
            devices,
            others,
            {area.name: sorted(area.aliases) for area in areas.async_list_areas()},
            doors,
            readings,
            calendars,
            hass.config.units.temperature_unit == UnitOfTemperature.CELSIUS,
            async_read_cameras(hass),
        )

    def show(self, states: Iterable[State], among: Iterable[State] = ()) -> None:
        """Keep the devices that the answer is about, and those it was chosen from."""
        self.shown |= {state.entity_id: state for state in states}
        self.among |= {state.entity_id: state for state in among}

    def has(self, domain: str) -> bool:
        """Whether this kind of device is in the home."""
        return any(d.domain == domain for d in (*self.devices, *self.others))

    def describe(self) -> str:
        """List each room and what is in it, for the AI."""
        listed = self._describe(names=True)
        # Names only help it find the room. The code looks them up itself.
        return listed if len(listed) < ROOM_TO_READ else self._describe(names=False)

    def _describe(self, names: bool) -> str:
        lines = []
        for room in (*self.rooms, None):
            by_kind: dict[str, list[str]] = {}
            for device in self.devices:
                if device.area == room:
                    by_kind.setdefault(KINDS[device.domain], []).append(device.name)
            more = {device.domain for device in self.others if device.area == room}
            also = [
                name
                for domain, name in (
                    ("climate", "thermostat"),
                    ("humidifier", "humidifier"),
                    ("media_player", "TV or speaker"),
                )
                if domain in more
            ]
            if not by_kind and not also:
                continue
            title = room or "No room"
            if room and self._aliases[room]:
                title += f" (also called {', '.join(self._aliases[room])})"
            listed = "; ".join(
                f"{KINDS[domain]} ({', '.join(by_kind[KINDS[domain]])})"
                if names
                else KINDS[domain]
                for domain in KINDS
                if KINDS[domain] in by_kind
            )
            lines.append(f"{title}: {'; '.join(filter(None, (listed, *also)))}")
        # These belong to the home more than to a room.
        shared = [
            f"{title} ({', '.join(found)})"
            for domain, title in (
                ("vacuum", "vacuum"),
                ("todo", "list"),
                ("scene", "scene"),
            )
            if (found := [d.name for d in self.others if d.domain == domain])
        ]
        if shared:
            lines.append(f"Whole home: {'; '.join(shared)}")
        return "\n".join(lines)

    @property
    def locks(self) -> list[Device]:
        """Every lock. They can be asked about, but not moved."""
        return [door for door in self._doors if door.domain == "lock"]

    @property
    def keeps_watch(self) -> bool:
        """Whether anything here can tell what happened: a door, an alarm, a camera."""
        kinds = {reading.kind for reading in self.readings}
        return bool(self._doors or self.cameras or kinds & (OPENINGS | ALARMS))

    def names_door(self, text: str) -> bool:
        """Whether the person named a door, gate or lock."""
        return bool(self.named(text, among=self._doors))

    def is_telling(self, device: Device) -> bool:
        """Whether a name has a word that isn't in any sentence or any room."""
        room_words = {word for room in self.rooms for word in words(room)}
        return bool(set(words(device.name)) - room_words - COMMON)

    def exhaust_fan(self, text: str) -> Device | None:
        """Find a fan on a switch by its room, when only its name has the room."""
        if self.rooms_in(text):
            return None
        said = set(words(text)) - {"the", "fan"}
        shared = {
            device: len(said & set(words(device.name)))
            for device in self.devices
            if device.domain == "switch" and "fan" in words(device.name)
        }
        best = [d for d in shared if shared[d] == max(shared.values()) >= 2]
        return best[0] if len(best) == 1 else None

    def without_room(self, device: Device) -> list[str]:
        """Return a name without its room: "Den Fern Lamp" is another "Fern Lamp"."""
        room_words = {word for room in self.rooms for word in words(room)}
        return [word for word in words(device.name) if word not in room_words]

    def hints_at(self, text: str, name: str) -> bool:
        """Whether a request shares a word with a name, as "bed" and "Bedtime" do."""
        said, own = (
            [w for w in words(part) if len(w) > 2 and w not in COMMON]
            for part in (text, name)
        )
        return any(a.startswith(b) or b.startswith(a) for a in said for b in own)

    def close_to(self, text: str, among: list[Device]) -> list[Device]:
        """Find devices whose names share a telling word with what was said.

        "The ice maker" is enough for "Smart Ice Maker Power Switch". The best
        matches come first, and too many matches are none.
        """
        said, rooms = set(words(text)), self.rooms_in(text)
        room_words = {word for room in self.rooms for word in words(room)}
        # "The half bath" is a bathroom, not the "Bath Speaker".
        telling = {
            word
            for word in said - COMMON - DAYS
            if not word.isdigit()
            and not any(room.startswith(word) for room in room_words)
        }
        hinted = {word for word in said & room_words - COMMON if len(word) > 3}
        hinted = set() if rooms else hinted
        own = {
            device: set(words(" ".join((device.name, *device.aliases))))
            for device in among
        }
        uses = Counter(
            word
            for name in {device.name: own[device] for device in among}.values()
            for word in name & telling
        )
        found: dict[Device, int] = {}
        for device, name in own.items():
            if rooms and device.area and device.area not in rooms:
                spoken = words(device.name)
                if not any(_inside(words(room), spoken) for room in rooms):
                    continue
            # "The dining table" is not a "Table Lamp" in the living room.
            if device.area and hinted - set(words(device.area)) - name:
                continue
            if shared := {word for word in name & telling if uses[word] <= TOO_COMMON}:
                found[device] = len(shared)
        best = [device for device in found if found[device] == max(found.values())]
        if len({device.name for device in best}) > TOO_COMMON:
            return []
        return sorted(best, key=lambda d: (len(own[d]), d.name, d.entity_id))

    def points_to(self, text: str, room: str) -> bool:
        """Whether the words themselves lead to this room, however loosely."""
        said = words(text)
        for name in (room, *self._aliases.get(room, [])):
            spoken = words(name)
            if "".join(spoken) in "".join(said):
                return True
            for word in set(spoken) - {"room", "the"}:
                if any(
                    word == other
                    or (
                        min(len(word), len(other)) >= 4
                        and (word.startswith(other) or other.startswith(word))
                    )
                    for other in said
                ):
                    return True
        inside = [d for d in (*self.devices, *self.others) if d.area == room]
        return bool(self.close_to(text, inside))

    def names_of(self, room: str) -> tuple[str, ...]:
        return (room, *self._aliases[room])

    def room_words(self, room: str) -> set[str]:
        """Return the words of a room's name and its other names."""
        return {w for name in (room, *self._aliases[room]) for w in words(name)}

    def rooms_like(self, said: set[str]) -> list[str]:
        """Find the room with exactly this name, or every room it could be."""
        names = [
            (room, set(words(name)))
            for room in self.rooms
            for name in (room, *self._aliases[room])
        ]
        found = [room for room, name in names if name == said] or [
            room for room, name in names if said <= name
        ]
        return list(dict.fromkeys(found))

    def rooms_called(self, text: str) -> dict[str, list[str]]:
        """Find what they call rooms by the end of their names, like "the bedroom".

        Each can be the only bedroom, or one of several.
        """
        found, exact = {}, self.rooms_in(text)
        # In "the main bedroom and the bedroom", only the second is unclear.
        left = f" {' '.join(words(text))} "
        for room in exact:
            for name in (room, *self._aliases[room]):
                left = left.replace(f" {' '.join(words(name))} ", " , ")
        for room in self.rooms:
            if room in exact:
                continue
            for name in map(words, (room, *self._aliases[room])):
                for at in range(1, len(name)):
                    end = " ".join(name[at:])
                    if not PLAIN_ENDS >= set(name[at:]) and f" {end} " in left:
                        found.setdefault(end, []).append(room)
                        break
        return {end: list(dict.fromkeys(rooms)) for end, rooms in found.items()}

    def rooms_ending(self, room: str) -> list[str]:
        """Find the "Main Bedroom" for a "Bedroom" without what they ask about."""
        end = words(room)
        return [
            other
            for other in self.rooms
            if other != room
            and any(
                len(name) > len(end) and name[-len(end) :] == end
                for name in map(words, (other, *self._aliases[other]))
            )
        ]

    def said_at(self, text: str, room: str) -> int:
        """Return where in a sentence a room is named, also by the end of its name."""
        said = words(text)
        for name in map(words, (room, *self._aliases.get(room, []))):
            for at in range(len(name)):
                part = name[at:]
                for start in range(len(said)):
                    if said[start : start + len(part)] == part:
                        return start
        return len(said)

    def rooms_in(self, text: str) -> list[str]:
        """Find rooms the person named."""
        said = words(text)
        found = [
            (room, name)
            for room in self.rooms
            for name in map(words, (room, *self._aliases[room]))
            if _inside(name, said)
        ]
        # "Spare Bedroom" also contains "Bedroom".
        return [
            room
            for room, name in found
            if not any(len(n) > len(name) and _inside(name, n) for _, n in found)
        ]

    def named(
        self,
        text: str,
        rooms: list[str] | None = None,
        among: list[Device] | None = None,
    ) -> list[Device]:
        """Find devices the person named in their own words."""
        said = words(text)
        room_words = {word for room in self.rooms for word in words(room)}
        found: dict[str, tuple[Device, list[str]]] = {}
        for device in self.devices if among is None else among:
            area = words(device.area or "")
            for name in (device.name, *device.aliases):
                full = short = words(name)
                while area and short[: len(area)] == area:
                    short = short[len(area) :]
                own = set(short) - GENERIC
                in_room = device.area in (rooms or []) or _inside(area, said)
                if (
                    (len(full) > 1 and _inside(full, said))
                    or (
                        short
                        and area
                        and (own or len(short) > 1)
                        and in_room
                        and _inside(short, said)
                    )
                    or (set(full) <= set(said) and set(full) - room_words - GENERIC)
                ):
                    found[device.entity_id] = (device, full)
                    break
        return [
            device
            for device, name in found.values()
            if not any(
                other is not device
                and other.area == device.area
                and len(longer) > len(name)
                and _inside(name, longer)
                for other, longer in found.values()
            )
        ]
