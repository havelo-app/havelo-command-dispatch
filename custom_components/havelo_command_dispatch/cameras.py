"""The cameras of a home, and which sensors say what they see."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from hashlib import md5

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

PERSON, VEHICLE, ANIMAL = SEES = ("person", "vehicle", "animal")

# What each integration calls the sensor that is on while its camera sees one. People
# rename sensors, so their names say nothing.
REOLINK = {"person": PERSON, "vehicle": VEHICLE, "pet": ANIMAL, "animal": ANIMAL}
FRIGATE = {
    **{"person": PERSON, "dog": ANIMAL, "cat": ANIMAL},
    **dict.fromkeys(("car", "truck", "bus", "motorcycle"), VEHICLE),
}
ONVIF = {
    "/MyRuleDetector/PeopleDetect_": PERSON,
    "/MyRuleDetector/VehicleDetect_": VEHICLE,
    "/MyRuleDetector/DogCatDetect_": ANIMAL,
}
TAPO = {"IsPeople": PERSON, "IsVehicle": VEHICLE, "IsPet": ANIMAL}


@dataclass(frozen=True)
class Camera:
    """One camera, however many streams it has."""

    entity_id: str
    name: str
    aliases: tuple[str, ...]
    area: str | None
    # The sensors for each thing it sees, and what it sees that Assist can't use.
    reports: dict[str, tuple[str, ...]] = field(hash=False)
    withheld: frozenset[str] = frozenset()
    device_id: str | None = None


@dataclass(frozen=True)
class Look:
    """What someone wants to see."""

    cameras: tuple[Camera, ...]
    # One of SEES, or empty to only look.
    kind: str
    # How they called each camera: "front door".
    said: dict[Camera, str] = field(default_factory=dict, hash=False)
    # They named no place, so it's about every camera.
    everywhere: bool = False


def _sees(entry: er.RegistryEntry) -> str | None:
    """Return what this sensor is on for, if a camera sees it."""
    unique_id = str(entry.unique_id)
    match entry.platform:
        case "unifiprotect":
            found = unique_id.rpartition("_smart_obj_")[2]
            return found if found in SEES else None
        case "reolink":
            return REOLINK.get(entry.translation_key or "")
        case "frigate":
            if ":occupancy_sensor:" not in unique_id:
                return None
            return FRIGATE.get(unique_id.rpartition("_")[2])
        case "onvif":
            if found := TAPO.get(unique_id.rpartition("_")[2]):
                return found
            return next((ONVIF[topic] for topic in ONVIF if topic in unique_id), None)
    return None


def _protect_copy(entities: er.EntityRegistry, entry: er.RegistryEntry) -> str | None:
    """Return the UniFi Protect device that records a camera of Scrypted.

    Scrypted's ONVIF Rebroadcast plugin gives each camera an address of its own.
    """
    parts = str(entry.unique_id).removesuffix("_camera").rsplit("_", 1)
    if entry.platform != "scrypted" or len(parts) != 2:
        return None
    # Not for security: this is how the plugin makes the address.
    made = md5(f"onvif-mac-{parts[1]}".encode(), usedforsecurity=False).hexdigest()
    for channel in range(4):
        unique_id = f"02{made[:10]}".upper() + f"_{channel}"
        copy = entities.async_get_entity_id("camera", "unifiprotect", unique_id)
        if copy and (found := entities.async_get(copy)):
            return found.device_id
    return None


def _exposed(hass: HomeAssistant, states: list[State]) -> Iterator[State]:
    for state in sorted(states, key=lambda state: state.entity_id):
        if async_should_expose(hass, "conversation", state.entity_id):
            yield state


@callback
def async_read_cameras(hass: HomeAssistant) -> list[Camera]:
    """Find the cameras exposed to Assist, once each."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    areas = ar.async_get(hass)
    found: dict[str, Camera] = {}
    copies = set()
    for state in _exposed(hass, hass.states.async_all("camera")):
        entry = entities.async_get(state.entity_id)
        owner = devices.async_get(entry.device_id or "") if entry else None
        key = owner.id if owner else state.entity_id
        if key in found:
            continue
        thing = (owner.name_by_user or owner.name or "") if owner else ""
        # "Porch High resolution channel" is one of the streams of the "Porch".
        name = thing if thing and state.name.startswith(thing) else state.name
        area_id = (entry and entry.area_id) or (owner and owner.area_id)
        area = areas.async_get_area(area_id) if area_id else None
        aliases = [a for a in (entry.aliases if entry else ()) if isinstance(a, str)]
        copy = _protect_copy(entities, entry) if entry else None
        copies.add(copy)
        reports: dict[str, tuple[str, ...]] = {}
        withheld = set()
        for device_id in filter(None, (owner and owner.id, copy)):
            for sensor in er.async_entries_for_device(entities, device_id):
                if sensor.domain != "binary_sensor" or not (kind := _sees(sensor)):
                    continue
                if not hass.states.get(sensor.entity_id):
                    continue
                if async_should_expose(hass, "conversation", sensor.entity_id):
                    reports[kind] = (*reports.get(kind, ()), sensor.entity_id)
                else:
                    withheld.add(kind)
        found[key] = Camera(
            state.entity_id,
            name,
            tuple(aliases),
            area.name if area else None,
            reports,
            frozenset(withheld - set(reports)),
            owner.id if owner else None,
        )
    cameras = [camera for key, camera in found.items() if key not in copies]
    return sorted(cameras, key=lambda camera: (camera.name, camera.entity_id))
