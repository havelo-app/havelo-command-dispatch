"""Thermostats, humidifiers, TVs and speakers, vacuums, scenes, lists and sensors."""

import asyncio
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Any

from homeassistant.const import UnitOfTemperature
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from . import to_do
from .calendars import (
    BEFORE,
    FAR,
    SOON,
    Event,
    answer_days,
    answer_when,
    looks_for_one,
    read,
    stretch,
)
from .forms import (
    DOWN,
    LEFT_ALONE,
    READING,
    SAYS_DOOR,
    SAYS_WINDOW,
    UP,
    kinds_in,
)
from .home import Device, Home, words
from .readings import find, other_kind, say
from .weather import FORECASTS, Forecast, elsewhere

_LOGGER = logging.getLogger(__name__)

DEAD = ("unavailable", "unknown")
TV_WORDS = {"tv", "television", "telly"}
MUSIC_WORDS = {"music", "song", "speaker", "radio"}
MEASURES = {
    "temperature": ("temperature",),
    "humidity": ("humidity",),
    "air quality": ("carbon_dioxide", "pm25", "pm10", "aqi"),
    "motion": ("motion", "occupancy", "presence"),
    "doors and windows": ("door", "window", "opening", "garage_door", "garage", "gate"),
}
# As many as an app can show next to an answer.
MOST_EVENTS = 20


@dataclass
class Reply:
    """What to say about one action."""

    said: str
    asks: bool = False
    changed: bool = False


def _players(hass: HomeAssistant, home: Home, action: dict[str, Any]) -> list[State]:
    return _in_rooms(hass, home, action, "media_player")


def _in_rooms(
    hass: HomeAssistant, home: Home, action: dict[str, Any], domain: str
) -> list[State]:
    """Return one kind of device in the rooms an action is about."""
    where, skip = action.get("where") or [], action.get("except") or []
    return [
        state
        for device in home.others
        if device.domain == domain
        and (device.area in where if where else device.area not in skip)
        and (state := hass.states.get(device.entity_id))
    ]


def is_tv(state: State) -> bool:
    """Whether this is a TV rather than a speaker."""
    return state.attributes.get("device_class") == "tv"


def busy_players(
    hass: HomeAssistant, home: Home, action: dict[str, Any]
) -> list[State]:
    """Return speakers that are playing and TVs that are on."""
    return [
        state
        for state in _players(hass, home, action)
        if state.state in ("playing", "buffering")
        or (is_tv(state) and state.state in ("on", "paused"))
    ]


def only_humidifiers_on(
    hass: HomeAssistant, home: Home, action: dict[str, Any]
) -> list[State]:
    """Return humidifiers and dehumidifiers that are on."""
    found = _in_rooms(hass, home, action, "humidifier")
    return [state for state in found if state.state == "on"]


def door_or_window(text: str) -> str:
    """Return which of the two they asked about."""
    if bool(SAYS_DOOR.search(text)) == bool(SAYS_WINDOW.search(text)):
        return "door or window"
    return "door" if SAYS_DOOR.search(text) else "window"


def of_that_kind(states: list[State], kind: str) -> list[State]:
    """Leave out the windows when they asked about a door, and the other way round."""
    if kind == "door or window":
        return states
    return [
        state
        for state in states
        if state.attributes.get("device_class") == "opening"
        or (state.attributes.get("device_class") == "window") == (kind == "window")
        or kind in words(state.name)
    ]


def about_music(text: str) -> bool:
    """Whether someone means the music, not the TV."""
    said = set(words(text))
    return bool({"music", "song"} & said) and not TV_WORDS & said


def the(rooms: list[str]) -> str:
    """Name rooms as in "the Kitchen and Office", but not "the Tom's Room"."""
    own = re.search(r"['’]s?\b", rooms[0])
    return join(rooms) if own else f"the {join(rooms)}"


def join(names: list[str], word: str = "and") -> str:
    """Join names for speech."""
    # One TV is often listed more than once under the same name.
    names = list(dict.fromkeys(names))
    return (
        names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"
    )


class Others:
    """Carries out one action on a device type with its own controls."""

    def __init__(
        self,
        hass: HomeAssistant,
        home: Home,
        action: dict[str, Any],
        text: str,
        context: Context,
        here: str | None,
    ) -> None:
        """Keep what the action needs."""
        self.hass, self.home, self.action = hass, home, action
        self.text, self.context, self.here = text, context, here
        # "Stop the music but leave the TV on" is only about the music.
        self.asked = LEFT_ALONE.sub(" ", text)
        self.do: str = action["do"]
        self.where: list[str] = action.get("where") or []
        self._unit = hass.config.units.temperature_unit
        self._celsius = self._unit == UnitOfTemperature.CELSIUS

    async def async_run(self) -> Reply:
        """Run the action for its type."""
        return await {
            "thermostat": self._thermostat,
            "humidifier": self._humidifier,
            "TV or speaker": self._media,
            "vacuum": self._vacuum,
            "scene": self._scene,
            "list": self._list,
            "sensor": self._sensor,
            "weather": self._weather,
            "calendar": self._calendar,
        }[self.action["what"]]()

    async def _call(
        self, domain: str, service: str, states: list[State], **data
    ) -> bool:
        try:
            await self.hass.services.async_call(
                domain,
                service,
                {"entity_id": [state.entity_id for state in states], **data},
                blocking=True,
                context=self.context,
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("%s.%s failed: %s", domain, service, err)
            self.home.failed |= {state.entity_id: state for state in states}
            return False
        self.home.show(states)
        return True

    def _find(self, *domains: str) -> tuple[list[State], list[State], bool]:
        """Return every device of a type, the ones meant, and if they were named."""
        pool = [d for d in self.home.others if d.domain in domains]
        rooms = self.where or ([self.here] if self.here else [])
        named = [d for d in pool if d.name == self.action.get("device")]
        # One TV is often there twice, once without a room.
        named = [d for d in named if not self.where or d.area in (*self.where, None)]

        def states(devices: list[Device]) -> list[State]:
            return [s for d in devices if (s := self.hass.states.get(d.entity_id))]

        if not named:
            named = self.home.named(self.asked, self.where, pool)
            # "Telly off, and the music in the kitchen" is another one in the kitchen.
            inside = [d for d in pool if d.area in self.where]
            if inside and not any(d.area in (*self.where, None) for d in named):
                named = []
        if named:
            return states(pool), states(named), True
        meant = [d for d in pool if d.area in rooms] or [
            d for d in pool if any(r.lower() in d.name.lower() for r in rooms)
        ]
        return states(pool), states(meant), False

    @property
    def _place(self) -> str:
        return f" in {the(self.where)}" if self.where else ""

    @property
    def _rooms_said(self) -> bool:
        return bool(self.home.rooms_in(self.text))

    async def _items(self, state: State) -> list[to_do.Item]:
        """Read a list, with what is checked off."""
        answer = await self.hass.services.async_call(
            "todo",
            "get_items",
            {
                "entity_id": state.entity_id,
                "status": ["needs_action", "completed"],
            },
            blocking=True,
            context=self.context,
            return_response=True,
        )
        return to_do.read(answer[state.entity_id]["items"])

    async def _items_or_none(self, state: State) -> list[to_do.Item] | None:
        """Read one of several lists. One that fails doesn't hide the others."""
        try:
            return await self._items(state)
        except HomeAssistantError as err:
            _LOGGER.warning("Nothing read from %s: %s", state.name, err)
            return None

    async def _thermostat(self) -> Reply:
        everything, meant, _ = self._find("climate")
        if not everything:
            return Reply("I didn't find a thermostat.")
        if not meant:
            if self.do == "check" and "thermostat" not in kinds_in(self.text):
                if found := self._say_rooms(self.where, "temperature"):
                    return found
            if len(everything) > 1 and self.do != "check":
                self.home.choices = [state.name for state in everything]
                names = join([state.name for state in everything], "or")
                if self.where:
                    missing = f"I didn't find a thermostat{self._place}."
                    return Reply(f"{missing} Which one: {names}?", asks=True)
                return Reply(f"Which thermostat: {names}?", asks=True)
            meant = everything
        ready = [state for state in meant if state.state not in DEAD]
        if not ready:
            return Reply(f"{meant[0].name} isn't responding.")
        if self.do == "check":
            self.home.show(ready[:4])
            return Reply(
                " ".join(self._describe_thermostat(state) for state in ready[:4])
            )
        said, changed = [], False
        for state in ready:
            text, ok = await self._set_thermostat(state)
            said.append(text)
            changed = changed or ok
        return Reply(" ".join(said), changed=changed)

    def _describe_thermostat(self, state: State) -> str:
        now, target = (
            state.attributes.get(key) for key in ("current_temperature", "temperature")
        )
        said = (
            f"{state.name} is off"
            if state.state == "off"
            else (
                f"{state.name} is set to {state.state.replace('_', ' or ')}"
                + (f" to {target:g}°" if target is not None else "")
            )
        )
        return f"{said}, and it's {now:g}° now." if now is not None else f"{said}."

    def _degrees(self) -> float | None:
        """Return the amount, with the half that the AI's form has no room for."""
        degrees = self.action.get("degrees")
        if degrees is None:
            return None
        if match := re.search(rf"\b{degrees}[.,](\d)\b", self.text):
            return degrees + int(match[1]) / 10
        half = re.search(rf"\b{degrees} and a half\b", self.text, re.IGNORECASE)
        return degrees + 0.5 if half else degrees

    async def _set_thermostat(self, state: State) -> tuple[str, bool]:
        attributes, name = state.attributes, state.name
        failed = f"{name} didn't respond."
        if self.do in ("on", "off"):
            ok = await self._call("climate", f"turn_{self.do}", [state])
            return (f"Turned {self.do} {name}." if ok else failed), ok
        low, high = (7, 35) if self._celsius else (45, 95)
        low, high = attributes.get("min_temp", low), attributes.get("max_temp", high)
        degrees = self._degrees()
        extra: dict[str, Any] = {}
        target = attributes.get("temperature")
        # "Down 3 degrees" is a change. No thermostat can be set that low.
        said = set(words(self.text))
        # Past this, it's a temperature and not a change.
        most = 8 if self._celsius else 15
        is_goal = bool(degrees and re.search(rf"\b(to|at) {degrees:g}\b", self.text))
        if self.do == "set" and degrees and not is_goal and (UP | DOWN) & said:
            if degrees < low or degrees <= most:
                self.do = "warmer" if UP & said else "cooler"
        elif self.do != "set" and degrees and low <= degrees <= high:
            if is_goal or degrees > most:
                self.do = "set"
        if self.do == "set":
            if degrees is None:
                return "To what temperature?", False
            if not low <= degrees <= high:
                self.home.show([state])
                return f"{name} only goes from {low:g} to {high:g}°.", False
            wanted = degrees
        else:
            nudge = 1 if self._celsius else 2
            step = degrees if degrees and degrees <= most else nudge
            change = step if self.do == "warmer" else -step
            pair = attributes.get("target_temp_low"), attributes.get("target_temp_high")
            if target is None and None not in pair:
                data = {
                    "target_temp_low": pair[0] + change,
                    "target_temp_high": pair[1] + change,
                }
                ok = await self._call("climate", "set_temperature", [state], **data)
                said = f"Set {name} between {data['target_temp_low']:g} and {data['target_temp_high']:g}°."
                return (said if ok else failed), ok
            now = attributes.get("current_temperature")
            start = target if target is not None else now
            if start is None:
                return f"{name} doesn't report a temperature.", False
            mode = "heat" if self.do == "warmer" else "cool"
            if state.state == "off":
                if mode not in (attributes.get("hvac_modes") or []):
                    self.home.show([state])
                    return f"{name} is off and can't {mode}.", False
                extra["hvac_mode"] = mode
                # Its old target may already be on the right side.
                if now is not None and (start - now) * change > 0:
                    change = 0
            wanted = min(high, max(low, start + change))
        ok = await self._call(
            "climate", "set_temperature", [state], temperature=wanted, **extra
        )
        return (f"Set {name} to {wanted:g}°." if ok else failed), ok

    async def _humidifier(self) -> Reply:
        everything, meant, _ = self._find("humidifier")
        if self.do == "check" and not meant and (self.where or self.here):
            # "Is it stuffy in the den?" is about the air, not a device.
            self.action = {**self.action, "measure": "humidity"}
            return await self._sensor()
        if not meant and len(everything) == 1:
            meant = everything
        if not meant:
            if not everything:
                return Reply("I didn't find a humidifier.")
            self.home.choices = [state.name for state in everything]
            names = join([state.name for state in everything], "or")
            return Reply(f"Which one: {names}?", asks=True)
        ready = [state for state in meant if state.state not in DEAD]
        if not ready:
            return Reply(f"{meant[0].name} isn't responding.")
        names = join([state.name for state in ready])
        if self.do == "check":
            self.home.show(ready)
            return Reply(" ".join(f"{state.name} is {state.state}." for state in ready))
        if self.do == "set":
            if (percent := self.action.get("percent")) is None:
                return Reply("To what percent?", asks=True)
            ok = await self._call("humidifier", "set_humidity", ready, humidity=percent)
            done = f"Set {names} to {percent}%."
        else:
            ok = await self._call("humidifier", f"turn_{self.do}", ready)
            done = f"Turned {self.do} {names}."
        return Reply(done if ok else f"{names} didn't respond.", changed=ok)

    async def _all_off(self) -> Reply:
        """Stop TVs and music along with everything else."""
        said, changed = [], False
        busy = busy_players(self.hass, self.home, self.action)
        able = [s for s in busy if (s.attributes.get("supported_features") or 0) & 256]
        rest = [s for s in busy if s not in able]
        for states, service, verb in (
            (able, "turn_off", "Turned off"),
            (rest, "media_pause", "Paused"),
        ):
            if not states:
                continue
            names = join([state.name for state in states])
            ok = await self._call("media_player", service, states)
            said.append(f"{verb} {names}." if ok else f"{names} didn't respond.")
            changed = changed or ok
        return Reply(" ".join(said), changed=changed)

    async def _media(self) -> Reply:
        if self.do == "all off":
            return await self._all_off()
        everything, meant, named = self._find("media_player")
        rooms = bool(self.where or self.here)
        pool = [
            s for s in (meant if rooms or named else everything) if s.state not in DEAD
        ]
        said = set(words(self.asked))
        tv = bool(TV_WORDS & said) and not MUSIC_WORDS & said
        if tv and not named:
            pool = [s for s in pool if is_tv(s)]
        thing = "TV" if tv else "speaker"
        playing = [state for state in pool if state.state in ("playing", "buffering")]
        # "Pause the music" leaves the TV alone, unless only the TV is playing.
        if about_music(self.asked) and not named:
            playing = [state for state in playing if not is_tv(state)] or playing
        if self.do == "check":
            if {"volume", "loud"} & set(words(self.text)):
                heard = [
                    f"{state.name} is at {round(level * 100)}%."
                    for state in (pool if named else playing)
                    if (level := state.attributes.get("volume_level")) is not None
                ]
                self.home.show(pool if named else playing)
                if heard:
                    return Reply(" ".join(dict.fromkeys(heard)))
            if not playing:
                if named and pool:
                    self.home.show(pool[:1])
                    return Reply(f"{pool[0].name} is {pool[0].state}.")
                return Reply(f"Nothing is playing{self._place}.")
            self.home.show(playing[:4])
            said = [
                f"{state.attributes['media_title']} is playing on {state.name}."
                if state.attributes.get("media_title")
                else f"{state.name} is playing."
                for state in playing
            ]
            return Reply(" ".join(list(dict.fromkeys(said))[:4]))
        if self.do == "on" and rooms and not named:
            # One TV is often listed under several names, and one of them is on.
            on = [s for s in pool if is_tv(s) and s.state not in ("off", "standby")]
            if on and (tv or not kinds_in(self.text)):
                self.home.show(on[:1])
                return Reply(f"{on[0].name} is on already.")
        if self.do in ("on", "off"):
            feature = 128 if self.do == "on" else 256
            able = [
                state
                for state in pool
                if (state.attributes.get("supported_features") or 0) & feature
                and (
                    state.state == "off"
                    if self.do == "on"
                    # An idle speaker is as good as off, unless they named it.
                    else state.state not in (("off",) if named else ("off", "idle"))
                )
            ]
            if not able:
                if pool:
                    self.home.show(pool)
                    return Reply(f"The {thing}{self._place} is {self.do} already.")
                return Reply(f"I didn't find a {thing}{self._place} that's responding.")
            # One TV is often listed more than once under the same name.
            names = sorted({state.name for state in able})
            if len(names) > 1 and self.do == "on":
                question = f"Which one: {join(names[:4], 'or')}?"
                self.home.choices = names[:4] if rooms else []
                return Reply(question if rooms else "In which room?", asks=True)
            ok = await self._call("media_player", f"turn_{self.do}", able)
            done = f"Turned {self.do} {join(names[:4])}."
            return Reply(done if ok else f"{names[0]} didn't respond.", changed=ok)
        targets = playing
        if self.do == "play":
            targets = [state for state in pool if state.state == "paused"]
        elif not targets and self.do != "pause":
            targets = [state for state in pool if state.state in ("paused", "on")]
        if not targets:
            if self.do == "play":
                if not {"resume", "unpause", "continue", "keep"} & set(
                    words(self.text)
                ):
                    return Reply("I can't pick what to play yet.")
                if playing:
                    self.home.show(playing[:4])
                    names = join([state.name for state in playing][:4])
                    return Reply(f"{names} is playing already.")
                return Reply(f"Nothing is paused{self._place}.")
            return Reply(f"Nothing is playing{self._place}.")
        names = join([state.name for state in targets][:4])
        if self.do in ("louder", "quieter", "set"):
            return await self._volume(targets, names)
        service, data, done = {
            "play": ("media_play", {}, f"Playing on {names}."),
            "pause": ("media_pause", {}, f"Paused {names}."),
            "next": ("media_next_track", {}, "Skipped."),
            "previous": ("media_previous_track", {}, "Went back."),
            "mute": ("volume_mute", {"is_volume_muted": True}, f"Muted {names}."),
            "unmute": ("volume_mute", {"is_volume_muted": False}, f"Unmuted {names}."),
        }[self.do]
        ok = await self._call("media_player", service, targets, **data)
        return Reply(done if ok else f"{names} didn't respond.", changed=ok)

    async def _volume(self, targets: list[State], names: str) -> Reply:
        percent, ok = self.action.get("percent"), True
        if self.do == "set" and percent is None:
            return Reply("To what volume?", asks=True)
        for state in targets:
            level = state.attributes.get("volume_level")
            if percent is None and level is None:
                step = "volume_up" if self.do == "louder" else "volume_down"
                ok = await self._call("media_player", step, [state]) and ok
                continue
            if percent is None:
                wanted = level + (0.1 if self.do == "louder" else -0.1)
            else:
                wanted = percent / 100
            wanted = round(min(1, max(0, wanted)), 2)
            ok = (
                await self._call(
                    "media_player", "volume_set", [state], volume_level=wanted
                )
                and ok
            )
        done = {"louder": "Turned up", "quieter": "Turned down"}.get(self.do)
        said = f"{done} {names}." if done else f"Set {names} to {percent}%."
        return Reply(said if ok else f"{names} didn't respond.", changed=ok)

    async def _vacuum(self) -> Reply:
        everything, meant, named = self._find("vacuum")
        if not named:
            # A litter box is a vacuum to Home Assistant, but it can't drive home.
            meant = [
                state
                for state in everything
                if (state.attributes.get("supported_features") or 0) & 16
            ]
        if not meant:
            return Reply("I didn't find a vacuum.")
        ready = [state for state in meant if state.state not in DEAD]
        if not ready:
            return Reply(f"{join([state.name for state in meant])} isn't responding.")
        names = join([state.name for state in ready])
        if self.do == "check":
            self.home.show(ready)
            return Reply(
                " ".join(
                    f"{state.name} is "
                    f"{'reporting an error' if state.state == 'error' else state.state}."
                    for state in ready
                )
            )
        said = set(words(self.text))
        stops = {"stop", "pause", "halt"} & said
        goes = {"home", "dock", "charge", "charger", "back", "base"} & said
        if self.do == "return home" and stops and not goes:
            self.do = "stop cleaning"
        elif self.do == "stop cleaning" and goes:
            self.do = "return home"
        service, done = {
            "start cleaning": (
                "start",
                f"Started {names}."
                + (" I can't send it to one room yet." if self._rooms_said else ""),
            ),
            "stop cleaning": ("stop", f"Stopped {names}."),
            "return home": ("return_to_base", f"Sent {names} home."),
        }[self.do]
        ok = await self._call("vacuum", service, ready)
        return Reply(done if ok else f"{names} didn't respond.", changed=ok)

    async def _scene(self) -> Reply:
        scenes = {d.name: d for d in self.home.others if d.domain == "scene"}
        device = scenes.get(self.action.get("device") or self.action.get("name", ""))
        if device is None or not (state := self.hass.states.get(device.entity_id)):
            return Reply("I didn't find that scene.")
        ok = await self._call("scene", "turn_on", [state])
        return Reply(f"{device.name} is on." if ok else "That didn't work.", changed=ok)

    async def _list(self) -> Reply:
        lists = [d for d in self.home.others if d.domain == "todo"]
        named = [d for d in lists if d.name == self.action.get("device")]
        named = named or self.home.named(self.text, [], lists)
        named = [d for d in named if to_do.is_named(d, self.text)]
        if self.do == "check" and (found := await self._to_do(lists, named)):
            return found
        if named:
            # "The shopping list" is "Shopping" as well as "Shopping list".
            own = set(words(named[0].name)) - {"list"}
            fits = [d for d in lists if set(words(d.name)) - {"list"} == own]
            fits.sort(key=lambda d: d != named[0])
        elif self.do == "add" and self._is_task():
            fits = [d for d in lists if not to_do.is_for_shopping(d)] or lists
            if len(names := {d.name for d in fits}) > 1:
                self.home.choices = sorted(names)
                return Reply(f"Which list: {join(self.home.choices, 'or')}?", asks=True)
        else:
            fits = sorted(lists, key=lambda d: not to_do.is_for_shopping(d))
        states = self._ready(fits)
        # A list counts what is still on it, and the one in use isn't empty.
        in_use = [s for s in states if s.state != "0"] if named else states
        state = next(iter(in_use or states), None)
        if state is None:
            return Reply("I can't reach your list.")
        if self.do == "check":
            return await self._whole_list(state)
        items = [i.strip() for i in self.action.get("items") or [] if i.strip()]
        if not items:
            return Reply("What should I add?", asks=True)
        if self.do == "add":
            self.home.show([state])
            return await self._add(state, items)
        if not named or to_do.SAYS_DONE.search(self.text):
            found = await self._list_with(states, items)
            if not found and to_do.SAYS_DONE.search(self.text):
                return Reply(to_do.NOT_LISTED)
            state = found or state
        self.home.show([state])
        return await self._check_off(state, items)

    def _is_task(self) -> bool:
        """Whether this is about something to do, and not something to buy."""
        said = to_do.TASKS.search(self.text)
        return bool(said) or self.action.get("about") == to_do.TO_DO

    def _ready(self, devices: list[Device]) -> list[State]:
        states = [self.hass.states.get(device.entity_id) for device in devices]
        return [s for s in states if s and s.state not in DEAD]

    async def _whole_list(self, state: State) -> Reply:
        self.home.show([state])
        self.home.todo = to_do.Shown([state.entity_id]).given()
        items = await self._items(state)
        return Reply(to_do.answer_all(state.name, items))

    async def _to_do(self, lists: list[Device], named: list[Device]) -> Reply | None:
        """Say what there is to do on some days, or on every list."""
        to_buy = not self._is_task()
        if any(map(to_do.is_for_shopping, named)) or (to_buy and not named):
            return None
        meant = named or [d for d in lists if not to_do.is_for_shopping(d)]
        states = self._ready(meant)
        if not states:
            return Reply("I can't reach your list.") if meant else None
        now = dt_util.now()
        asked = to_do.days_asked(self.text, now)
        if len(states) == 1 and not asked:
            return await self._whole_list(states[0])
        read = await asyncio.gather(*map(self._items_or_none, states))
        items = [item for found in read for item in found or []]
        if all(found is None for found in read):
            return Reply("I can't reach your lists.")
        if not asked:
            last = max((i.due for i in items if i.due), default=now)
            asked = to_do.from_today(max(last, now), now)
        states = [s for s, found in zip(states, read, strict=True) if found is not None]
        self.home.show(states)
        ids = [state.entity_id for state in states]
        self.home.todo = to_do.Shown(ids, days=asked).given()
        return Reply(to_do.answer_days(items, asked, now))

    async def _add(self, state: State, items: list[str]) -> Reply:
        before = await self._items(state)
        new = [i for i in items if not any(b.is_same(i) and not b.done for b in before)]
        if new and self.action.get("asks"):
            self.home.choices = ["Yes", "No"]
            self.home.offer = f"add {join(new)} to my shopping list"
            return Reply(f"Should I add {join(new)} to {state.name}?", asks=True)
        added, known, failed, reopened = [], [], [], []
        for said in items:
            same = [item for item in before if item.is_same(said)]
            if any(not item.done for item in same):
                known.append(said)
                continue
            # Something bought before is still there, checked off.
            if same and await self._update(state, same[0], "needs_action"):
                reopened.append(same[0].uid)
            elif not await self._call(
                "todo", "add_item", [state], item=said[:1].upper() + said[1:]
            ):
                failed.append(said)
                continue
            added.append(said)
        if not added and not known:
            return Reply(f"I couldn't add {join(failed, 'or')}.")
        had = {item.uid for item in before}
        after = await self._items(state) if len(added) > len(reopened) else []
        new = [item.uid for item in after if item.uid not in had]
        self.home.todo = to_do.Shown(
            [state.entity_id], added=new, reopened=reopened
        ).given()
        speech = to_do.say_added(added, known, state.name)
        if failed:
            speech += f" I couldn't add {join(failed, 'or')}."
        if to_do.wants_reminder(self.text, to_do.is_for_shopping(state)):
            speech += " I can't send reminders."
        return Reply(speech, changed=bool(added))

    async def _list_with(self, states: list[State], items: list[str]) -> State | None:
        """Find the list that what they did or bought is on."""
        read = await asyncio.gather(*map(self._items_or_none, states))
        for state, found in zip(states, read, strict=True):
            left = [item for item in found or [] if not item.done]
            if any(to_do.find(left, said) for said in items):
                return state
        return None

    async def _check_off(self, state: State, items: list[str]) -> Reply:
        left = [item for item in await self._items(state) if not item.done]
        done, missing, checked = [], [], []
        for said in items:
            found = to_do.find(left, said)
            if found and self._did_other(state, found):
                return Reply(self._ask_if_done(found), asks=True)
            if found and await self._update(state, found, "completed"):
                left.remove(found)
                done.append(found.summary)
                checked.append(found.uid)
            else:
                missing.append(said)
        self.home.todo = to_do.Shown([state.entity_id], checked=checked).given()
        speech = to_do.say_checked(done, missing, len(left), state.name)
        return Reply(speech, changed=bool(done))

    def _did_other(self, state: State, item: to_do.Item) -> bool:
        """Whether what they did isn't what this says: they paid, and didn't call."""
        return not to_do.is_for_shopping(state) and to_do.is_other_deed(
            item.summary, self.text
        )

    def _ask_if_done(self, item: to_do.Item) -> str:
        self.home.choices = ["Yes", "No"]
        self.home.offer = to_do.as_done(item.summary)
        return f"Is “{item.summary}” done?"

    async def async_named_item(self) -> tuple[State, to_do.Item] | None:
        """Return the one thing to do that they name all of: "the books are back"."""
        lists = [d for d in self.home.others if d.domain == "todo"]
        states = self._ready([d for d in lists if not to_do.is_for_shopping(d)])
        read = await asyncio.gather(*map(self._items_or_none, states))
        about = {
            item.key: (state, item)
            for state, items in zip(states, read, strict=True)
            for item in items or []
            if not item.done and to_do.is_about(item.summary, self.text)
        }
        return next(iter(about.values())) if len(about) == 1 else None

    async def async_ask_done(self) -> str:
        """Ask about "Call the plumber" when they say that they talked to one."""
        if not (found := await self.async_named_item()):
            return ""
        state, item = found
        self.home.show([state])
        return self._ask_if_done(item)

    async def async_done(self) -> str:
        """Check off what they say they did, if that is on a list."""
        states = self._ready([d for d in self.home.others if d.domain == "todo"])
        read = await asyncio.gather(*map(self._items_or_none, states))
        said = []
        for state, items in zip(states, read, strict=True):
            left = [item for item in items or [] if not item.done]
            if done := to_do.find_done(left, self.text):
                self.home.show([state])
                reply = await self._check_off(state, [item.summary for item in done])
                self.home.changed = self.home.changed or reply.changed
                said.append(reply.said)
        return " ".join(said)

    async def _update(self, state: State, item: to_do.Item, status: str) -> bool:
        return await self._call(
            "todo", "update_item", [state], item=item.key, status=status
        )

    def _has_sensor(self, measure: str) -> bool:
        """Whether the rooms have a sensor of their own for this."""
        return any(
            state.attributes.get("device_class") in MEASURES[measure]
            for state in self._find("sensor")[1]
            if state.state not in DEAD
        )

    def room_reading(self, room: str, measure: str) -> tuple[str, list[State]] | None:
        """Return a room's temperature or humidity, and what measured it."""

        def number(entity_id: str | None) -> float | None:
            state = self.hass.states.get(entity_id) if entity_id else None
            try:
                value = float(state.state) if state else None
            except ValueError:
                return None
            unit = state and state.attributes.get("unit_of_measurement")
            if value is None or unit not in TemperatureConverter.VALID_UNITS:
                return value
            return TemperatureConverter.convert(value, unit, self._unit)

        # The sensor chosen for the room in Home Assistant's area settings.
        area = ar.async_get(self.hass).async_get_area_by_name(room)
        chosen = getattr(area, f"{measure}_entity_id", None) if area else None
        if (value := number(chosen)) is not None:
            return str(round(value)), [self.hass.states.get(chosen)]
        if measure == "temperature":
            for device in self.home.others:
                if device.domain == "climate" and device.area == room:
                    state = self.hass.states.get(device.entity_id)
                    now = state and state.attributes.get("current_temperature")
                    if now is not None:
                        return str(round(now)), [state]
        registry = er.async_get(self.hass)
        found: dict[str, list[tuple[str | None, float, State]]] = {
            "temperature": [],
            "humidity": [],
            measure: [],
        }
        for device in self.home.others:
            state = self.hass.states.get(device.entity_id)
            kind = state and state.attributes.get("device_class")
            if device.domain != "sensor" or device.area != room or kind not in found:
                continue
            if (value := number(device.entity_id)) is not None:
                entry = registry.async_get(device.entity_id)
                own = entry.device_id if entry else None
                found[kind].append((own, value, state))
        # Cars and ovens report temperatures too. A sensor meant for the room's
        # air nearly always reports temperature and humidity together.
        other = "humidity" if measure == "temperature" else "temperature"
        both = {device for device, *_ in found[other] if device}
        readings = [
            (value, state) for device, value, state in found[measure] if device in both
        ] or [(value, state) for _, value, state in found[measure]]
        if not readings:
            return None
        values = [value for value, _ in readings]
        # Readings this far apart don't describe one room.
        apart = 4 if measure == "temperature" and self._celsius else 8
        if max(values) - min(values) > apart:
            said = f"between {round(min(values))} and {round(max(values))}"
            return said, [state for _, state in readings]
        middle = median(values)
        nearest = min(readings, key=lambda reading: abs(reading[0] - middle))
        return str(round(middle)), [nearest[1]]

    def _say_rooms(self, rooms: list[str], measure: str) -> Reply | None:
        """Say how warm or humid it is in each of these rooms, if that is known."""
        unit = "°" if measure == "temperature" else "% humidity"
        readings = []
        for room in self._rooms_having(rooms, measure):
            if reading := self.room_reading(room, measure):
                readings.append(f"{reading[0]}{unit} in {the([room])}")
                self.home.show(reading[1])
        return Reply(f"It's {join(readings)}.") if readings else None

    def _rooms_having(self, rooms: list[str], measure: str) -> list[str]:
        """Look in the "Main Bedroom" when the "Bedroom" has no such sensor."""
        found = []
        for room in rooms:
            if not self.room_reading(room, measure):
                near = self.home.rooms_ending(room)
                found += [r for r in near if self.room_reading(r, measure)]
            found.append(room)
        return list(dict.fromkeys(found))

    async def _weather(self) -> Reply:
        """Ask the home's weather services until one knows."""
        everything, _, _ = self._find("weather")
        pool = [device for device in self.home.others if device.domain == "weather"]
        named = {device.entity_id for device in self.home.named(self.text, None, pool)}
        ready = [state for state in everything if state.state not in DEAD]
        meant = [state for state in ready if state.entity_id in named] or ready
        if not meant:
            return Reply("The weather service isn't responding.")
        about = self.action.get("about") or "general"
        guess = self.action.get("when") or "now"
        said = source = None
        for state in meant:
            forecast = Forecast(
                state.name,
                state.state,
                dict(state.attributes),
                await self._forecasts(state),
                dt_util.now(),
            )
            answer = forecast.answer(self.text, about, guess)
            said, source = (said, source) if said else (answer, state)
            if "doesn't" not in answer:
                said, source = answer, state
                break
        self.home.show([source])
        names = [state.name for state in everything]
        if elsewhere(self.text, self.hass.config.location_name, *names):
            return Reply(f"I only know the weather at home. {said}")
        if re.search(r"\b(inside|indoors)\b", self.text, re.IGNORECASE):
            return Reply(f"{said}{self._inside()}")
        return Reply(said)

    def _inside(self) -> str:
        """Return the usual temperature on the thermostats, to compare with outside."""
        found = [
            now
            for state in self._find("climate")[0]
            if (now := state.attributes.get("current_temperature")) is not None
        ]
        return f" It's {round(median(found))}° inside." if found else ""

    async def _forecasts(self, state: State) -> dict[str, list[dict[str, Any]]]:
        """Read every kind of forecast this service has."""
        features = state.attributes.get("supported_features") or 0
        found = {}
        for kind, bit in FORECASTS.items():
            if not features & bit:
                continue
            try:
                answer = await self.hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": state.entity_id, "type": kind},
                    blocking=True,
                    context=self.context,
                    return_response=True,
                )
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("No %s forecast from %s: %s", kind, state.name, err)
                continue
            found[kind] = answer[state.entity_id]["forecast"]
        return found

    async def _events(
        self, calendars: list[State], start: datetime, end: datetime
    ) -> list[Event] | None:
        """Read the calendars. One that fails doesn't hide the others."""

        async def one(state: State) -> list[Event] | None:
            try:
                answer = await self.hass.services.async_call(
                    "calendar",
                    "get_events",
                    {
                        "entity_id": state.entity_id,
                        "start_date_time": start.isoformat(),
                        "end_date_time": end.isoformat(),
                    },
                    blocking=True,
                    context=self.context,
                    return_response=True,
                )
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("No events from %s: %s", state.name, err)
                self.home.failed[state.entity_id] = state
                return None
            found = answer[state.entity_id]["events"]
            return read(state.entity_id, state.name, found)

        read_ones = await asyncio.gather(*map(one, calendars))
        if all(found is None for found in read_ones):
            return None
        return [event for found in read_ones for event in found or ()]

    async def _calendar(self) -> Reply:
        """Say what is on some day, or when something is."""
        if BEFORE.search(self.text):
            return Reply("I can only look ahead on the calendar.")
        named = self.home.named(self.text, among=self.home.calendars)
        calendars = [
            state
            for device in named or self.home.calendars
            if (state := self.hass.states.get(device.entity_id))
        ]
        names = [device.name for device in named]
        now = dt_util.now()
        dead = Reply("The calendar isn't responding.")
        if looks_for_one(self.text):
            # Most are soon, and a year takes some services a while.
            for ahead in (SOON, FAR):
                events = await self._events(calendars, now, now + ahead)
                if events is None:
                    return dead
                if found := answer_when(self.text, events, names, now):
                    break
            said, events = found or ("I didn't find that on the calendar.", [])
        else:
            asked = stretch(self.text, self.action.get("when") or "now", now)
            events = await self._events(calendars, asked.start, asked.end)
            if events is None:
                return dead
            said, events = answer_days(self.text, events, names, asked, now)
        self.home.events = [event.shown() for event in events[:MOST_EVENTS]]
        having = {event.calendar_id for event in events}
        self.home.show(s for s in calendars if s.entity_id in having or not events)
        return Reply(said)

    def _one_sensor(self, states: list[State]) -> Reply:
        """Read a sensor they called by name."""
        ready = [state for state in states if state.state not in DEAD]
        if not ready:
            return Reply(f"{self.action['device']} isn't responding.")
        self.home.show(ready[:1])
        return Reply(say(self.hass, ready[0]))

    async def _sensor(self) -> Reply:
        if "device" in self.action:
            return self._one_sensor(self._find("sensor", "binary_sensor", "cover")[1])
        measure = self.action.get("measure") or "temperature"
        rooms_asked = self.where or ([self.here] if self.here else [])
        about_thermostat = "thermostat" in kinds_in(self.text)
        if measure == "temperature" and about_thermostat:
            return await self._thermostat()
        # A stuffy room without a humidity sensor may still have a temperature.
        if (
            measure in ("humidity", "air quality")
            and rooms_asked
            and not {"humid", "humidity", "damp", "dry", "co2"} & set(words(self.text))
            and not any(self.room_reading(room, measure) for room in rooms_asked)
            and not self._has_sensor(measure)
            and any(self.room_reading(room, "temperature") for room in rooms_asked)
        ):
            measure = "temperature"
        if (
            measure in ("temperature", "humidity")
            and rooms_asked
            and not about_thermostat
        ):
            if found := self._say_rooms(rooms_asked, measure):
                return found
        # "The battery of my bike" is not the humidity, however much the AI wants it.
        if not (rooms_asked or set(words(measure)) & set(words(self.text))):
            if asked := find(self.home, self.text):
                return Reply(asked.missing)
            if kind := other_kind(self.text):
                return Reply(f"I can't find a {kind} sensor for that.")
        classes = MEASURES[measure]
        _, meant, named = self._find("sensor", "binary_sensor", "cover")
        everything = [
            (state, device.area)
            for device in self.home.others
            if device.domain in ("sensor", "binary_sensor", "cover")
            and (state := self.hass.states.get(device.entity_id))
        ]

        def measuring(states: Iterable[State]) -> list[State]:
            found = [
                state
                for state in states
                if state.attributes.get("device_class") in classes
                and state.state not in DEAD
            ]
            if measure == "doors and windows":
                return of_that_kind(found, door_or_window(self.text))
            return found

        found = measuring(
            meant if named or self.where else (state for state, _ in everything)
        )
        if not found and not named:
            near = [r for room in self.where for r in self.home.rooms_ending(room)]
            if found := measuring(state for state, area in everything if area in near):
                self.where = [
                    room
                    for room in dict.fromkeys(near)
                    if any(area == room and s in found for s, area in everything)
                ]
        if measure == "temperature" and not named:
            rooms = [
                state
                for device in self.home.others
                if device.domain == "climate"
                and (not self.where or device.area in self.where)
                and (state := self.hass.states.get(device.entity_id))
                and state.attributes.get("current_temperature") is not None
            ]
            if rooms:
                self.home.show(rooms[:3])
                return Reply(" ".join(self._describe_thermostat(s) for s in rooms[:3]))
        if not found:
            if not (self.where or READING.search(self.text)):
                return Reply("I can't find a sensor for that.")
            kind = measure
            if measure == "doors and windows":
                kind = door_or_window(self.text)
            return Reply(f"I didn't find any {kind} sensors{self._place}.")
        if measure in ("motion", "doors and windows"):
            on = [state for state in found if state.state in ("on", "open", "opening")]
            word = "open" if measure != "motion" else "seeing motion"
            self.home.show(on or found[:8], among=found)
            if len(found) == 1:
                rest = "closed" if measure != "motion" else "not seeing motion"
                return Reply(f"{found[0].name} is {word if on else rest}.")
            if not on:
                return Reply(
                    f"No motion{self._place}."
                    if measure == "motion"
                    else f"Nothing is open{self._place}."
                )
            verb = "is" if len(on) == 1 else "are"
            return Reply(f"{join([state.name for state in on])} {verb} {word}.")
        self.home.show(found[:3])
        readings = [
            f"{state.name} is {state.state}{state.attributes.get('unit_of_measurement', '')}"
            for state in found[:3]
        ]
        return Reply(f"{join(readings)}.")
