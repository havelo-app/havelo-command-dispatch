"""What speakers and TVs play, and how to say that."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.core import State

from .home import ON_IT, Home, join, words

# A TV that plays music from an app says so.
WATCHED = {"tvshow", "episode", "season", "movie", "video", "channel"}
PLAYING = ("playing", "buffering")
MOST_SAID = 4


@dataclass(frozen=True)
class Song:
    """Something that plays: a song, a show, a station, or an app without a title."""

    title: str
    artist: str = ""
    # The album of a song, the series of a show or the name of a station.
    part_of: str = ""
    kind: str = "song"

    @property
    def name(self) -> str:
        """Name it in a list, where its artist would be too much."""
        return (self.part_of if self.kind in ("show", "station") else "") or self.title

    @property
    def tells(self) -> int:
        """How much is known of it."""
        return bool(self.artist) + bool(self.part_of)

    @property
    def full_name(self) -> str:
        said = f"{self.title} by {self.artist}" if self.artist else self.title
        if self.kind == "station" and self.part_of:
            return f"{said} on {self.part_of}" if said else self.part_of
        return self.name if self.kind == "show" else said


def is_tv(state: State) -> bool:
    """Whether this is a TV rather than a speaker."""
    return state.attributes.get("device_class") == "tv"


def read_song(attributes: Mapping[str, Any], tv: bool) -> Song | None:
    """Return what a player says it plays, or nothing if it doesn't say."""

    def text(key: str) -> str:
        return str(attributes.get(key) or "").strip()

    title, kind = text("media_title"), text("media_content_type")
    artist = text("media_artist") or text("media_album_artist")
    series, channel = text("media_series_title"), text("media_channel")
    if series or kind in WATCHED or (tv and kind != "music"):
        if title or series or channel:
            return Song(title or series or channel, "", series or channel, "show")
    elif channel or kind == "radio":
        if title or channel:
            return Song(title, artist, channel, "station")
    elif title:
        return Song(title, artist, text("media_album_name"))
    app = text("app_name")
    return Song(app, kind="app") if app else None


def join_places(places: Iterable[str]) -> str:
    """Join "in the Den" and "in the Kitchen" to "in the Den and the Kitchen"."""
    said, last = [], ""
    for place in dict.fromkeys(places):
        how, _, name = place.partition(" ")
        said.append(name if how == last else place)
        last = how
    return join(said)


def in_room(room: str) -> str:
    """Say where a room is: "in the Den", "on the Patio" or "in Tom's Room"."""
    how = "on" if words(room)[-1:] and words(room)[-1] in ON_IT else "in"
    own = any("'" in word or "’" in word for word in room.split()[:-1])
    return f"{how} {room if own else f'the {room}'}"


class Places:
    """Where each player is, as people call it."""

    def __init__(self, home: Home, states: Iterable[State]) -> None:
        """Count the players of each room, as a room's only speaker is the room."""
        self._areas = {d.entity_id: d.area for d in home.others}
        self._in: dict[tuple[str, bool], set[str]] = {}
        for state in states:
            if area := self._areas.get(state.entity_id):
                self._in.setdefault((area, is_tv(state)), set()).add(state.name)

    def room(self, state: State) -> str:
        """Return the room, if its name is enough to tell which player this is."""
        area = self._areas.get(state.entity_id) or ""
        alone = len(self._in.get((area, is_tv(state)), ())) == 1
        return area if area and alone and not is_tv(state) else ""

    def spot(self, state: State) -> str:
        """Return the same for one speaker that Home Assistant lists twice."""
        return self._areas.get(state.entity_id) or state.name

    def name(self, state: State) -> str:
        return self.room(state) or state.name

    def called(self, state: State) -> str:
        """Name it in a sentence: "the Den", or "Den Speaker" next to another one."""
        room = self.room(state)
        return in_room(room).partition(" ")[2] if room else state.name

    def say(self, state: State) -> str:
        room = self.room(state)
        return in_room(room) if room else f"on {state.name}"


def say_playing(
    home: Home, everything: list[State], playing: list[State], paused: list[State]
) -> str:
    """Say what plays on which speakers, and which of the others are paused."""
    places = Places(home, everything)
    found: dict[Song, list[str]] = {}
    silent, known, playing_once = [], set(), []
    for state in playing:
        song = read_song(state.attributes, is_tv(state))
        if song and (song.title, places.spot(state)) in known:
            # Home Assistant lists this speaker twice.
            continue
        playing_once.append(state)
        if not song:
            silent.append(state.name)
        else:
            known.add((song.title, places.spot(state)))
            found.setdefault(song, []).append(places.say(state))
    named = [(song, join_places(where)) for song, where in found.items()][:MOST_SAID]
    said = []
    if len(named) == 1:
        song, where = named[0]
        said.append(f"{song.full_name}{',' if song.artist else ''} {where}.")
    elif named:
        said.append(f"{join([f'{song.name} {where}' for song, where in named])}.")
    said += [f"{name} is playing." for name in list(dict.fromkeys(silent))[:MOST_SAID]]
    heard = {state.name for state in playing}
    resting = [state for state in paused if state.name not in heard]
    if resting:
        names = list(dict.fromkeys(map(places.called, resting)))[:MOST_SAID]
        whole = f"{join(names)} {'is' if len(names) == 1 else 'are'} paused."
        said.append(whole[:1].upper() + whole[1:])
    home.show(playing)
    home.show(resting)
    home.music = {"playing": [state.entity_id for state in (*playing_once, *resting)]}
    return " ".join(said)
