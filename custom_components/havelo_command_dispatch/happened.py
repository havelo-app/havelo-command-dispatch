"""What happened at home: while everyone was out, last night, or on a whole day."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.const import ATTR_ENTITY_ID, STATE_HOME
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.group import get_group_entities
from homeassistant.util import dt as dt_util

from .cameras import PERSON, VEHICLE, Camera, Look
from .forms import OVERNIGHT, WHILE_AWAY
from .home import ALARMS, COMMON, DOORS, GENERIC, OPENINGS, Home, words
from .looking_back import at_moment, draw_times, say_cut_off, say_did, say_often
from .others import join
from .over_time import DEAD, IS_OVER, Time, Watched, async_read, look_up_every
from .past import NOT_KEPT, SWITCHED, Verb, is_on, say_name, verbs_of
from .periods import (
    DAWN,
    Period,
    around,
    is_unread,
    on_day,
    past_period,
    say_date,
    say_length,
)
from .watching import (
    CAMERA_WORDS,
    IF_SO,
    KINDS,
    SEEN,
    Watcher,
    named,
    together,
)

# Only a shortcut past the AI, which finds the other ways to ask.
HAPPENED = re.compile(
    r"\b(happen\w*|miss(ed)?|(going|went|gone) on|(catch|caught|fill) (me|us) (up|in)"
    r"|recap|rundown|summary|eventful)\b",
    re.IGNORECASE,
)
# "What's going on" is about now, and "what's going on this weekend" about plans.
IS_PAST = re.compile(
    r"\b(happened|miss(ed)?|went|gone|did|was|were|been|(catch|caught|fill) (me|us) (up|in)"
    r"|recap|rundown|summary)\b",
    re.IGNORECASE,
)
# What else can be said without changing the question.
PLAIN = set(
    words(
        "a an the is was were did do does has have had been be there any anything something"
        " everything what which i we me us my our you your can could would will please tell"
        " give let know about all of in at on up for with and or so just while here around by"
        " to house home place inside else interesting unusual important exciting eventful"
        " much happen happened miss missed go going went gone catch caught fill recap rundown"
        " summary quick far it that s re"
    )
)
AWAY = re.compile(
    r"\b(?:while|when|since|after|(?:(?:during|in) )?the time(?: that)?)"
    r" (?:(?P<who>i|we|everyone|everybody)"
    r"(?:['’](?:ve|re|m|d|s))? (?:\w+ ){0,2}?"
    r"(?:out|away|gone|left|(?:not|\w+n['’]?t) (?:home|here|in)|on (?:vacation|holiday)"
    r"|at (?:work|school|(?:the|a|my|our|his|her|their) \w+(?:['’]s)?))\b"
    r"(?: (?:for|to) (?:work|school|the \w+))?"
    r"|(?:nobody|no one|the house) was (?:home|here|in|around|empty)\b)",
    re.IGNORECASE,
)
ASLEEP = re.compile(
    r"\b(?:while|when|since|after) (?:i|we|everyone|everybody)(?:['’]re)? (?:\w+ ){0,2}?"
    r"(?:asleep|sleeping|slept|in bed|went to (?:bed|sleep))\b",
    re.IGNORECASE,
)
type Part = tuple[datetime, datetime]
MINE = re.compile(r"\b(i|me|my)\b", re.IGNORECASE)
OURS = re.compile(r"\b(we|us|our|everyone|everybody|nobody|no one)\b", re.IGNORECASE)
OUT = "while you were out"
# A phone that is home for a moment, or away for one, says nothing.
MOMENT = timedelta(minutes=5)
LOOK_BACK = timedelta(days=10)
EDGE = timedelta(seconds=30)
SET_OFF = (Verb("last went off", "", "has been going off"), Verb("", "", "is quiet"))
WENT_OUT = (Verb("last left", "", "has been away"), Verb("", "", "has been home"))
# These only make appliances and cars, whose doors aren't doors of the home.
NO_BUILDING = {
    *("home_connect", "miele", "lg_thinq", "electrolux", "midea", "whirlpool"),
    *("fumis", "huum", "saunum", "dremel_3d_printer"),
    *("renault", "skoda", "starline", "subaru", "volvo"),
    *("tesla_fleet", "teslemetry", "tessie"),
}
# And so SmartThings calls those of a refrigerator, a washer or an oven.
APPLIANCE_DOORS = {
    ("smartthings", key) for key in ("door", "freezer_door", "cooler_door")
}
NO_WATCH = (
    "I have nothing to tell that from. Expose your doors, locks or cameras to Assist in"
    " Home Assistant first."
)
UNSURE = "I'm not sure which day you mean."
# Cars that drive past all day say little.
MOST_VEHICLES = 5
MOST_SAID = 3
# "Came to the front door", "was on the patio" and "was in the yard".
COMES_TO = set(
    "door gate porch driveway entrance entry entryway doorstep doorway stoop mailbox".split()
)
ON_IT = set("patio deck balcony terrace roof street stairs step".split())
IN_IT = set(
    "yard backyard garage garden alley shed barn lawn pool hall hallway lobby foyer carport"
    " basement attic".split()
)
# Words that are no one's name, so they need no capital in a sentence.
SPOKEN = (
    COMMON
    | GENERIC
    | COMES_TO
    | ON_IT
    | IN_IT
    | set(
        "front side rear garage gate lock smoke leak water heater detector alarm co carbon"
        " monoxide gas opener sliding screen storm pantry closet washer sink toilet sump"
        " pump".split()
    )
)


@dataclass(frozen=True)
class Away:
    """The time that they were out."""

    # One's own trip, instead of when nobody was home.
    mine: bool
    # The day they named. Without one, it is the last time.
    day: Period | None = None
    # "Since we left on Sunday" doesn't end with Sunday.
    since: bool = False


@dataclass(frozen=True)
class Trip:
    """When they were out, and what to say about that."""

    # Nothing if they weren't, or if nobody knows.
    period: Period | None
    lead: str = ""
    cut: str = ""


@dataclass(frozen=True)
class Missed:
    """The time and the place that they want to know about."""

    period: Period | None
    away: Away | None = None
    rooms: tuple[str, ...] = ()
    cameras: tuple[Camera, ...] = ()
    # They named a day in a way that can't be read.
    unsure: bool = False

    @property
    def is_placed(self) -> bool:
        return bool(self.rooms or self.cameras)


@dataclass(frozen=True)
class Kept:
    """Something that keeps track: an opening, a lock, an alarm, a camera, a person."""

    what: str
    states: tuple[State, ...]
    camera: Camera | None = None
    sees: str = ""

    @property
    def state(self) -> State:
        return self.states[0]

    @property
    def kind(self) -> str:
        return str(self.state.attributes.get("device_class") or "")

    @property
    def verbs(self) -> tuple[Verb, Verb]:
        fixed = {"camera": SEEN, "alarm": SET_OFF, "person": WENT_OUT}
        return fixed.get(self.what) or verbs_of(self.state) or SWITCHED

    def is_so(self, state: State) -> bool | None:
        """Return whether it was open, unlocked, going off, seen or away."""
        if self.state.domain not in ("person", "alarm_control_panel"):
            return is_on(state)
        if state.state in DEAD:
            return None
        if self.what == "person":
            return state.state != STATE_HOME
        return state.state == "triggered"


@dataclass(frozen=True)
class Story:
    """What one of them went through in that time."""

    kept: Kept
    times: tuple[Time, ...]

    @property
    def last(self) -> Time:
        return self.times[-1]

    @property
    def is_still_so(self) -> bool:
        return self.kept.what in ("opening", "lock") and self.last.ongoing


def read_missed(home: Home, text: str, now: datetime) -> Missed | None:
    """Understand "what happened last night" without the AI, if nothing is unclear."""
    if not HAPPENED.search(text):
        return None
    missed, about = _read(home, text, now)
    over = missed.period and IS_OVER.search(text)
    if not (missed.away or over or IS_PAST.search(text)):
        return None
    if missed.unsure:
        return missed
    left = set(words(named(home, about)[1])) - PLAIN
    for room in missed.rooms:
        left -= _room_words(home, room)
    return None if left else missed


def without_trip(text: str, now: datetime) -> tuple[str, Away | None]:
    """Return a question without "while we were out", and when that was."""
    if not (found := AWAY.search(text)):
        return "", None
    about = _without(text, found)
    day, _ = past_period(about, now)
    mine = (found["who"] or "").lower() == "i"
    return about, Away(mine, day, bool(re.match("since|after", found[0], re.I)))


def guess_missed(home: Home, text: str, now: datetime, when: str) -> Missed:
    """Return what the AI made of it. The words themselves come first."""
    missed, _ = _read(home, text, now)
    if missed.away or missed.period:
        return missed
    if when == WHILE_AWAY:
        mine = MINE.search(text) and not OURS.search(text)
        return replace(missed, away=Away(bool(mine)))
    said = {OVERNIGHT: "last night", "this week": "past week"}.get(when, when)
    return replace(missed, period=past_period(said, now)[0])


def _read(home: Home, text: str, now: datetime) -> tuple[Missed, str]:
    about, away = without_trip(text, now)
    if away:
        period, about = past_period(about, now)
    elif found := ASLEEP.search(text):
        about, period = _without(text, found), past_period("last night", now)[0]
    else:
        period, about = past_period(text, now)
    cameras, rooms = tuple(named(home, about)[0]), home.rooms_in(about)
    # The room that a camera is in belongs to the same words.
    rooms = dict.fromkeys((*rooms, *(c.area for c in cameras if c.area)))
    return Missed(period, away, tuple(rooms), cameras, is_unread(about)), about


def _room_words(home: Home, room: str) -> set[str]:
    """Return what a room is called, also if it only has a camera."""
    return home.room_words(room) if room in home.rooms else set(words(room))


def _without(text: str, found: re.Match[str]) -> str:
    return " ".join(f"{text[: found.start()]} {text[found.end() :]}".split())


def _is_of_machine(
    hass: HomeAssistant, entities: er.EntityRegistry, entry: er.RegistryEntry
) -> bool:
    """Whether this belongs to an appliance or a car."""
    if entry.platform in NO_BUILDING:
        return True
    if (entry.platform, entry.translation_key) in APPLIANCE_DOORS:
        return True
    # A car that another integration reports has its position too.
    return any(
        state.attributes.get("source_type") == "gps"
        for other in er.async_entries_for_device(entities, entry.device_id or "")
        if other.domain == "device_tracker"
        and (state := hass.states.get(other.entity_id))
    )


def _what_is(state: State) -> str:
    kind = state.attributes.get("device_class")
    if state.domain in ("lock", "alarm_control_panel"):
        return "lock" if state.domain == "lock" else "alarm"
    if state.domain == "cover":
        return "opening" if kind in DOORS else ""
    return "alarm" if kind in ALARMS else "opening" if kind in OPENINGS else ""


def read_people(hass: HomeAssistant) -> list[Kept]:
    return [
        Kept("person", (state,))
        for state in hass.states.async_all("person")
        if async_should_expose(hass, "conversation", state.entity_id)
    ]


def read_kept(hass: HomeAssistant, home: Home, missed: Missed) -> list[Kept]:
    """Find what keeps track, by what each device is and never by its name."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    areas, groups = ar.async_get(hass), get_group_entities(hass)
    found: list[tuple[Kept, str | None]] = []
    for state in hass.states.async_all(
        ("binary_sensor", "cover", "lock", "alarm_control_panel")
    ):
        if not (what := _what_is(state)):
            continue
        if not async_should_expose(hass, "conversation", state.entity_id):
            continue
        if state.entity_id in groups or ATTR_ENTITY_ID in state.attributes:
            continue
        entry = entities.async_get(state.entity_id)
        owner = devices.async_get(entry.device_id or "") if entry else None
        if entry and entry.entity_category:
            continue
        if entry and what != "alarm" and _is_of_machine(hass, entities, entry):
            continue
        if missed.is_placed:
            area_id = (entry and entry.area_id) or (owner and owner.area_id)
            area = areas.async_get_area(area_id) if area_id else None
            if not area or area.name not in missed.rooms:
                continue
        found.append((Kept(what, (state,)), owner.id if owner else None))
    # The sensor of a garage door opener says the same as its door.
    movers = {owner for one, owner in found if one.state.domain == "cover"} - {None}
    kept = [
        one
        for one, owner in found
        if owner not in movers
        or one.what != "opening"
        or one.state.domain != "binary_sensor"
    ]
    for camera in home.cameras:
        if missed.is_placed and camera not in missed.cameras:
            if camera.area not in missed.rooms:
                continue
        for sees in (PERSON, VEHICLE):
            states = map(hass.states.get, camera.reports.get(sees, ()))
            if sensors := tuple(state for state in states if state):
                kept.append(Kept("camera", sensors, camera, sees))
    return kept if missed.is_placed else kept + read_people(hass)


def _recorded(hass: HomeAssistant, kept: list[Kept]) -> list[Kept]:
    """Leave out what Home Assistant is told not to keep a history of."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance  # noqa: PLC0415

    keeps = get_instance(hass).entity_filter
    if not keeps:
        return kept
    return [one for one in kept if all(keeps(s.entity_id) for s in one.states)]


async def _async_times(
    hass: HomeAssistant, kept: list[Kept], period: Period
) -> tuple[dict[str, list[Time]], datetime] | str:
    entities, asked = er.async_get(hass), []
    for one in kept:
        for state in one.states:
            entry = entities.async_get(state.entity_id)
            added = entry.created_at if entry else None
            asked.append(Watched(state, one.is_so, added))
    first = asked[0].state.entity_id
    return await async_read(hass, look_up_every, first, asked, period)


def _bridged(times: list[Time]) -> list[Time]:
    """Join times with only a moment in between."""
    joined: list[Time] = []
    for time in times:
        if joined and time.start - joined[-1].end < MOMENT:
            joined[-1] = replace(joined[-1], end=time.end, ongoing=time.ongoing)
        else:
            joined.append(time)
    return joined


def find_trips(away: list[list[Time]]) -> list[Part]:
    """Find every time that all of them were away at once."""
    first, *others = map(_bridged, away)
    alone = [(time.start, time.end) for time in first]
    for times in others:
        alone = [
            (max(start, time.start), min(end, time.end))
            for start, end in alone
            for time in times
            if max(start, time.start) < min(end, time.end)
        ]
    return sorted(trip for trip in alone if trip[1] - trip[0] >= MOMENT)


def trips_on(trips: list[Part], away: Away, now: datetime) -> list[Part]:
    """Return when they were out on the day that they named."""
    day = away.day
    if now.hour < DAWN and day.start == dt_util.start_of_local_day(now):
        # Who is still up at 1 AM calls it today.
        day = replace(day, start=day.start - timedelta(days=1))
    # An evening out belongs to its own day, also after midnight.
    late = timedelta(hours=DAWN)
    first = day.start + (late if _is_midnight(day.start) else timedelta())
    last = min(day.end + (late if _is_midnight(day.end) else timedelta()), now)
    parts = []
    for start, end in trips:
        if start <= day.start and end >= day.end and not away.since:
            parts.append((day.start, day.end))
        elif end > first and start < last:
            until = end if away.since and start >= day.start else min(end, last)
            parts.append((max(start, day.start), until))
    return parts


def _is_midnight(when: datetime) -> bool:
    return not (when.hour or when.minute)


def _say_trip(start: datetime, end: datetime, now: datetime) -> str:
    """Say which day a trip was on, or from which day to which."""
    if end - start < timedelta(days=1):
        return on_day(start, now)
    return f"from {say_date(start, now)} to {say_date(end, now)}"


async def async_find_trip(hass: HomeAssistant, home: Home, away: Away) -> Trip:
    """Return when they were out: the last time, or on the day that they named.

    That is when nobody was home, or for one person who asks when they weren't.
    """
    now, day = dt_util.now(), away.day
    named_day = re.sub(r"^(on|in|over) ", "", day.said) if day else "today"
    cannot_tell = Trip(None, f"I can't tell when you were out, so this is {named_day}.")
    # Without a phone or another tracker, nobody knows where someone is.
    people = [
        one for one in _recorded(hass, read_people(hass)) if one.state.state not in DEAD
    ]
    own = [
        one
        for one in people
        if home.asker and one.state.attributes.get("user_id") == home.asker
    ]
    is_own = bool(away.mine and own)
    if not (people := own if is_own else people):
        return cannot_tell
    since = now - LOOK_BACK
    whole = Period(min(since, day.start - LOOK_BACK / 10) if day else since, now, "")
    read = await _async_times(hass, people, whole)
    if isinstance(read, str):
        return cannot_tell
    times, since = read
    trips = [
        (dt_util.as_local(start), dt_util.as_local(end))
        for start, end in find_trips([times[one.state.entity_id] for one in people])
    ]
    if day and since >= dt_util.as_utc(day.end):
        # What it says about that day is how far back it can see.
        return Trip(None)
    if day and not (parts := trips_on(trips, away, now)):
        if is_own:
            return Trip(None, f"You weren't out {day.said}.")
        return Trip(None, f"Someone was home the whole time {day.said}.")
    if not day and not (parts := trips[-1:]):
        return cannot_tell
    start, end = parts[0][0], parts[-1][1]
    lead, said, label = "", OUT, OUT
    if day and not away.since and day.said not in ("today", "then"):
        said = label = f"{OUT} {day.said}"
    elif end.date() < now.date():
        when = _say_trip(start, end, now)
        lead = "" if day else f"You were last out {when}."
        # An app says the days of a longer one with its hours.
        label = f"{OUT} {when}" if end - start < timedelta(days=1) else OUT
    cut = say_cut_off(whole, since) if start <= dt_util.as_local(since) else ""
    period = Period(start, end, said, _capital(label), parts=tuple(parts))
    return Trip(period, lead, cut)


class Teller:
    """Tells what happened, and keeps what an app needs to draw it."""

    def __init__(
        self, hass: HomeAssistant, home: Home, missed: Missed, text: str
    ) -> None:
        """Keep the question."""
        self.hass, self.home, self.missed, self.text = hass, home, missed, text
        self.now = dt_util.now()

    async def async_answer(self) -> str:
        """Say the few things that matter most."""
        if self.missed.unsure:
            return UNSURE
        found = read_kept(self.hass, self.home, self.missed)
        kept = _recorded(self.hass, found)
        if found and not kept:
            return NOT_KEPT
        if not kept and (cameras := self.missed.cameras):
            # It says why these can't tell.
            look = Look(cameras, PERSON, dict.fromkeys(cameras, ""))
            return await Watcher(self.hass, self.home, look, self.text).async_answer()
        if all(one.what == "person" for one in kept):
            if not self.missed.rooms:
                return NO_WATCH
            place = join([room.lower() for room in self.missed.rooms])
            return (
                f"No door, lock, alarm or camera in the {place} is exposed to Assist."
            )
        lead, cut, period = "", "", self.missed.period
        if away := self.missed.away:
            trip = await async_find_trip(self.hass, self.home, away)
            period, lead, cut = trip.period or period, trip.lead, trip.cut
        if not period:
            # At 1 AM hardly anything has happened today.
            late = self.now.hour < DAWN and not lead
            period, _ = past_period("past 24 hours" if late else "today", self.now)
        period = around(period, self.now)
        read = await _async_times(self.hass, kept, period)
        if isinstance(read, str):
            return read
        times, since = read
        cut = cut or say_cut_off(period, since)
        if since >= period.end:
            return cut
        people = [one for one in kept if one.what == "person"]
        span = period
        if people and period.parts:
            # With the moments that the last one left and the first came home.
            parts = tuple(
                (start - EDGE, min(end + EDGE, self.now)) for start, end in period.parts
            )
            span = Period(parts[0][0], parts[-1][1], period.said, parts=parts)
            edges = await _async_times(self.hass, people, span)
            times |= {} if isinstance(edges, str) else edges[0]
        stories = [
            Story(one, tuple(own))
            for one in kept
            if (own := self._times_of(one, times, span))
        ]
        stories = self._without_traffic(stories)
        stories.sort(key=self._rank)
        quiet = [
            one
            for one in kept
            if not any(times[state.entity_id] for state in one.states)
            and one.state.state not in DEAD
        ]
        self._draw(stories, quiet, period, span)
        said = self._say(stories, kept, period, bool(lead))
        return " ".join(filter(None, (lead, said, cut)))

    def _rank(self, story: Story) -> tuple[int, int, float]:
        """Sort by how much it matters, then the rare before the usual."""
        kept, count = story.kept, len(story.times)
        order = {"alarm": 0, "person": 5, "lock": 7}.get(kept.what, 4)
        if kept.camera:
            # Cars drive past a home all day, but not into its garage.
            passes = kept.sees == VEHICLE and not self.missed.is_placed
            order, count = (8 if passes else 2), -count
        elif story.is_still_so:
            order = 1
        elif kept.kind in ("garage", "garage_door", "gate"):
            order = 3
        elif kept.kind == "window":
            order = 6
        return order, count, -story.last.start.timestamp()

    def _times_of(
        self, one: Kept, times: dict[str, list[Time]], span: Period
    ) -> list[Time]:
        own = together([t for state in one.states for t in times[state.entity_id]])
        if one.what == "alarm":
            return own
        if one.what == "person":
            # Who was away all along didn't come or go.
            return [t for t in _bridged(own) if not t.before or not _goes_on(t, span)]
        # What was open for days didn't happen now.
        return [time for time in own if not time.before]

    def _without_traffic(self, stories: list[Story]) -> list[Story]:
        """Leave out a street full of cars, unless there is nothing else."""
        cars = [s for s in stories if s.kept.sees == VEHICLE]
        few = sum(len(story.times) for story in cars) <= MOST_VEHICLES
        if few or self.missed.is_placed or len(cars) == len(stories):
            return stories
        return [story for story in stories if story not in cars]

    def _say(
        self, stories: list[Story], kept: list[Kept], period: Period, is_led: bool
    ) -> str:
        said = self._say_alarms([s for s in stories if s.kept.what == "alarm"], period)
        still: dict[str, list[str]] = {}
        for story in stories:
            if story.is_still_so:
                way = story.kept.verbs[0].way
                still.setdefault(way, []).append(self._name(story.kept.state))
        for way, names in still.items():
            verb = "is" if len(names) == 1 else "are"
            said.append(f"{_capital(join(names))} {verb} still {way}.")
        if clauses := self._clauses(stories, period)[: max(MOST_SAID - len(said), 1)]:
            *most, last = clauses
            both = f"{', '.join(most)}, and {last}" if most else last
            said.append(f"{_capital(both)}.")
        return " ".join(said) or self._say_nothing(kept, period, is_led)

    def _name(self, state: State) -> str:
        """Return "the back door" for the "Back Door"."""
        name = say_name(self.home, state)
        if len(self.missed.rooms) == 1:
            # In an answer about the garage, its "Garage Door" is the door.
            place = _room_words(self.home, self.missed.rooms[0])
            rest = [word for word in name.split() if not set(words(word)) <= place]
            name = " ".join(rest) or name
        rooms = {word for room in self.home.rooms for word in words(room)}
        spoken = " ".join(
            word.lower() if set(words(word)) <= SPOKEN | rooms else word
            for word in name.split()
        )
        return name if re.match(r"\w+['’]s?\b", name) else f"the {spoken}"

    def _when(self, times: Iterable[Time], period: Period) -> str:
        began = list(times)
        if len(began) > 1:
            return say_often(len(began))
        return at_moment(began[0].start, period, self.now)

    def _say_alarms(self, stories: list[Story], period: Period) -> list[str]:
        if len(stories) > 2:
            first = min(stories, key=lambda story: story.times[0].start)
            when = at_moment(first.times[0].start, period, self.now)
            name = self._name(first.kept.state)
            return [f"{len(stories)} alarms went off, first {name} {when}."]
        said = []
        for story in stories:
            name, verb = _capital(self._name(story.kept.state)), story.kept.verbs[0]
            long, once = say_length(story.last.length), len(story.times) == 1
            if story.last.ongoing:
                lasts = "" if story.last.before else f", for {long} now"
                said.append(f"{name} is going off{lasts}.")
            elif once and story.last.before:
                said.append(f"{name} was going off until {_clock(story.last.end)}.")
            else:
                lasted = f", for {long}" if once else ""
                when = self._when(story.times, period)
                said.append(f"{name} {say_did(verb)} {when}{lasted}.")
        return said

    def _clauses(self, stories: list[Story], period: Period) -> list[str]:
        """Return the rest, the most important first."""

        def seen(sees: str) -> list[Story]:
            return [s for s in stories if s.kept.camera and s.kept.sees == sees]

        moved = [
            s
            for s in stories
            if s.kept.what in ("opening", "lock")
            if not s.is_still_so
        ]
        clauses, vehicles = self._visits(seen(PERSON), period), seen(VEHICLE)
        if self.missed.is_placed:
            clauses += self._visits(vehicles, period)
        clauses += [self._opened(s) for s in moved if s.kept.what == "opening"]
        # That they left and came back is why they ask.
        if not period.parts:
            clauses += self._comings([s for s in stories if s.kept.what == "person"])
        clauses += [
            f"{self._name(s.kept.state)} was unlocked {self._when(s.times, period)}"
            for s in moved
            if s.kept.what == "lock"
        ]
        if not self.missed.is_placed:
            clauses += self._visits(vehicles, period)
        return clauses

    def _opened(self, story: Story) -> str:
        name = self._name(story.kept.state)
        if len(story.times) == 1 and story.last.length >= timedelta(minutes=3):
            return f"{name} was open for {say_length(story.last.length)}"
        return f"{name} opened {say_often(len(story.times))}"

    def _visits(self, stories: list[Story], period: Period) -> list[str]:
        """Say what the cameras saw. They count visits, and not how many people."""
        if not stories:
            return []
        some = KINDS[stories[0].kept.sees].some
        if len(stories) > 2:
            total, most = sum(len(s.times) for s in stories), stories[0]
            _, place = self._place(most.kept.camera)
            mostly = place and len(most.times) * 2 > total
            where = f", mostly {place}" if mostly else ""
            return [f"{len(stories)} cameras saw {some}, {total} times in all{where}"]
        parts, came = [], []
        for story in stories:
            when = self._when(story.times, period)
            comes, _ = self._place(story.kept.camera)
            if comes:
                came.append(f"{comes} {when}")
            else:
                own = self.missed.is_placed and len(stories) == 1
                name = "camera" if own else story.kept.camera.name
                parts.append(f"the {name} saw {some} {when}")
        return ([f"{some} {' and '.join(came)}"] if came else []) + parts

    def _place(self, camera: Camera) -> tuple[str, str]:
        """Return "came to the front door" and "at the front door" for its doorbell.

        Empty when its name isn't that of a place, like "G4 Instant".
        """
        if self.missed.is_placed:
            return "", ""
        own = [
            "door" if word == "doorbell" else word
            for word in re.findall(r"[\w'’]+", camera.name.lower())
            if word not in CAMERA_WORDS.split()
        ]
        place, area = " ".join(own), (camera.area or "").lower()
        last = own[-1] if own else ""
        known = set(words(place)) <= SPOKEN | set(words(area))
        if not known or not (last in COMES_TO | ON_IT | IN_IT or place == area):
            return "", ""
        where = place if re.match(r"\w+['’]", place) else f"the {place}"
        if last in COMES_TO:
            return f"came to {where}", f"at {where}"
        where = f"{'on' if last in ON_IT else 'in'} {where}"
        return f"was {where}", where

    def _comings(self, stories: list[Story]) -> list[str]:
        """Say who left and who came home."""
        ways: dict[str, list[str]] = {}
        for story in stories:
            time, name = story.last, story.kept.state.name
            if len(story.times) > 1:
                way = f"went out {say_often(len(story.times))}"
            elif time.before:
                way = "came home"
            elif time.ongoing:
                way = "left home"
            else:
                way = f"was out for {say_length(time.length)}"
            ways.setdefault(way, []).append(name)
        return [
            f"{join(names)} {way.replace('was ', 'were ') if len(names) > 1 else way}"
            for way, names in ways.items()
        ]

    def _say_nothing(self, kept: list[Kept], period: Period, is_led: bool) -> str:
        """Say what stayed quiet, but only of what was looked at."""
        parts = []
        if any(one.sees == PERSON for one in kept):
            parts.append(
                "nobody was there" if self.missed.is_placed else "nobody came by"
            )
        kinds = {one.kind == "window" for one in kept if one.what == "opening"}
        if kinds:
            names = {False: "door", True: "window"}
            parts.append(
                f"no {' or '.join(names[kind] for kind in sorted(kinds))} opened"
            )
        if any(one.what == "lock" for one in kept) and len(parts) < 2:
            parts.append("nothing was unlocked")
        if any(one.what == "alarm" for one in kept) and not parts:
            parts.append("no alarm went off")
        if not parts:
            parts.append("no vehicle came by")
        lead = "No, " if IF_SO.search(self.text) and not is_led else ""
        first, *more = parts[:2]
        when = "" if is_led or period.said in (OUT, "then") else f" {period.said}"
        return f"{_capital(f'{lead}{first}{when}')}{', and ' if more else ''}{''.join(more)}."

    def _draw(
        self, stories: list[Story], quiet: list[Kept], period: Period, span: Period
    ) -> None:
        """Keep what an app draws, in the order that it matters."""
        drawn = []
        for story in stories:
            one = story.kept
            entry = draw_times(one.state, one.verbs, True, period, list(story.times))
            if one.state.domain == "person":
                entry["states"] = ["not_home"]
                for time, own in zip(entry["times"], story.times, strict=True):
                    if _goes_on(own, span):
                        # They came home later than this.
                        time["after"] = True
            elif one.state.domain == "alarm_control_panel":
                entry["states"] = ["triggered"]
            if one.camera:
                entry |= {"camera": one.camera.entity_id, "sees": one.sees}
            drawn.append({**entry, "what": one.what})
            shown = self.hass.states.get(one.camera.entity_id) if one.camera else None
            self.home.show([shown or one.state])
        openings = [one for one in quiet if one.what == "opening"]
        windows = sum(one.kind == "window" for one in openings)
        counts = {
            "cameras": sum(one.sees == PERSON for one in quiet),
            "doors": len(openings) - windows,
            "windows": windows,
            "locks": sum(one.what == "lock" for one in quiet),
            "alarms": sum(one.what == "alarm" for one in quiet),
        }
        self.home.activity = {
            "start": dt_util.as_local(period.start).isoformat(),
            "end": dt_util.as_local(period.end).isoformat(),
            **({"label": period.label} if period.label else {}),
            "quiet": {name: count for name, count in counts.items() if count},
            "history": drawn,
        }


def _goes_on(time: Time, span: Period) -> bool:
    """Whether it was still so when the time that they ask about was over."""
    ends = [end for _, end in span.parts] or [span.end]
    return any(time.end == dt_util.as_utc(end) for end in ends)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _clock(when: datetime) -> str:
    return at_moment(when, Period(when, when, ""), when).removeprefix("at ")
