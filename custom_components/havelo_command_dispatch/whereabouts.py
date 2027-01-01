"""Where a car is, from its tracker, or else from what can see that one is there."""

import re

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .cameras import VEHICLE
from .home import COMMON, Device, Home, words
from .others import join
from .past import LOCK, is_on
from .readings import VEHICLES, say

# With a car's name, these are all the words that such a question has. Anything else
# makes it about something else, like its battery.
ASKED = set(
    "a an the my our your is are at in on of it its s where there if whether tell me us"
    " check see can could you do we know please still right now currently yet already"
    " moment home here back house parked away gone out garage driveway drive carport"
    " outside".split()
)
AT_HOME = re.compile(
    r"\b(home|here|back|parked|house|garage|driveway|drive|carport|outside)\b", re.I
)
ELSEWHERE = re.compile(r"\b(away|gone|out)\b", re.IGNORECASE)
WHERE = re.compile(r"\bwhere\b", re.IGNORECASE)
# A tracker can tell that it is home, but not where.
EXACTLY = re.compile(r"\b(garage|driveway|drive|carport|outside)\b", re.IGNORECASE)
CAMERA = re.compile(r"\b(camera|cam|doorbell)\b", re.IGNORECASE)
PARKED = re.compile(r"\bwhere did (i|we) (park|leave|put)\b", re.IGNORECASE)
OWNED = re.compile(r"\b\w+['’]s\b", re.IGNORECASE)
# What only a vehicle reports, and what a tracker's name has next to the vehicle's.
OF_VEHICLE = {"odometer", "tire", "tyre", "mileage", "fuel", "ignition"}
OF_TRACKER = {"location", "tracker", "position", "gps"}
OF_PLACE = {"location", "parked", "position"}
# Where a camera that sees a vehicle most likely sees one of theirs.
PARKING = {"garage", "driveway", "drive", "carport", "parking"}
UNKNOWN = (
    "I can't tell. Nothing that is exposed to Assist in Home Assistant says where the"
    " car is."
)


def say_where(hass: HomeAssistant, home: Home, text: str) -> str:
    """Answer "is the car home", or return nothing if it isn't about that."""
    text = PARKED.sub("where is", text)
    if not any(form.search(text) for form in (AT_HOME, ELSEWHERE, WHERE)):
        return ""
    trackers = _trackers(hass)
    named = set(words(text)) - ASKED
    exposed = [
        (name, state)
        for name, state in trackers
        if async_should_expose(hass, "conversation", state.entity_id)
    ]
    if found := [one for one in exposed if named and named <= set(words(one[0]))]:
        return _say(home, found, text)
    # "Alex's car" may have another name in Home Assistant, which the answer says.
    about = set(words(OWNED.sub(" ", text))) - ASKED
    any_car = about <= VEHICLES
    if not about or not (any_car or _has_parts(home, about)):
        return ""
    ours = [
        (name, state)
        for name, state in trackers
        if _is_vehicle(home, name) and (any_car or about <= set(words(name)))
    ]
    if found := [one for one in ours if one in exposed]:
        return _say(home, found, text)
    # Only a tracker can tell whose car it is, so these don't say yes.
    if any_car and (said := _say_seen(hass, home)):
        return said
    if ours:
        name = ours[0][0]
        return f"{name}'s location isn't exposed to Assist in Home Assistant."
    if said := _say_hint(hass, home, set() if any_car else about):
        return f"I can't tell for sure, but {said}"
    return UNKNOWN


def find_car_locks(hass: HomeAssistant, home: Home, text: str) -> list[Device] | None:
    """Find the locks of the car that a question is about, if it is about one."""
    said = set(words(text))
    if not LOCK.search(text):
        return None
    cars = [name for name, _ in _trackers(hass) if _is_vehicle(home, name)]
    named = [name for name in cars if set(words(name)) - COMMON <= said]
    if not (said & VEHICLES or named):
        return None
    entities, devices = er.async_get(hass), dr.async_get(hass)
    found = []
    for lock in home.locks:
        entry = entities.async_get(lock.entity_id)
        owner = devices.async_get(entry.device_id or "") if entry else None
        name = (owner and (owner.name_by_user or owner.name)) or lock.name
        if _is_vehicle(home, name) and (not named or name in named):
            found.append(lock)
    return found


def _trackers(hass: HomeAssistant) -> list[tuple[str, State]]:
    """Return each tracker, by the name of what it is on."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    found = []
    for state in hass.states.async_all("device_tracker"):
        entry = entities.async_get(state.entity_id)
        owner = devices.async_get(entry.device_id or "") if entry else None
        name = owner and (owner.name_by_user or owner.name)
        if not name:
            bare = [w for w in state.name.split() if w.lower() not in OF_TRACKER]
            name = " ".join(bare) or state.name
        found.append((name, state))
    return found


def _has_parts(home: Home, name: set[str]) -> bool:
    """Whether something with this name reports what only a vehicle does."""
    return not name & OF_VEHICLE and any(
        name <= own and own & OF_VEHICLE
        for reading in home.readings
        for own in [{*words(reading.name), *words(reading.thing)}]
    )


def _is_vehicle(home: Home, name: str) -> bool:
    own = set(words(name))
    return bool(own & VEHICLES) or _has_parts(home, own)


def _say_seen(hass: HomeAssistant, home: Home) -> str:
    """Say whether a sensor or a camera sees a car where theirs would be."""
    cameras = [
        camera
        for camera in home.cameras
        if VEHICLE in camera.reports
        and PARKING & {*words(camera.name), *words(camera.area or "")}
    ]
    of_cameras = {i for camera in home.cameras for i in camera.reports.get(VEHICLE, ())}
    for reading in home.readings:
        state = hass.states.get(reading.entity_id)
        if (
            state
            and reading.kind in ("occupancy", "presence")
            and reading.entity_id not in of_cameras
            and VEHICLES & set(words(reading.name))
            and not _has_parts(home, set(words(reading.thing)))
            and (there := is_on(state)) is not None
        ):
            home.show([state])
            return f"{state.name} says that it {'is' if there else "isn't"} there."
    seen = {}
    for camera in cameras:
        states = map(hass.states.get, camera.reports[VEHICLE])
        ways = {is_on(state) for state in states if state} - {None}
        if ways:
            seen[camera] = True in ways
    if not seen:
        return ""
    told = [camera for camera in seen if seen[camera]] or list(seen)
    home.show(s for camera in told if (s := hass.states.get(camera.entity_id)))
    names = join([camera.name for camera in told])
    if len(told) == 1 and not CAMERA.search(names):
        names = f"{names} camera"
    if True in seen.values():
        return f"The {names} {'sees' if len(told) == 1 else 'see'} a vehicle now."
    return f"The {names} {"doesn't" if len(told) == 1 else "don't"} see a vehicle now."


def _say_hint(hass: HomeAssistant, home: Home, about: set[str]) -> str:
    """Read a sensor of the car itself that is about where it is."""
    for reading in home.readings:
        name, state = set(words(reading.name)), hass.states.get(reading.entity_id)
        if (
            state
            and state.state not in ("unavailable", "unknown")
            and about <= name
            and name & OF_PLACE
            and _is_vehicle(home, reading.thing)
        ):
            home.show([state])
            return say(hass, state)
    return ""


def _say(home: Home, found: list[tuple[str, State]], text: str) -> str:
    home.show(state for _, state in found)
    said = []
    for name, state in found:
        if state.state in ("unavailable", "unknown"):
            said.append(f"I can't tell where {name} is right now.")
            continue
        at_home = state.state == "home"
        if at_home:
            where = "is home"
        elif state.state == "not_home":
            where = "is away" if ELSEWHERE.search(text) else "isn't home"
        else:
            where = f"is at {state.state}"
        lead = ""
        if len(found) == 1 and not (WHERE.search(text) or EXACTLY.search(text)):
            lead = "Yes, " if at_home == (not ELSEWHERE.search(text)) else "No, "
        said.append(f"{lead}{name} {where}.")
    return " ".join(said)
