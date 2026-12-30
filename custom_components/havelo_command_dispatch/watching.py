"""Questions about what cameras see: live, right now, or any time before."""

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .cameras import ANIMAL, PERSON, VEHICLE, Camera, Look
from .forms import COMMANDS, EVERY_CAMERA, LIVE, SHOWS
from .home import Home, words
from .looking_back import (
    at_moment,
    draw_times,
    join_moments,
    say_clock,
    say_count,
    say_cut_off,
    say_often,
)
from .others import MEASURES, join
from .over_time import (
    HOW_LONG,
    HOW_OFTEN,
    WAS,
    WHEN,
    Time,
    async_read,
    async_read_times,
)
from .past import Change, Verb, is_on, look_up, say_span, say_when
from .periods import Period, day_of, past_period, say_length

CAMERA_WORDS = "camera cam video feed footage livestream stream"
CAMERA = re.compile(
    rf"\b({CAMERA_WORDS.replace(' ', '|')}|live stream)s?\b", re.IGNORECASE
)
# Someone who names no place still means the cameras: "did anyone come by".
COMES = re.compile(
    r"\b(com(e|es|ing)|came|stop\w* by|pass\w* by|drove|drive|driven|arriv\w+|visit\w*|outside|out (there|front|back)|been (here|by|around))\b",
    re.IGNORECASE,
)
RINGS = re.compile(r"\b(rang|rung|ring(s|ing)?|press(ed)?|knock\w*)\b", re.IGNORECASE)
LAST = re.compile(r"\b(last|latest|most recent(ly)?)\b", re.IGNORECASE)
IF_SO = re.compile(
    r"^\W*((please )?(tell me|let me know|check|see) )?(if|whether|is|are|was|were|did|has|have|any\w*)\b",
    re.IGNORECASE,
)
OWNER = {"my": "your", "our": "your", "your": "your"}
# "Come to the front door" is at it, "pull into the garage" is in it.
PLACED = {
    "into": "in",
    "inside": "in",
    "in": "in",
    "on": "on",
    "by": "by",
    "near": "near",
}

# Words that say nothing more than that they want to look, or ask if someone was there.
# With any other word, the AI reads the request.
PLAIN = set(
    words(
        "a an the is are was were did do does has have had been be am i any my me our we us"
        " you your can could would will please in on at of to for from by up it its this that"
        " there here and or if tell know let so just ever still yet right now currently all"
        " which what when who how many much often time again lately recently first last latest"
        " most recent near around into inside s re"
        " show showed shown see seen saw look looks looking view watch take peek pull pulled"
        " live bring open put display play going happening happened go went"
        " come came coming comes stop stopped arrive arrived park parked drive drove driven"
        " walk walked visit visited pass passed get got outside out spotted detected"
    )
) | set(words(CAMERA_WORDS))
# What a camera's name has beside the place it watches.
SAME = {"doorbell": "door", "bell": "", **dict.fromkeys(words(CAMERA_WORDS), "")}
SEEN = (Verb("", "", "has been there"), Verb("", "", "hasn't been there"))
MOST_SHOWN = 4
# People say "at 3" about anything close to it.
ABOUT_THEN = timedelta(minutes=30)


@dataclass(frozen=True)
class Kind:
    """What a camera sees, and the words for it."""

    # These mean any of its kind.
    any_of: frozenset[str]
    # A sensor for vehicles can't tell a truck from a car.
    some_of: frozenset[str]
    some: str
    none: str
    seen: str
    many: str


def _said(text: str) -> frozenset[str]:
    return frozenset(words(text))


KINDS = {
    VEHICLE: Kind(
        _said("car vehicle"),
        _said("truck van suv bus motorcycle motorbike pickup jeep"),
        "a vehicle",
        "no vehicle",
        "a vehicle",
        "vehicles",
    ),
    ANIMAL: Kind(
        _said("animal"),
        _said("dog cat pet puppy deer raccoon coyote fox rabbit squirrel bear"),
        "an animal",
        "no animal",
        "an animal",
        "animals",
    ),
    PERSON: Kind(
        _said("anyone anybody someone somebody nobody person people visitor"),
        _said(
            "who man woman guy lady kid child mailman postman courier delivery guest"
            " stranger neighbor neighbour"
        ),
        "someone",
        "nobody",
        "anyone",
        "people",
    ),
}
KIND_WORDS = frozenset().union(*(k.any_of | k.some_of for k in KINDS.values()))


def kind_in(text: str) -> str:
    """Return what they ask about, if they say so."""
    said = set(words(text))
    return next(
        (k for k, one in KINDS.items() if said & (one.any_of | one.some_of)), ""
    )


def _spelled(name: str) -> list[str]:
    return [word for one in words(name) if (word := SAME.get(one, one))]


def _tokens(text: str) -> list[tuple[str, int, int]]:
    """Return each word the way a camera's name spells it, and where it is."""
    return [
        ("".join(SAME.get(word, word) for word in words(found[0])), *found.span())
        for found in re.finditer(r"[\w'’]+", text)
    ]


def _spans(tokens: list[tuple[str, int, int]], name: str) -> list[tuple[int, int]]:
    """Find a name in the words. "Back yard" is the "Backyard"."""
    whole, found = "".join(_spelled(name)), []
    for first, (start, *_) in enumerate(tokens):
        said, last = "", first
        while start and len(said) < len(whole) and last < len(tokens):
            said += tokens[last][0]
            last += 1
        if whole and said == whole:
            found.append((first, last))
    return found


def named(home: Home, text: str) -> tuple[dict[Camera, str], str]:
    """Find the cameras they named, how, and the words that are left."""
    tokens = _tokens(text)
    spans: dict[Camera, tuple[int, int]] = {}
    for names in (lambda c: (c.name, *c.aliases), lambda c: (c.area or "",)):
        taken = set(spans.values())
        for camera in home.cameras:
            for name in names(camera):
                for span in _spans(tokens, name):
                    # The camera called "Garage" beats another one in the garage.
                    if camera not in spans and span not in taken:
                        spans[camera] = span
    spans = {
        camera: (first, last)
        for camera, (first, last) in sorted(spans.items(), key=lambda one: one[1])
        # "The side garage" isn't also the "Garage".
        if not any(
            a <= first and last <= b and (a, b) != (first, last)
            for a, b in spans.values()
        )
    }
    said = {
        camera: text[tokens[first][1] : tokens[last - 1][2]]
        for camera, (first, last) in spans.items()
    }
    covered = {at for span in spans.values() for at in range(*span)}
    left = [token for at, token in enumerate(tokens) if at not in covered]
    for word, *_ in left:
        if word in PLAIN | KIND_WORDS or len(word) < 4:
            continue
        # "The door" is every doorbell there is.
        for camera in home.cameras:
            if camera not in spans and word in _spelled(camera.name):
                said.setdefault(camera, "")
    known = {word for c in said if not said[c] for word in _spelled(c.name)}
    rest = " ".join(text[a:b] for word, a, b in left if word and word not in known)
    return said, rest


def _sensed_otherwise(hass: HomeAssistant, home: Home, cameras: list[Camera]) -> bool:
    """Whether only something else can tell if anyone is there: a motion sensor."""
    if any(PERSON in camera.reports for camera in cameras):
        return False
    entities = er.async_get(hass)
    rooms = {camera.area for camera in cameras} - {None}
    own = {camera.device_id for camera in cameras} - {None}
    for device in home.others:
        state = hass.states.get(device.entity_id) if device.area in rooms else None
        if state and state.attributes.get("device_class") in MEASURES["motion"]:
            entry = entities.async_get(device.entity_id)
            if not entry or entry.device_id not in own:
                return True
    return False


def read_look(hass: HomeAssistant, home: Home, text: str, now: datetime) -> Look | None:
    """Understand a question about cameras without the AI, if nothing is unclear."""
    if not home.cameras or RINGS.search(text):
        return None
    _, about = past_period(text, now)
    said, rest = named(home, about)
    if set(words(rest)) - PLAIN - KIND_WORDS:
        return None
    kind, of_camera = kind_in(rest), CAMERA.search(about)
    if COMMANDS.search(about) and not of_camera:
        return None
    if said:
        if kind == PERSON and not of_camera:
            if _sensed_otherwise(hass, home, list(said)):
                return None
        looks = kind or of_camera or SHOWS.search(about)
        return Look(tuple(said), kind, said) if looks else None
    if home.rooms_in(about) or not (of_camera or (kind and COMES.search(about))):
        return None
    return Look(tuple(home.cameras), kind, everywhere=True)


def look_for(home: Home, text: str, kind: str) -> Look:
    """Return the cameras they named, or else every camera."""
    said, _ = named(home, text)
    if said:
        return Look(tuple(said), kind, said)
    return Look(tuple(home.cameras), kind, everywhere=True)


def chosen(home: Home, text: str, action: dict[str, Any]) -> Look | None:
    """Return what the AI made of it, or nothing if no camera watches that place."""
    names = action["cameras"]
    about = "" if action["about"] == LIVE else action["about"]
    look = look_for(home, text, about)
    # The AI often says that no camera watches a place that one is named after.
    if look.said or EVERY_CAMERA in names:
        return look
    cameras = [camera for camera in home.cameras if camera.name in names]
    calls = dict.fromkeys(cameras, "")
    return Look(tuple(cameras), about, calls) if cameras else None


class Watcher:
    """Answers one question about cameras."""

    def __init__(
        self,
        hass: HomeAssistant,
        home: Home,
        look: Look,
        text: str,
        period: Period | None = None,
    ) -> None:
        """Keep the question, and when it is about."""
        self.hass, self.home, self.look, self.text = hass, home, look, text
        self.now = dt_util.now()
        said, self.about = past_period(text, self.now)
        self.period = period or said
        self.past = bool(
            self.period or WAS.search(self.about) or HOW_OFTEN.search(self.about)
        )
        # "What happened in the backyard last night" is about people first.
        self.kind = look.kind or (PERSON if self.past else "")
        self.form = KINDS.get(self.kind)
        self.if_so = bool(IF_SO.search(text))

    async def async_answer(self) -> str:
        """Say what they want to know, and keep what an app can show."""
        cameras = list(self.look.cameras)
        if not self.form:
            self._show(cameras)
            if self.look.everywhere:
                return "Here are your cameras." if len(cameras) > 1 else "Here it is."
            names = [self._shown_as(camera) for camera in cameras]
            return f"{'Here are' if len(names) > 1 else "Here's"} {join(names)}."
        reporting = [camera for camera in cameras if self.kind in camera.reports]
        silent = [camera for camera in cameras if camera not in reporting]
        if not reporting:
            return self._say_silent(silent)
        if not self.past:
            said = self._say_now(reporting)
        elif not self.period or LAST.search(self.about):
            said = await self._async_last(reporting)
        else:
            said = await self._async_past(reporting, self.period)
        if silent and not self.look.everywhere:
            said = f"{said} {self._say_silent(silent)}"
        return said

    def _show(self, cameras: list[Camera]) -> None:
        states = (self.hass.states.get(camera.entity_id) for camera in cameras)
        self.home.show(state for state in states if state)

    def _called(self, camera: Camera) -> str:
        """Return "the front door" as they said it, or else its name."""
        phrase = self.look.said.get(camera)
        if not phrase or list(self.look.said.values()).count(phrase) > 1:
            return camera.name
        before = re.search(
            rf"\b(my|our|your)\s+{re.escape(phrase)}", self.text, re.IGNORECASE
        )
        return f"{OWNER[before[1].lower()] if before else 'the'} {phrase}"

    def _shown_as(self, camera: Camera) -> str:
        """Return "the garage camera" if they said it that way."""
        called = self._called(camera)
        after = re.search(rf"{re.escape(called)}\s+(\w+)", self.text, re.IGNORECASE)
        return self._camera(camera) if after and CAMERA.match(after[1]) else called

    def _camera(self, camera: Camera) -> str:
        """Return "the front door camera", or "the Front Doorbell"."""
        called = self._called(camera)
        the = called if called != camera.name else f"the {called}"
        own = {*words(CAMERA_WORDS), "doorbell"}
        return the if own & set(words(the)) else f"{the} camera"

    def _place(self, camera: Camera) -> str:
        """Return "at the front door" the way they said it, or nothing."""
        called = self._called(camera)
        if called == camera.name:
            return ""
        phrase = re.escape(self.look.said[camera])
        before = re.search(rf"\b(\w+)\s+(?:(?:the|my|our)\s+)?{phrase}", self.text)
        return f"{PLACED.get(before[1].lower() if before else '', 'at')} {called}"

    def _say_silent(self, cameras: list[Camera]) -> str:
        """Say why there's nothing to say about these."""
        many = self.form.many
        if self.look.everywhere:
            if any(self.kind in camera.withheld for camera in cameras):
                return f"No camera's {self.kind} sensor is exposed to Assist in Home Assistant."
            return f"None of your cameras report {many}."
        self._show(cameras)
        parts = []
        for camera in cameras:
            name = self._camera(camera)
            name = name[:1].upper() + name[1:]
            if self.kind in camera.withheld:
                parts.append(
                    f"{name}'s {self.kind} sensor isn't exposed to Assist in Home Assistant."
                )
            else:
                parts.append(f"{name} doesn't report {many}.")
        return " ".join(parts)

    def _sensors(self, camera: Camera) -> list[State]:
        found = map(self.hass.states.get, camera.reports[self.kind])
        return [state for state in found if state]

    def _say_now(self, cameras: list[Camera]) -> str:
        ways = {c: [is_on(state) for state in self._sensors(c)] for c in cameras}
        on = [camera for camera in cameras if True in ways[camera]]
        known = [camera for camera in cameras if set(ways[camera]) - {None}]
        if not self.look.everywhere or on:
            self._show(on or cameras)
        if not known:
            if len(cameras) > 1:
                return "The cameras aren't responding."
            name = self._camera(cameras[0])
            return f"{name[:1].upper()}{name[1:]} isn't responding."
        lead = "Yes, " if self.if_so and self._is_exact else ""
        if len(on) == 1 and len(cameras) == 1:
            there = "someone's" if self.kind == PERSON else f"there's {self.form.some}"
            said = f"{lead}{there} there now."
        elif on:
            names = [camera.name for camera in on]
            sees = "sees" if len(on) == 1 else "see"
            said = f"{lead}{join(names)} {sees} {self.form.some} now."
        else:
            lead = "No, " if self.if_so else ""
            # A camera can miss what isn't moving, so this is only what it sees.
            one = len(cameras) == 1
            name = self._camera(cameras[0]) if one else "the cameras"
            verb = "doesn't" if one else "don't"
            said = f"{lead}{name} {verb} see {self.form.seen} now."
        return said[:1].upper() + said[1:]

    @property
    def _is_exact(self) -> bool:
        """Whether the sensor can tell: any car, but not "a truck" or "who"."""
        return not set(words(self.text)) & self.form.some_of

    async def _async_last(self, cameras: list[Camera]) -> str:
        """Say when it last saw one, and draw the day of it."""
        asks_last = LAST.search(self.about) or WHEN.search(self.about)
        if self.period:
            found = await self._async_read(cameras, self.period)
            if isinstance(found, str):
                return found
            seen = {camera: times for camera, times, _ in found if times}
            if not seen:
                return self._say_none(cameras, self.period)
            latest = max(seen, key=lambda camera: seen[camera][-1].start)
            when = seen[latest][-1].start
        else:
            if not asks_last:
                today = day_of(self.now, self.now)
                found = await self._async_read(cameras, today)
                if isinstance(found, str):
                    return found
                if any(times for _, times, _ in found):
                    self.period = today
                    return self._say_found(found, today)
            entities = er.async_get(self.hass)
            changes: list[tuple[Camera, Change]] = []
            for camera in cameras:
                for state in self._sensors(camera):
                    entry = entities.async_get(state.entity_id)
                    added = entry.created_at if entry else None
                    change = await async_read(
                        self.hass, look_up, state.entity_id, state, True, added
                    )
                    if isinstance(change, str):
                        return change
                    changes.append((camera, change))
            happened = [one for one in changes if one[1].when]
            if not happened:
                span = say_span(max(change.known_since for _, change in changes))
                since = f"in the last {span}" if span else "that I can see"
                return self._say_none(cameras, replace(self._today, said=since))
            latest, change = max(happened, key=lambda one: one[1].when)
            when = change.when
        day = day_of(dt_util.as_local(when), self.now)
        read = await self._async_read([latest], day)
        if not isinstance(read, str):
            self._draw(latest, day, read[0][1])
        self._show([latest])
        said = say_when(when)
        if not asks_last:
            return f"Not today. The last time was {said}."
        if len(cameras) > 1:
            return f"{latest.name}, {said}."
        return f"{said[:1].upper()}{said[1:]}."

    @property
    def _today(self) -> Period:
        return day_of(self.now, self.now)

    async def _async_read(
        self, cameras: list[Camera], period: Period
    ) -> list[tuple[Camera, list[Time], datetime]] | str:
        """Read each time that these saw one, and from when on that is known."""
        found = []
        for camera in cameras:
            every: list[Time] = []
            sinces = []
            for state in self._sensors(camera):
                read = await async_read_times(self.hass, state, True, period)
                if isinstance(read, str):
                    return read
                every += read[0]
                sinces.append(read[1])
            found.append((camera, together(every), max(sinces, default=period.end)))
        return found

    def _draw(self, camera: Camera, period: Period, times: list[Time]) -> None:
        state = self._sensors(camera)[0]
        self.home.history.append(
            {
                **draw_times(state, SEEN, True, period, times),
                "camera": camera.entity_id,
                "sees": self.kind,
            }
        )

    async def _async_past(self, cameras: list[Camera], period: Period) -> str:
        period = around(period, self.now)
        found = await self._async_read(cameras, period)
        return found if isinstance(found, str) else self._say_found(found, period)

    def _say_found(
        self, found: list[tuple[Camera, list[Time], datetime]], period: Period
    ) -> str:
        cameras = [camera for camera, *_ in found]
        since = min(since for *_, since in found)
        cut = say_cut_off(period, since)
        seen = [(camera, times) for camera, times, _ in found if times]
        if since >= period.end and not seen:
            self._show(cameras[:MOST_SHOWN])
            return cut
        if not seen:
            for camera in cameras if not self.look.everywhere else ():
                self._draw(camera, period, [])
            said = self._say_none(cameras, period)
            return " ".join(filter(None, (said, cut)))
        self._show([camera for camera, _ in seen])
        for camera, times in seen[:MOST_SHOWN]:
            self._draw(camera, period, times)
        if len(cameras) == 1:
            said = self._say_one(seen[0][1], period)
        else:
            parts = [
                f"{camera.name} saw {self.form.some} {self._say_each(times, period)}"
                for camera, times in sorted(seen, key=lambda one: -len(one[1]))
            ]
            said = f"{join(parts)}."
        return " ".join(filter(None, (said[:1].upper() + said[1:], cut)))

    def _say_each(self, times: list[Time], period: Period) -> str:
        if len(times) == 1:
            return at_moment(times[0].start, period, self.now)
        return say_often(len(times))

    def _say_one(self, times: list[Time], period: Period) -> str:
        """Say how often one camera saw it, and when."""
        last = at_moment(times[-1].start, period, self.now)
        often = say_often(len(times))
        if HOW_OFTEN.search(self.about) and self._is_exact:
            return f"{say_count(times, period, self.now, '')}."
        if HOW_LONG.search(self.about):
            total = say_length(sum((time.length for time in times), timedelta()))
            return f"For {total}{f', {often}' if len(times) > 1 else ''}."
        if WHEN.search(self.about):
            if len(times) > 4:
                first = at_moment(times[0].start, period, self.now)
                return f"{often}, first {first} and last {last}."
            moments = [at_moment(time.start, period, self.now) for time in times]
            return f"{join_moments(moments)}."
        lead = "Yes" if self.if_so and self._is_exact else self.form.some
        if times[-1].ongoing:
            now = "someone's" if self.kind == PERSON else f"there's {self.form.some}"
            before = f"{often}, and " if len(times) > 1 else ""
            return f"{lead}, {before}{now} there now."
        return f"{lead}, {f'{often}, last ' if len(times) > 1 else ''}{last}."

    def _say_none(self, cameras: list[Camera], period: Period) -> str:
        if not self.look.everywhere:
            self._show(cameras[:MOST_SHOWN])
        if HOW_OFTEN.search(self.about):
            return f"Not once {period.said}."
        lead = "No, " if self.if_so else ""
        said = next(
            (
                f"no {word}"
                for word in words(self.text)
                if word in self.form.any_of | self.form.some_of and self.kind != PERSON
            ),
            self.form.none,
        )
        place = self._place(cameras[0]) if len(cameras) == 1 else ""
        if place:
            said = f"{lead}{said} was {place} {period.said}."
        else:
            one = len(cameras) == 1
            name = self._camera(cameras[0]) if one else "the cameras"
            said = f"{lead}{name} didn't see {self.form.seen} {period.said}."
        return said[:1].upper() + said[1:]


def around(period: Period, now: datetime) -> Period:
    """Return the time around a moment, if they asked about one."""
    if not period.at:
        return period
    start, end = period.at - ABOUT_THEN, period.at + ABOUT_THEN
    return Period(start, min(end, now), f"around {say_clock(period.at)}", period.label)


def together(times: list[Time]) -> list[Time]:
    """Join times that overlap, as a car and a truck are both a vehicle."""
    joined: list[Time] = []
    for time in sorted(times, key=lambda time: time.start):
        if joined and time.start <= joined[-1].end:
            before = joined[-1]
            joined[-1] = replace(
                before,
                end=max(before.end, time.end),
                ongoing=before.ongoing or time.ongoing,
            )
        else:
            joined.append(time)
    return joined
