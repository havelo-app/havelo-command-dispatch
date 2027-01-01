"""Who is home, when people and cars were, and when they came and went."""

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .calendars import join_all
from .forms import is_question
from .home import COMMON, Home, words
from .looking_back import at_moment, draw_places, join_moments, say_cut_off, say_often
from .over_time import (
    DEAD,
    FIRST,
    HOW_LONG,
    HOW_OFTEN,
    LAST,
    WHEN,
    Time,
    async_read_stays,
    async_read_times,
)
from .periods import Period, around, past_period, say_clock, say_length
from .whereabouts import ASKED, WHERE, find_cars, how_far, say_not_exposed

# With who it is about and the day, these are all the words of such a question. Any
# other makes it about something else, like who left the door open.
SAID = (
    ASKED - set("outside garage driveway drive carport there check parked".split())
) | set(
    "isnt arent was were did didnt wasnt werent been being be stay stayed has hasnt had havent get"
    " got getting gotten come came leave left leaving arrive arrived arriving return"
    " returned go went when what time how long much often many minute hour who anyone"
    " anybody someone somebody nobody everyone everybody both first last latest recently"
    " until since around still ever all whole entire during again from to for i me not no"
    " exactly so far day night any one people person am".split()
)
OF_CAR = ASKED | SAID
WHO = re.compile(r"\bwho\b", re.IGNORECASE)
ANYONE = re.compile(r"\b(any|some)(one|body)\b|\bnobody\b", re.IGNORECASE)
EVERYONE = re.compile(r"\b(every(one|body)|we|us|both)\b", re.IGNORECASE)
ME = re.compile(r"\b(i|me)\b", re.IGNORECASE)
HOME_AGAIN = re.compile(r"\b(home|back|house|here)\b", re.IGNORECASE)
AWAY = re.compile(r"\b(leave|left|leaving|away|gone|out|go|went)\b", re.IGNORECASE)
MOVED = re.compile(
    r"\b(get|got|getting|gotten|come|came|arriv\w+|return\w*|leave|left|leaving|go|went)\b",
    re.IGNORECASE,
)
IT_WAS = re.compile(
    r"\b((was|were|did|has|have|had)(n['’]?t)?|got|came|went|left)\b", re.IGNORECASE
)
HAS_BEEN = re.compile(r"\b(has|have)\b.*\b(been|gone|left)\b", re.IGNORECASE)
NOT = re.compile(r"\b(not|(is|are)n['’]?t)\b", re.IGNORECASE)
# "Did Sam get home" is about now, when no day is named.
HAVE_MOVED = re.compile(
    r"\b(did|has|have)\b.*\b(leave|left|gone|go|get|got|gotten|come|came|arrived?"
    r"|returned?|made? it)\b",
    re.IGNORECASE,
)
LEFT = re.compile(r"\b(leave|left)\b", re.IGNORECASE)
COMES_BY = re.compile(r"\b(come|came|coming)\b", re.IGNORECASE)
EMPTY = re.compile(r"\b(house|home|place) (is )?empty\b", re.IGNORECASE)
YES_NO = ("Yes, ", "No, ")
MOST_SPANS = 4
LONG_TRIP = timedelta(hours=1)
PAST_WEEK = timedelta(days=7)


@dataclass(frozen=True)
class Tracked:
    """A person or a car, and how to speak of them."""

    name: str
    state: State

    @property
    def was(self) -> str:
        return "were" if self.name == "You" else "was"


@dataclass(frozen=True)
class Wanted:
    """A question about where they were."""

    about: str
    period: Period
    # A zone that they named, such as "Work".
    zone: str = ""
    # They named no day, so it is about the last time.
    latest: bool = False

    def says(self, form: re.Pattern[str]) -> bool:
        return bool(form.search(self.about))

    @property
    def away(self) -> bool:
        return not self.zone and self.says(AWAY)

    @property
    def way(self) -> str:
        """Return "home", "away" or "at Work"."""
        return f"at {self.zone}" if self.zone else "away" if self.away else "home"

    @property
    def leaves(self) -> bool:
        return self.says(AWAY)

    @property
    def moved(self) -> str:
        """Return what they did: "got home", "left" or "arrived at Work"."""
        if self.zone:
            return f"{'left' if self.leaves else 'got to'} {self.zone}"
        return "left" if self.away else "got home"

    @property
    def move(self) -> str:
        """Return the same after "didn't"."""
        return self.moved.replace("left", "leave", 1).replace("got", "get", 1)

    def is_so(self, state: State) -> bool | None:
        """Whether someone was there, or None if nobody knows."""
        if state.state in DEAD:
            return None
        if self.zone:
            return state.state.lower() == self.zone.lower()
        return (state.state == "home") != self.away


@dataclass(frozen=True)
class Been:
    """The times that one of them was there."""

    who: Tracked
    times: list[Time]
    since: datetime


async def async_say_comings(hass: HomeAssistant, home: Home, text: str) -> str:
    """Answer "was Alex home last night", or nothing if it isn't about that."""
    now = dt_util.now()
    period, about = past_period(text, now)
    if not (is_question(text) and IT_WAS.search(about)):
        return ""
    zone = _zone_in(hass, about)
    wanted = Wanted(about, period or Period(now - PAST_WEEK, now, ""), zone, not period)
    there = HOME_AGAIN.search(about) or AWAY.search(about) or WHERE.search(about)
    if not (there or zone):
        return ""
    if not period and not any(
        form.search(about) for form in (WHEN, HOW_LONG, HOW_OFTEN, LAST)
    ):
        return ""
    ours = wanted.says(WHERE) and wanted.says(EVERYONE)
    tracked, several = _find(hass, home, about, set(words(zone)), ours)
    if isinstance(tracked, str):
        return tracked
    if not tracked:
        return ""
    if wanted.period.at and wanted.says(MOVED):
        wanted = replace(wanted, period=around(wanted.period, now))
    found = []
    for who in tracked:
        read = await async_read_times(
            hass, who.state, True, wanted.period, wanted.is_so
        )
        if isinstance(read, str):
            return read
        found.append(Been(who, *read))
    known = [been for been in found if been.since < dt_util.as_utc(wanted.period.end)]
    if not known:
        return say_cut_off(wanted.period, min(b.since for b in found)) or (
            f"I can't tell where {join_all([b.who.name for b in found])} {found[0].who.was}."
        )
    home.show(been.who.state for been in known)
    for been in known:
        home.history.append(await _async_draw(hass, been.who.state, wanted))
    teller = _Teller(wanted, now)
    if wanted.says(WHERE) and not (zone or wanted.latest):
        said = " ".join(
            [
                teller.say_where(
                    been.who,
                    await async_read_stays(hass, been.who.state, wanted.period),
                )
                for been in known
            ]
        )
    elif several:
        said = teller.say_all(known)
    else:
        said = teller.say_one(known[0])
    cut = (
        "" if wanted.latest else say_cut_off(wanted.period, min(b.since for b in known))
    )
    return " ".join(filter(None, (said, cut)))


def say_who_is_home(hass: HomeAssistant, home: Home, text: str) -> str:
    """Answer "is anyone home" or "where is Alex", as it is now."""
    now = dt_util.now()
    if not is_question(text) or past_period(text, now)[0]:
        return ""
    any_of_them = WHO.search(text) or ANYONE.search(text)
    if IT_WAS.search(text) and (any_of_them or not HAVE_MOVED.search(text)):
        return ""
    zone = _zone_in(hass, text)
    wanted = Wanted(text, Period(now, now, ""), zone)
    where = wanted.says(WHERE)
    empty = EMPTY.search(text)
    if not (where or empty or zone or HOME_AGAIN.search(text) or wanted.away):
        return ""
    if empty:
        people, several = _find(hass, home, "is anyone home", set())
    else:
        ours = where and wanted.says(EVERYONE)
        people, several = _find(hass, home, text, set(words(zone)), ours)
    if isinstance(people, str):
        return people
    # A car has more that can tell where it is.
    if not people or people[0].state.domain != "person":
        return ""
    home.show(who.state for who in people)
    ways = {who.name: _way_of(hass, who.state) for who in people}
    if where:
        return f"{_say_ways(ways)}."
    if empty:
        there = [name for name, way in ways.items() if way == "home"]
        return f"No, {_say_ways({n: 'home' for n in there})}." if there else "Yes."
    there = [who.name for who in people if wanted.is_so(who.state)]
    left = bool(zone and LEFT.search(text))
    if not several:
        said = _say_ways(ways).replace("You", "you", 1)
        return f"{'Yes' if bool(there) != left else 'No'}, {said}."
    if left:
        return ""
    if wanted.says(WHO) and wanted.says(NOT):
        others = {name: way for name, way in ways.items() if name not in there}
        return f"{_say_ways(others)}." if others else f"Everyone is {wanted.way}."
    named_each = not (any_of_them or re.search(r"\bor\b", text, re.IGNORECASE))
    if wanted.says(EVERYONE) or named_each:
        if len(there) == len(people):
            return f"Yes, {_say_ways(dict.fromkeys(there, wanted.way))}."
        return f"No, {_say_ways({n: w for n, w in ways.items() if n not in there})}."
    nobody = re.search(r"\b(nobody|no one)\b", text, re.IGNORECASE)
    yes, no = ("", "") if wanted.says(WHO) else ("No, ", "Yes, ") if nobody else YES_NO
    if not there:
        return f"{no}{'n' if no else 'N'}obody is {wanted.way}."
    return f"{yes}{_say_ways(dict.fromkeys(there, wanted.way))}."


def _way_of(hass: HomeAssistant, state: State) -> str:
    if state.state == "home":
        return "home"
    if state.state == "not_home":
        return how_far(hass, state) or "away"
    return f"at {state.state}"


def _say_ways(ways: dict[str, str]) -> str:
    """Say where each is, with those at the same place together."""
    parts = []
    for way in dict.fromkeys(ways.values()):
        names = [name for name, own in ways.items() if own == way]
        verb = "is" if len(names) == 1 and names != ["You"] else "are"
        parts.append(f"{join_all(names)} {verb} {way}")
    return (
        join_all(parts)
        if len(parts) < 3
        else f"{', '.join(parts[:-1])}, and {parts[-1]}"
    )


async def _async_draw(hass: HomeAssistant, state: State, wanted: Wanted) -> dict:
    """Return when they were there. Of someone who was away, that is when home."""
    drawn = replace(wanted, about="home") if wanted.away else wanted
    read = await async_read_times(hass, state, True, drawn.period, drawn.is_so)
    times = [] if isinstance(read, str) else read[0]
    return draw_places(state, drawn.way, drawn.zone or "home", drawn.period, times)


def _zone_in(hass: HomeAssistant, text: str) -> str:
    """Return the zone that they named, other than home."""
    said = set(words(text))
    return next(
        (
            state.name
            for state in hass.states.async_all("zone")
            if state.entity_id != "zone.home"
            and (own := set(words(state.name)) - {"the"})
            and own <= said
        ),
        "",
    )


def _find(
    hass: HomeAssistant, home: Home, text: str, zone: set[str], ours: bool = False
) -> tuple[list[Tracked] | str, bool]:
    """Find who it is about, or say that they aren't exposed.

    Also says whether that is more than one that they named.
    """
    said = set(words(text)) - zone
    people = [s for s in hass.states.async_all("person") if s.state not in DEAD]
    exposed = [
        s for s in people if async_should_expose(hass, "conversation", s.entity_id)
    ]
    if said <= SAID:
        if WHO.search(text) or ANYONE.search(text) or EVERYONE.search(text):
            # "Who was here" and "did anyone come" are about visitors.
            ours = ours or _is_ours(text, zone)
            return [Tracked(s.name, s) for s in exposed if ours], True
        if ME.search(text) and home.asker:
            own = (s for s in exposed if s.attributes.get("user_id") == home.asker)
            return [Tracked("You", s) for s in own], False
        return [], False
    named, rest = [], said - {"and", "or"}
    for state in people:
        own = set(words(state.name)) - COMMON
        # "Alex" is "Alex Rivera" too, if nobody else is called that.
        others = {word for s in people if s is not state for word in words(s.name)}
        if (called := said & own) and not called <= others:
            named.append(state)
            rest -= own
    if named and rest <= SAID:
        if hidden := [state for state in named if state not in exposed]:
            return say_not_exposed(hidden[0].name), False
        return [Tracked(state.name, state) for state in named], len(named) > 1
    cars = [
        Tracked(name, state)
        for name, state in find_cars(hass, home, text, OF_CAR | zone)
        if state.state not in DEAD
    ]
    return cars[:1], False


def _is_ours(text: str, zone: set[str]) -> bool:
    if COMES_BY.search(text) and not re.search(r"\b(home|back)\b", text, re.I):
        return False
    found = re.search(
        r"\b(home|house|leave|left|leaving|away|gone|out)\b", text, re.IGNORECASE
    )
    return bool(found or zone)


class _Teller:
    """Says where someone was, from the times that they were there."""

    def __init__(self, wanted: Wanted, now: datetime) -> None:
        self.wanted, self.period, self.now = wanted, wanted.period, now

    def say_one(self, been: Been) -> str:
        """Answer about one person or car."""
        wanted, name, was = self.wanted, been.who.name, been.who.was
        moves = wanted.says(MOVED)
        if wanted.latest:
            return self._say_latest(been)
        if self.period.at:
            return self._say_then(been)
        if wanted.says(HOW_LONG):
            return self._say_how_long(been)
        asks_when = wanted.says(WHEN) or wanted.says(HOW_OFTEN)
        if moves and not wanted.says(WHERE):
            at = self._moments(been)
            if not at:
                no = "" if asks_when else "No, "
                if been.times and self._whole(been.times[0]) and not wanted.leaves:
                    return f"{no}{name} {was} {wanted.way} the whole time."
                return f"{no}{name} didn't {wanted.move} {self.period.said}."
            if wanted.says(HOW_OFTEN) or len(at) > MOST_SPANS:
                last = at_moment(at[-1], self.period, self.now)
                more = f", last {last}" if len(at) > 1 else f", {last}"
                return f"{name} {wanted.moved} {say_often(len(at))}{more}."
            if only := self._the_one(at):
                at = [only]
            said = join_moments([at_moment(t, self.period, self.now) for t in at])
            return f"{name} {wanted.moved} {said}." if asks_when else f"Yes, {said}."
        if not been.times:
            if wanted.away or wanted.says(WHERE):
                other = "home" if wanted.away else "away"
                if not wanted.zone:
                    start = "" if asks_when or wanted.says(WHERE) else "No, "
                    return f"{start}{name} {was} {other} the whole time."
            return f"No, {name} {was}n't {wanted.way} {self.period.said}."
        spans = self._spans(been.times)
        if asks_when or wanted.says(WHERE):
            return f"{name} {was} {wanted.way} {spans}."
        return f"Yes, {spans}."

    def say_where(self, who: Tracked, stays: dict[str, list[Time]] | str) -> str:
        """Tell the places that someone was at, in order."""
        if isinstance(stays, str):
            return stays
        name, was, period = who.name, who.was, self.period
        track = [
            ("home" if place == "home" else f"at {place}", time)
            for place, times in stays.items()
            if place != "not_home"
            for time in times
        ]
        away = [("away", time) for time in stays.get("not_home", [])]
        if period.at:
            at = dt_util.as_utc(period.at)
            way = next((w for w, t in (*track, *away) if t.start <= at < t.end), "away")
            return f"{name} {was} {way} at {say_clock(period.at)}."
        if not track:
            return f"{name} {was} away the whole time."
        # The way to work says little, next to being there.
        zones = len(stays.keys() - {"home", "not_home"})
        if zones:
            track += [(way, time) for way, time in away if time.length >= LONG_TRIP]
        if period.is_long or not zones:
            ways = dict.fromkeys(way for way, _ in track)
            parts = [
                f"{way} {self._spans([t for w, t in track if w == way])}"
                for way in ways
            ]
            return f"{name} {was} {join_all(parts)}."
        track.sort(key=lambda one: one[1].length, reverse=True)
        track = sorted(track[:MOST_SPANS], key=lambda one: one[1].start)
        parts = [f"{way} {self._spans([time])}" for way, time in track]
        return f"{name} {was} {join_all(parts)}."

    def say_all(self, every: list[Been]) -> str:
        """Answer "who was home", or whether anyone or everyone was."""
        wanted = self.wanted
        yes_or_no = not (wanted.says(WHO) or wanted.says(WHEN) or wanted.says(HOW_LONG))
        yes, no = ("Yes, ", "No, ") if yes_or_no else ("", "")
        if wanted.says(MOVED):
            return self._say_moves(every, yes, no)
        if self.period.at:
            at = dt_util.as_utc(self.period.at)
            there = [b for b in every if any(t.start <= at < t.end for t in b.times)]
            when = f"at {say_clock(self.period.at)}"
        else:
            there, when = [b for b in every if b.times], self.period.said
        if not there:
            return f"{no or ''}{'n' if no else 'N'}obody was {wanted.way} {when}."
        names = join_all([been.who.name for been in there])
        if self.period.at:
            was = "was" if len(there) == 1 else "were"
            said = f"{names} {was} {wanted.way} {when}"
            missing = len(there) < len(every) and wanted.says(EVERYONE)
            return f"{no if missing else yes}{'only ' if missing else ''}{said}."
        whole = [b for b in there if self._whole(b.times[0])]
        if wanted.says(EVERYONE) and len(whole) < len(every):
            part = [b for b in every if b not in whole]
            yes = no
            there = [b for b in part if b.times] or there
            whole = [b for b in there if b in whole]
        only = "only " if yes == "No, " else ""
        parts = [
            f"{b.who.name} {only}{self._spans(b.times)}"
            for b in there
            if b not in whole
        ]
        if whole:
            names = join_all([been.who.name for been in whole])
            parts.insert(0, f"{names} the whole time")
        said = ", and ".join(filter(None, (", ".join(parts[:-1]), parts[-1])))
        return f"{yes}{said}." if yes or wanted.says(WHO) else f"{said}."

    def _say_moves(self, every: list[Been], yes: str, no: str) -> str:
        """Say who came home or left, and when."""
        wanted, moved = self.wanted, {b.who.name: self._moments(b) for b in every}
        moved = {name: at for name, at in moved.items() if at}
        if not moved:
            return f"{no}{'n' if no else 'N'}obody {wanted.moved} {self.period.said}."
        pick = max if wanted.says(LAST) else min if wanted.says(FIRST) else None
        if pick or wanted.latest:
            pick = pick or max
            at, name = pick((pick(at), name) for name, at in moved.items())
            return f"{name} {wanted.moved} {self._at(at)}."
        parts = []
        for name, at in moved.items():
            if len(at) > MOST_SPANS or self.period.is_long:
                parts.append(f"{name} {say_often(len(at))}")
            else:
                parts.append(f"{name} {join_moments([self._at(t) for t in at])}")
        return f"{yes}{', and '.join(parts)}."

    def _at(self, when: datetime) -> str:
        period = None if self.wanted.latest else self.period
        return at_moment(when, period, self.now)

    def _moments(self, been: Been) -> list[datetime]:
        """Return when they came there, or when they left a place that was named."""
        wanted = self.wanted
        if wanted.zone and wanted.leaves:
            end = dt_util.as_utc(self.period.end)
            return [time.end for time in been.times if time.end < end]
        return [time.start for time in been.times if not time.before]

    def _the_one(self, at: list[datetime]) -> datetime | None:
        if self.wanted.says(LAST):
            return at[-1]
        return at[0] if self.wanted.says(FIRST) else None

    def _say_latest(self, been: Been) -> str:
        """Answer about the last time: "when did Alex get home"."""
        wanted, name, was = self.wanted, been.who.name, been.who.was
        time = been.times[-1] if been.times else None
        have = "have" if name == "You" else "has"
        if wanted.says(MOVED) and not wanted.says(HOW_LONG):
            if wanted.says(HOW_OFTEN):
                count = say_often(len(self._moments(been)))
                return f"{name} {wanted.moved} {count} in the past week."
            if at := self._moments(been):
                return f"{name} {wanted.moved} {self._at(at[-1])}."
            return f"{name} {have}n't {wanted.moved.replace('got', 'gotten')} in the past week."
        if not time:
            return f"{name} {have}n't been {wanted.way} in the past week."
        if time.ongoing:
            if time.before:
                return f"{name} {have} been {wanted.way} for more than a week."
            since = self._at(time.start).removeprefix("at ")
            long = f", for {say_length(time.length)}" if wanted.says(HOW_LONG) else ""
            return f"{name} {have} been {wanted.way} since {since}{long}."
        if wanted.says(HOW_LONG) and not HAS_BEEN.search(wanted.about):
            start = self._at(time.start)
            long = say_length(time.length)
            return f"{name} {was} {wanted.way} for {long}, {start}."
        return f"{name} {was} last {wanted.way} {self._at(time.end)}."

    def _say_then(self, been: Been) -> str:
        """Say whether they were there at the moment that was named."""
        wanted, name, was = self.wanted, been.who.name, been.who.was
        at, when = dt_util.as_utc(self.period.at), say_clock(self.period.at)
        so = any(time.start <= at < time.end for time in been.times)
        if wanted.says(WHERE) or so:
            other = "away" if wanted.way == "home" else "home"
            way = wanted.way if so else other
            lead = "" if wanted.says(WHERE) else "Yes, "
            return f"{lead}{name} {was} {way} at {when}."
        return f"No, {name} {was}n't {wanted.way} at {when}."

    def _say_how_long(self, been: Been) -> str:
        wanted, name, was = self.wanted, been.who.name, been.who.was
        if not been.times:
            return f"{name} {was}n't {wanted.way} {self.period.said}."
        if self._whole(been.times[0]):
            return f"{name} {was} {wanted.way} the whole time."
        long = say_length(sum((t.length for t in been.times), timedelta()))
        total = " in total" if len(been.times) > 1 else ""
        return f"{name} {was} {wanted.way} for {long}{total}."

    def _whole(self, time: Time) -> bool:
        return time.before and time.end >= dt_util.as_utc(self.period.end)

    def _spans(self, times: list[Time]) -> str:
        """Say the times: "until 8:30 AM and from 4:38 PM"."""
        if self._whole(times[0]):
            return "the whole time"
        if len(times) > MOST_SPANS or self.period.is_long:
            long = say_length(sum((time.length for time in times), timedelta()))
            often = f"{say_often(len(times))}, " if len(times) > 1 else ""
            return f"{often}for {long}{' in total' if often else ''}"
        end = dt_util.as_utc(self.period.end)
        spans = []
        for time in times:
            start, until = say_clock(time.start), say_clock(time.end)
            if time.before:
                spans.append(f"until {until}")
            elif time.end >= end:
                spans.append(f"{'since' if time.ongoing else 'from'} {start}")
            else:
                start = start[:-3] if start[-2:] == until[-2:] else start
                spans.append(f"from {start} to {until}")
        return join_all(spans)
