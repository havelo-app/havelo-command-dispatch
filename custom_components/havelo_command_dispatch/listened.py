"""Questions about what played before, answered from the history of each player."""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .forms import is_question, kinds_in
from .home import COMMON, Device, Home, join, words
from .looking_back import at_moment, say_cut_off, say_often
from .music import PLAYING, Places, Song, in_room, is_tv, join_places, read_song
from .over_time import HOW_LONG, LAST, WAS, WHEN, async_read, limits
from .periods import NIGHT, Period, day_of, past_period, say_clock, say_length

SOUND = re.compile(
    r"\b(listen\w*|music|songs?|tunes?|albums?|artists?|playlists?|bands?|singers?"
    r"|radio|sing(?:s|ing)?|sang)\b",
    re.IGNORECASE,
)
PLAYED = re.compile(r"\b(play(s|ed|ing)?|watch(ed|ing)?)\b", re.IGNORECASE)
WHAT_WAS_ON = re.compile(
    r"\b(what|which|anything|something)\b.*\bon (the )?(tv|telly|television)\b",
    re.IGNORECASE,
)
# "Who is this by" has no other word for music.
WHO_BY = re.compile(r"\bwho\b.*\bby\b", re.IGNORECASE)
# A question about the song that they hear.
HEARS = re.compile(r"\b(this|that|now|here|playing)\b", re.IGNORECASE)
ON_TV = re.compile(
    r"\b(watch\w*|tv|telly|television|movies?|films?|episodes?)\b", re.IGNORECASE
)
ASKS_WHAT = re.compile(r"\b(what|which|who|whose)\b", re.IGNORECASE)
MOST = re.compile(r"\b(the )?most\b(?! recent)", re.IGNORECASE)
HOW_MANY = re.compile(r"\bhow many\b", re.IGNORECASE)
BY_ARTIST = re.compile(r"\b(who|whose|artists?|bands?|singers?)\b", re.IGNORECASE)
ALBUM = re.compile(r"\balbums?\b", re.IGNORECASE)
JUST = re.compile(r"\b(just|before (this|that|it)|previous)\b", re.IGNORECASE)
# Any other word in the question may be a name.
PLAIN = COMMON | set(
    words(
        "we us i me my our you anyone anybody someone somebody kids everyone been being"
        " listen listened listening play played playing plays hear heard watch watched"
        " watching put song songs tune tunes track tracks album albums artist artists band"
        " bands singer singers playlist playlists radio station show shows movie movies film"
        " films episode episodes anything something lot much many most more often long last"
        " latest recent recently first just before previous earlier ever again while around"
        " here there name called kind sort type favorite am pm oclock about by with whose"
    )
)
# Shorter than this, someone skipped it.
SKIPPED = timedelta(seconds=30)
# A song that was paused for a while is still one song.
PAUSED = timedelta(minutes=15)
# How much is drawn around a moment.
AROUND = timedelta(hours=2)
MOST_NAMED = 3
MOST_ALBUMS = 12


@dataclass(frozen=True)
class Heard:
    """One time that something played, on one speaker or several together."""

    song: Song
    start: datetime
    end: datetime
    # Without the time that it was paused.
    length: timedelta
    players: tuple[str, ...]


@dataclass(frozen=True)
class Listened:
    """A question about what played."""

    text: str
    about: str
    period: Period | None
    sound: bool
    tv: bool


def read_listened(home: Home, text: str, now: datetime) -> Listened | None:
    """Read a question about what played, or nothing if it is about something else."""
    if not home.has("media_player") or not is_question(text):
        return None
    if not any(form.search(text) for form in (SOUND, PLAYED, WHAT_WAS_ON)):
        return None
    if kinds_in(text) - {"TV or speaker"}:
        return None
    return listened(text, now) if _is_over(text, now) else None


def listened(text: str, now: datetime) -> Listened:
    """Return the same for what the AI understood to be about music or a TV."""
    period, about = past_period(text, now)
    if period and period.said == "last night" and period.start.hour == NIGHT[0]:
        # An evening with music begins before what else counts as the night.
        period = replace(period, start=period.start - timedelta(hours=2))
    return Listened(
        text, about, period, bool(SOUND.search(text)), bool(ON_TV.search(text))
    )


def asks_song(home: Home, text: str) -> bool:
    """Whether it is about what plays now, like "who sings the song in the den"."""
    return bool(
        home.has("media_player")
        and is_question(text)
        and (WHO_BY.search(text) or (SOUND.search(text) and ASKS_WHAT.search(text)))
        and (home.rooms_in(text) or HEARS.search(text))
    )


def _is_over(text: str, now: datetime) -> bool:
    period, about = past_period(text, now)
    return bool(period and not period.than) or bool(
        WAS.search(about) or LAST.search(about) or re.search(r"\bplayed\b", about, re.I)
    )


def find_songs(
    rows: list[State], start: datetime, end: datetime, among: Iterable[str]
) -> list[Heard]:
    """Find each song in the history of one player, from when to when."""
    found: list[Heard] = []
    if not rows:
        return found
    among = set(among)
    for row, after in zip(rows, [*rows[1:], None], strict=True):
        began = max(row.last_updated, start)
        until = min(after.last_updated, end) if after else end
        tv = is_tv(row)
        playing = row.state in PLAYING or (tv and row.state == "on")
        song = read_song(row.attributes, tv) if playing else None
        if not song or until <= began:
            continue
        together = [p for p in row.attributes.get("group_members") or () if p in among]
        if row.entity_id in together and together[0] != row.entity_id:
            # The first speaker of the group tells it for all of them.
            continue
        players = tuple(together) or (row.entity_id,)
        last = found[-1] if found else None
        if (
            last
            and (last.song, last.players) == (song, players)
            and began - last.end < PAUSED
        ):
            length = last.length + (until - began)
            found[-1] = replace(last, end=until, length=length)
        else:
            found.append(Heard(song, began, until, until - began, players))
    return [heard for heard in found if heard.length >= SKIPPED or heard.end >= end]


def look_up_songs(
    hass: HomeAssistant, states: list[State], period: Period
) -> tuple[list[Heard], datetime]:
    """Read what all of them played. Must run in the recorder's own threads."""
    from homeassistant.components.recorder import history  # noqa: PLC0415

    start, end = dt_util.as_utc(period.start), dt_util.as_utc(period.end)
    since, _ = limits(hass, start)
    if since >= end:
        return [], since
    ids = [state.entity_id for state in states]
    found = history.get_significant_states(
        hass, start, end, ids, significant_changes_only=False
    )
    heard: list[Heard] = []
    for state in states:
        rows = [r for r in found.get(state.entity_id, []) if isinstance(r, State)]
        rows.sort(key=lambda row: row.last_updated)
        # The last seconds may not be stored yet.
        if state.last_updated < end:
            rows.append(state)
        heard += find_songs(rows, start, end, ids)
    return sorted(heard, key=lambda one: one.start), since


class Listener:
    """Answers one question about what played."""

    def __init__(
        self, hass: HomeAssistant, home: Home, asked: Listened, here: str | None
    ) -> None:
        """Find the players that it is about."""
        self.hass, self.home, self.asked = hass, home, asked
        self.now = dt_util.now()
        players = [d for d in home.others if d.domain == "media_player"]
        everything = self._states(players)
        self.places = Places(home, everything)
        named = home.named(asked.text, among=players)
        self.rooms = home.rooms_in(asked.text)
        if not (self.rooms or named) and here and re.search(r"\bhere\b", asked.text):
            self.rooms = [here]
        if self.rooms:
            inside = [d for d in players if d.area in self.rooms]
            named = [d for d in named if d in inside] or inside
        self.states = self._states(named) if named or self.rooms else everything
        self.named = named

    def _states(self, players: list[Device]) -> list[State]:
        found = (self.hass.states.get(device.entity_id) for device in players)
        return [state for state in found if state]

    async def async_answer(self) -> str:
        """Say what played, and keep it for an app that draws it."""
        asked = self.asked
        where = f" {join_places(map(in_room, self.rooms))}" if self.rooms else ""
        if not self.states:
            return f"I didn't find a speaker{where}."
        last = JUST.search(asked.about) or (
            LAST.search(asked.about) and not HOW_MANY.search(asked.about)
        )
        if asked.period:
            period = asked.period
        elif last or WHEN.search(asked.about):
            period = replace(past_period("past week", self.now)[0], said="this week")
        else:
            period = day_of(self.now, self.now)
        if at := period.at:
            span = replace(
                period, start=at - AROUND, end=min(at + AROUND, self.now), at=None
            )
        else:
            span = period
        read = await async_read(
            self.hass, look_up_songs, self.states[0].entity_id, self.states, span
        )
        if isinstance(read, str):
            return read
        heard, since = read
        if since >= span.end:
            return say_cut_off(span, since)
        heard = self._without_copies([one for one in heard if self._is_meant(one)])
        stations = [one for one in heard if one.song.kind == "station"]
        if stations and "radio" in words(asked.about):
            heard = stations
        about, unknown = self._about_names(heard)
        # What came before doesn't matter to the last time.
        known = at or (last and about and not unknown)
        cut = "" if known else say_cut_off(span, since)
        if unknown and not ASKS_WHAT.search(asked.about):
            return " ".join(
                filter(None, (f"I don't see that{where} {span.said}.", cut))
            )
        if at:
            chosen = self._at(about, at)
            said = self._say_at(chosen, at, where)
        elif last:
            chosen = self._last(about)
            said = self._say_each(chosen, span) if chosen else ""
        else:
            chosen = about if len(about) < len(heard) else []
            said = self._say(about, span, named=bool(chosen))
        if about or at:
            self._draw(heard, span, chosen)
        if not said:
            what = "Nothing" if asked.tv or not asked.sound else "No music"
            said = f"{what} played{where} {span.said}."
        return " ".join(filter(None, (said, cut)))

    def _is_meant(self, heard: Heard) -> bool:
        """Leave out shows when they ask about music, and the other way round."""
        if self.asked.sound == self.asked.tv or self.named:
            return True
        return (heard.song.kind in ("song", "station")) == self.asked.sound

    def _without_copies(self, heard: list[Heard]) -> list[Heard]:
        """Drop what one speaker plays that Home Assistant lists twice."""
        kept: list[Heard] = []
        latest: dict[tuple[str, tuple[str, ...]], int] = {}
        for one in heard:
            spots = tuple(self.places.spot(state) for state in self._players(one))
            key = one.song.title.casefold(), spots
            at = latest.get(key)
            if at is None or kept[at].end <= one.start:
                latest[key] = len(kept)
                kept.append(one)
            elif one.song.tells > kept[at].song.tells:
                kept[at] = one
        return kept

    def _players(self, heard: Heard) -> list[State]:
        return [s for player in heard.players if (s := self.hass.states.get(player))]

    def _where(self, heard: Heard) -> str:
        return join_places(map(self.places.say, self._players(heard)))

    def _about_names(self, heard: list[Heard]) -> tuple[list[Heard], bool]:
        """Keep what they named, like an artist. Also says if nothing has that name."""
        known = {
            word for room in self.home.rooms for word in self.home.room_words(room)
        }
        for device in self.named:
            known.update(words(" ".join((device.name, *device.aliases))))
        said = {
            word
            for word in words(self.asked.about)
            if word not in PLAIN | known and not word.isdigit()
        }
        if not said:
            return heard, False
        found = [
            one
            for one in heard
            if said
            <= set(words(f"{one.song.title} {one.song.artist} {one.song.part_of}"))
        ]
        return (found, False) if found else (heard, True)

    def _at(self, heard: list[Heard], at: datetime) -> list[Heard]:
        return [one for one in heard if one.start <= at < one.end]

    def _last(self, heard: list[Heard]) -> list[Heard]:
        """Return the last one that isn't still playing, or what just started."""
        over = [one for one in heard if one.end < dt_util.as_utc(self.now)]
        return over[-1:] or heard[-1:]

    def _say_at(self, chosen: list[Heard], at: datetime, where: str) -> str:
        if not chosen:
            return f"Nothing was playing{where} at {say_clock(at)}."
        if len(chosen) == 1:
            one = chosen[0]
            place = "" if self.rooms or len(self.states) == 1 else self._where(one)
            comma = "," if place and one.song.artist else ""
            return f"{one.song.full_name}{comma}{f' {place}' if place else ''}."
        parts = [f"{one.song.name} {self._where(one)}" for one in chosen[:MOST_NAMED]]
        return f"{join(parts)}."

    def _say_each(self, heard: list[Heard], span: Period) -> str:
        """Say when and where each of a few played."""
        parts = [
            f"{one.song.full_name}, {at_moment(one.start, span, self.now)}"
            f" {self._where(one)}"
            for one in heard[:MOST_NAMED]
        ]
        return f"{'; '.join(parts)}."

    def _say(self, heard: list[Heard], span: Period, named: bool) -> str:
        about = self.asked.about
        if not heard:
            return ""
        if HOW_LONG.search(about):
            total = sum((one.length for one in heard), timedelta())
            return f"{say_length(total)} {self._places(heard)}."
        if MOST.search(about):
            return self._say_most(heard)
        if named and not HOW_MANY.search(about):
            often = "once" if len(heard) == 1 else say_often(len(heard))
            last = heard[-1]
            when = at_moment(last.start, span, self.now)
            yes = "" if ASKS_WHAT.search(about) or WHEN.search(about) else "Yes, "
            if len(heard) == 1:
                return f"{yes}{last.song.full_name}, {when} {self._where(last)}."
            said = f"{yes}{often}, the last time {when} {self._where(last)}."
            return said[:1].upper() + said[1:]
        if WHEN.search(about) and len(heard) <= MOST_NAMED:
            return self._say_each(heard, span)
        songs = [one for one in heard if one.song.kind == "song"]
        others = [one for one in heard if one.song.kind != "song"]
        said = [self._say_songs(songs)] if songs else []
        if others:
            length = Counter[tuple[str, str]]()
            for one in others:
                length[one.song.name, self._where(one)] += round(
                    one.length.total_seconds()
                )
            by_place: dict[str, list[str]] = {}
            for (name, place), _ in length.most_common(MOST_NAMED):
                by_place.setdefault(place, []).append(name)
            parts = [f"{join(names)} {place}" for place, names in by_place.items()]
            said.append(f"{join(parts)}.")
        if not any(form.search(about) for form in (ASKS_WHAT, HOW_MANY, WHEN)):
            said.insert(0, "Yes,")
        return " ".join(said)

    def _say_songs(self, songs: list[Heard]) -> str:
        names = list(dict.fromkeys(one.song for one in songs))
        if len(names) == 1:
            comma = "," if names[0].artist else ""
            return f"{names[0].full_name}{comma} {self._places(songs)}."
        artists = Counter(one.song.artist for one in songs if one.song.artist)
        if len(artists) == 1 and sum(artists.values()) == len(songs):
            only = next(iter(artists))
            return f"{len(songs)} songs by {only} {self._places(songs)}."
        said = f"{len(songs)} songs {self._places(songs)}."
        first, second = (*artists.most_common(2), ("", 0), ("", 0))[:2]
        if first[1] > max(second[1], 2):
            said = f"{said} {first[0]} played the most."
        return said

    def _say_most(self, heard: list[Heard]) -> str:
        """Say which artist, album or song played the most."""
        about = self.asked.about
        if BY_ARTIST.search(about):
            found = Counter(one.song.artist for one in heard)
        elif ALBUM.search(about):
            found = Counter(one.song.part_of for one in heard)
        else:
            found = Counter(one.song.full_name for one in heard)
        found.pop("", None)
        if not found:
            return ""
        (name, count), *more = found.most_common(MOST_NAMED)
        ties = [name, *(other for other, times in more if times == count)]
        if BY_ARTIST.search(about) or ALBUM.search(about):
            return f"{join(ties)}, with {count} song{'' if count == 1 else 's'}."
        return f"{join(ties)}, {say_often(count)}."

    def _places(self, heard: list[Heard]) -> str:
        """Name every place, the one with the most first."""
        places = Counter(
            self.places.say(state) for one in heard for state in self._players(one)
        )
        return join_places(place for place, _ in places.most_common(4))

    def _draw(self, heard: list[Heard], span: Period, chosen: list[Heard]) -> None:
        """Keep what an app needs to draw it, with one row for each speaker."""
        rows: dict[tuple[str, ...], list[Heard]] = {}
        for one in heard:
            rows.setdefault(one.players, []).append(one)
        players = {player for one in heard for player in one.players}
        self.home.show(state for state in self.states if state.entity_id in players)
        self.home.music = {
            "start": span.start.isoformat(),
            "end": span.end.isoformat(),
            **({"label": span.label} if span.label else {}),
        }
        if span.is_long:
            self.home.music["albums"] = _count_albums(heard)
            return
        self.home.music["rows"] = [
            {
                "entity_id": songs[0].players[0],
                "name": join(list(map(self.places.name, self._players(songs[0])))),
                "place": self._where(songs[0]),
                "songs": list(map(_given, songs)),
            }
            for songs in rows.values()
        ]
        if chosen:
            self.home.music["chosen"] = {
                "entity_id": chosen[0].players[0],
                "start": chosen[0].start.isoformat(),
            }


def _given(one: Heard) -> dict[str, Any]:
    song = one.song
    return {
        "title": song.title,
        **({"artist": song.artist} if song.artist else {}),
        **({"album": song.part_of} if song.part_of else {}),
        **({"kind": song.kind} if song.kind != "song" else {}),
        "start": one.start.isoformat(),
        "end": one.end.isoformat(),
    }


def _count_albums(heard: list[Heard]) -> list[dict[str, Any]]:
    """Return what played the most of a longer time, which has too many songs to draw."""
    found = Counter(
        (one.song.part_of or one.song.title, one.song.artist, one.song.kind)
        for one in heard
    )
    return [
        {
            "title": title,
            **({"artist": artist} if artist else {}),
            **({"kind": kind} if kind != "song" else {}),
            "count": count,
        }
        for (title, artist, kind), count in found.most_common(MOST_ALBUMS)
    ]
