"""Play a song, an album or a station, on speakers that can look it up themselves."""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .forms import COMMANDS, is_question, kinds_in
from .home import COMMON, Home, join, words
from .music import Places, is_tv, join_places

_LOGGER = logging.getLogger(__name__)

NEEDED = MediaPlayerEntityFeature.SEARCH_MEDIA | MediaPlayerEntityFeature.PLAY_MEDIA
NONE_CAN = "None of your speakers can look up music."
WHAT_TO_PLAY = "What should I play?"
WHERE, WHICH = "Where?", "Which one?"

PLAYS = re.compile(
    r"\b(play|(?:listen|listening) to|put on|throw on|hear)\b", re.IGNORECASE
)
# These can't be about a light or a kettle.
ONLY_PLAYS = re.compile(r"\b(play|(?:listen|listening) to)\b", re.IGNORECASE)
LEAD = re.compile(rf"^.*?{PLAYS.pattern}\s*(?:me |us )?", re.IGNORECASE)
TAIL = re.compile(
    r"[\s,]*\b(?:please|thanks|thank you|for (?:me|us)|now|right now)\W*$|[\s,.?!]+$",
    re.IGNORECASE,
)
# "Some jazz", "the song Fern", "music by Ines Marlow" and "my dinner playlist".
BEFORE_NAME = re.compile(
    r"^(?:(?:some|a|an|any|my|our|the|more|of|by|from|called|named|songs?|tracks?|tunes?|albums?"
    r"|records?|playlists?|music|something|anything|radio|station|artists?|bands?|singers?) +)+"
    r"(?=\S)",
    re.IGNORECASE,
)
AFTER_NAME = re.compile(
    r" +(?:songs?|music|albums?|records?|playlists?|(?:radio )?station|radio)$",
    re.IGNORECASE,
)
BY = re.compile(r"^(?P<title>.+?) by (?P<artist>.+)$", re.IGNORECASE)
NOISE = re.compile(r"\s*[(\[].*?[)\]]|\s+-\s+.*$")
EVERYWHERE = re.compile(
    r"\b(?:everywhere|all over(?: the (?:house|home))?|(?:in|on|throughout|through) (?:the (?:whole|entire) (?:house|home)|all (?:of )?(?:the )?(?:rooms|speakers)|every room))\b",
    re.IGNORECASE,
)
IN_HERE = re.compile(r"\b(?:in here|in this room|here)\b", re.IGNORECASE)
ON_KIND = re.compile(
    r"\bon (?:the |my |our )?(?:(?P<tv>tv|telly|television)|speakers?|stereo)\b",
    re.IGNORECASE,
)
# Words that say nothing about what to play.
PLAIN = COMMON | set(
    words(
        "play playing put throw listen listening hear please thanks thank me us we i music"
        " song songs something anything track audio it that this them again next previous last"
        " first back louder quieter softer louder rest volume resume pause continue keep"
        " want wanna love need got can could would hey ok okay now right more loud quiet"
        " speaker speakers stereo by"
    )
)

SONG, ALBUM, ARTIST, PLAYLIST = "song", "album", "artist or band", "playlist"
STATION, GENRE, SHOW = "radio station", "kind of music", "show or movie"
NOT_PLAYED = "something else"
KINDS = (SONG, ALBUM, ARTIST, PLAYLIST, STATION, GENRE, SHOW)
# What each kind is in the results of a search.
CLASSES = {
    **dict.fromkeys(("track", "music"), SONG),
    "album": ALBUM,
    **dict.fromkeys(("artist", "contributing_artist", "composer"), ARTIST),
    "playlist": PLAYLIST,
    **dict.fromkeys(("radio", "channel"), STATION),
    "genre": GENRE,
    **dict.fromkeys(("movie", "tv_show", "season", "episode", "video"), SHOW),
}
# They say what it is.
SAID = {
    ALBUM: re.compile(r"\b(albums?|records?)\b", re.IGNORECASE),
    PLAYLIST: re.compile(r"\bplaylists?\b", re.IGNORECASE),
    STATION: re.compile(r"\b(radio|station)\b", re.IGNORECASE),
    SONG: re.compile(r"\b(the|that|this|a) (song|track|tune)\b", re.IGNORECASE),
}
# Sonos only looks for one kind at a time.
ONE_KIND = {
    "sonos": {
        SONG: "track",
        ALBUM: "album",
        ARTIST: "artist",
        PLAYLIST: "playlist",
        GENRE: "genre",
    }
}
MOST_CHOICES = 4
ORDER = (("first", "1st"), ("second", "2nd"), ("third", "3rd"), ("fourth", "4th"))
FILLER = COMMON | set(words("one version mean meant think i the by uh um please"))


@dataclass(frozen=True)
class Found:
    """Something that a speaker can play."""

    title: str
    artist: str
    kind: str
    content_id: str
    content_type: str
    image: str | None = None

    @property
    def said(self) -> str:
        """Name it, with who it is by."""
        said = f"{self.title} by {self.artist}" if self.artist else self.title
        return f"the album {said}" if self.kind == ALBUM else said


@dataclass(frozen=True)
class Wish:
    """What to play, while it isn't clear yet where or which one."""

    called: str
    kind: str
    players: tuple[str, ...]
    found: tuple[Found, ...] = ()


def can_look_up(state: State) -> bool:
    """Whether this player can find music, and play what it found."""
    features = state.attributes.get("supported_features") or 0
    return state.state not in ("unavailable", "unknown") and features & NEEDED == NEEDED


def players_of(hass: HomeAssistant, home: Home) -> list[State]:
    found = (
        hass.states.get(d.entity_id) for d in home.others if d.domain == "media_player"
    )
    return [state for state in found if state]


def split_play(home: Home, text: str) -> list[str]:
    """Split "dim the den lights and play some jazz". Jazz is for the den too."""
    starts = rf"(?=(?:please |also )*(?:{COMMANDS.pattern}|{PLAYS.pattern}))"
    joined = rf"\s*(?:[,;]\s*(?:and |then )*|\b(?:and|then)\b(?: then)?\s+){starts}"
    parts, at = [], 0
    for found in re.finditer(joined, text, re.IGNORECASE):
        parts.append(text[at : found.start()])
        at = found.end()
    parts = [part for part in (*parts, text[at:]) if part.strip()]
    plays = [part for part in parts if asks_to_play(home, part)]
    rest = [part for part in parts if part not in plays]
    if len(plays) != 1 or not rest or not all(map(kinds_in, rest)):
        return []
    rooms = [room for part in rest for room in home.rooms_in(part)]
    if len(set(rooms)) == 1 and not home.rooms_in(plays[0]):
        parts[parts.index(plays[0])] += f" in the {rooms[0]}"
    return parts


def asks_to_play(home: Home, text: str) -> bool:
    """Whether they name what to play, and don't only press play."""
    return bool(ONLY_PLAYS.search(text)) and names_music(home, text)


def names_music(home: Home, text: str) -> bool:
    """Whether what they want on has a name that nothing in the home has."""
    if not PLAYS.search(text) or is_question(text) or not home.has("media_player"):
        return False
    scenes = [d for d in home.others if d.domain == "scene"]
    if kinds_in(text) - {"TV or speaker"} or home.named(text, among=scenes):
        return False
    # "The settle in sounds for the baby" is the scene "Baby Settle In".
    said = set(words(text)) - PLAIN
    if any(len(said & set(words(scene.name))) > 1 for scene in scenes):
        return False
    known = {word for room in home.rooms for word in home.room_words(room)}
    for device in home.others:
        if device.domain == "media_player":
            known.update(words(" ".join((device.name, *device.aliases))))
    return bool(set(words(LEAD.sub("", text))) - PLAIN - known)


class Jukebox:
    """Finds what to play, and the speaker to play it on."""

    def __init__(
        self,
        hass: HomeAssistant,
        home: Home,
        text: str,
        context: Context,
        here: str | None,
    ) -> None:
        """Take the place out of the request, as "in the den" is no part of a title."""
        self.hass, self.home, self.context, self.here = hass, home, context, here
        everything = players_of(hass, home)
        self.places = Places(home, everything)
        self.everything = everything
        self.able = [state for state in everything if can_look_up(state)]
        self.text = text
        # The players they named, or nothing if they named no place.
        self.meant: list[State] | None = None
        self.all_of_them = False
        self.rest = self._without_place(text)

    def _without_place(self, text: str) -> str:
        named: dict[str, list[State]] = {}
        devices = {d.entity_id: d for d in self.home.others}
        for room in self.home.rooms:
            inside = [s for s in self.everything if devices[s.entity_id].area == room]
            named |= {name.lower(): inside for name in self.home.names_of(room)}
        for state in self.everything:
            device = devices[state.entity_id]
            for name in (device.name, *device.aliases):
                named.setdefault(name.lower(), []).append(state)
        if named:
            names = "|".join(map(re.escape, sorted(named, key=len, reverse=True)))
            place = rf"(?:the |my |our )?(?:{names})(?: (?:speakers?|tv))?(?!\w)"
            places = rf"{place}(?:(?:,? and |, )(?:in |on )?{place})*"
            form = (
                rf"\b(?:in|on|at|to|through|over) {places}"
                rf"|^\W*{places}\W+(?={PLAYS.pattern})"
            )
            for found in re.finditer(form, text, re.IGNORECASE):
                self.meant = self.meant or []
                for name in re.findall(rf"\b(?:{names})(?!\w)", found[0], re.I):
                    self.meant += named[name.lower()]
            text = re.sub(form, " ", text, flags=re.IGNORECASE)
        if EVERYWHERE.search(text):
            text, self.all_of_them = EVERYWHERE.sub(" ", text), True
            self.meant = [state for state in self.everything if not is_tv(state)]
        if kind := ON_KIND.search(text):
            text = ON_KIND.sub(" ", text)
            among = self.everything if self.meant is None else self.meant
            self.meant = [s for s in among if is_tv(s) == bool(kind["tv"])] or among
        elif self.meant is None and self.here and IN_HERE.search(text):
            text = IN_HERE.sub(" ", text)
        text = " ".join(LEAD.sub("", text).split())
        while (shorter := TAIL.sub("", text)) != text:
            text = shorter
        return text

    @property
    def question(self) -> str:
        return (
            f'"{self.text}" asks to play something. called: only the words that name it.'
            f" kind: whether that is a {', '.join(KINDS)}, or {NOT_PLAYED}."
        )

    async def async_play(self, called: str, kind: str) -> tuple[str, bool]:
        """Play it, or ask where or which one first."""
        # The AI may add what it knows, or leave out a word.
        if not set(words(called)) or not set(words(called)) <= set(words(self.rest)):
            called = self.rest
        if kind != NOT_PLAYED:
            called = re.sub(AFTER_NAME, "", BEFORE_NAME.sub("", called)) or called
        kind = next((k for k, form in SAID.items() if form.search(self.rest)), kind)
        wish = Wish(called, kind, ())
        players = self._players()
        if isinstance(players, str):
            return players, False
        if len(players) != 1 and not self.all_of_them:
            return self._ask_where(wish, players)
        return await self._async_find(wish, players)

    def _players(self) -> list[State] | str:
        """Return the speakers to play on, several if they have to choose one."""
        if self.meant is not None:
            able = [state for state in self.meant if can_look_up(state)]
            if able:
                return able if self.all_of_them else self._one_each(able)
            if not self.meant:
                return "I didn't find a speaker there."
            names = join([state.name for state in self.meant[:3]], "or")
            return f"I can't look up music on {names}."
        areas = {d.entity_id: d.area for d in self.home.others}
        inside = [s for s in self.able if self.here and areas[s.entity_id] == self.here]
        return self._one_each(inside or self.able)

    def _one_each(self, states: list[State]) -> list[State]:
        """Leave out a TV next to a speaker, and a speaker that is listed twice."""
        registry, best = er.async_get(self.hass), dict[str, tuple[Any, list[State]]]()
        for state in states:
            entry = registry.async_get(state.entity_id)
            rank = is_tv(state), not entry or entry.platform != "music_assistant"
            spot = self.places.spot(state)
            if spot not in best or rank < best[spot][0]:
                best[spot] = rank, [state]
            elif rank == best[spot][0]:
                if state.name not in {other.name for other in best[spot][1]}:
                    best[spot][1].append(state)
        return [state for _, kept in best.values() for state in kept]

    def _ask_where(self, wish: Wish, players: list[State]) -> tuple[str, bool]:
        names = [self.places.name(state) for state in players]
        self.home.choices = names
        self.home.music = {"asks": WHERE}
        self.home.wish = replace(wish, players=tuple(s.entity_id for s in players))
        if len(names) > MOST_CHOICES:
            return WHERE, True
        return f"Where: {join(names, 'or')}?", True

    async def _async_find(self, wish: Wish, players: list[State]) -> tuple[str, bool]:
        try:
            found = await self._async_look_up(players[0], wish)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Nothing found on %s: %s", players[0].entity_id, err)
            return f"{players[0].name} couldn't look that up.", False
        if not found:
            return f"I didn't find {wish.called}.", False
        if len(found) == 1:
            return await self._async_start(found[0], players), False
        found = found[:MOST_CHOICES]
        labels = _tell_apart(found)
        self.home.choices = labels
        self.home.music = {
            "asks": WHICH,
            "choices": [_given(*pair) for pair in zip(found, labels, strict=True)],
        }
        ids = tuple(state.entity_id for state in players)
        self.home.wish = replace(wish, players=ids, found=tuple(found))
        return f"Which one: {join(labels, 'or')}?", True

    async def _async_look_up(self, player: State, wish: Wish) -> list[Found]:
        """Return the one clear match, or several that are equally close."""
        entry = er.async_get(self.hass).async_get(player.entity_id)
        platform = entry.platform if entry else ""
        by = BY.match(wish.called)
        whole = await self._async_search(player, platform, wish.called, wish.kind)
        found = choose(whole, wish.called, "", wish.kind)
        if by and not (found and is_exact(found[0], wish.called)):
            # "Stand by Me" is a title, "Fern by Juno Vale" has an artist.
            title, artist = by["title"], by["artist"]
            # That is how Music Assistant wants to be asked for a song of someone.
            query = f"{artist} - {title}" if platform == "music_assistant" else title
            asked = await self._async_search(player, platform, query, wish.kind)
            found = choose([*asked, *whole], title, artist, wish.kind) or found
        return found

    async def _async_search(
        self, player: State, platform: str, query: str, kind: str
    ) -> list[Found]:
        types: Iterable[str | None] = (None,)
        if by_kind := ONE_KIND.get(platform):
            types = (by_kind[kind],) if kind in by_kind else by_kind.values()
        found: list[Found] = []
        for content_type in types:
            answer = await self.hass.services.async_call(
                "media_player",
                "search_media",
                {
                    "entity_id": player.entity_id,
                    "search_query": query,
                    **({"media_content_type": content_type} if content_type else {}),
                },
                blocking=True,
                context=self.context,
                return_response=True,
            )
            results = answer[player.entity_id].result
            found += [read for item in results if (read := _read(item, platform))]
        return found

    async def _async_start(self, found: Found, players: list[State]) -> str:
        ids = [state.entity_id for state in players]
        self.home.show(players)
        where = join_places(self.places.say(state) for state in players)
        try:
            await self.hass.services.async_call(
                "media_player",
                "play_media",
                {
                    "entity_id": ids,
                    "media_content_id": found.content_id,
                    "media_content_type": found.content_type,
                },
                blocking=True,
                context=self.context,
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Nothing played on %s: %s", ids, err)
            self.home.failed |= {state.entity_id: state for state in players}
            return f"I couldn't play {found.said} {where}."
        self.home.changed = True
        self.home.music = {"playing": ids}
        return f"Playing {found.said} {where}."

    async def async_go_on(self, wish: Wish, heard: str) -> tuple[str, bool] | None:
        """Use the answer to where or which one, or nothing if it is something else."""
        players = [s for i in wish.players if (s := self.hass.states.get(i))]
        if wish.found:
            picked = _pick(list(wish.found), _tell_apart(list(wish.found)), heard)
            return (await self._async_start(picked, players), False) if picked else None
        if EVERYWHERE.search(heard) or re.search(r"\b(all|both)\b", heard, re.I):
            return await self._async_find(wish, players)
        said = set(words(heard)) - FILLER
        meant = [s for s in players if said & set(words(self.places.name(s)))]
        exact = [s for s in meant if said >= set(words(self.places.name(s))) - FILLER]
        if len(exact or meant) != 1:
            return None
        return await self._async_find(wish, exact or meant)


def _read(item: Any, platform: str) -> Found | None:
    """Read one result of a search."""
    kind = CLASSES.get(str(item.media_class))
    if not kind or not item.can_play or not item.title:
        return None
    title, artist = item.title, ""
    if platform == "music_assistant" and kind in (SONG, ALBUM) and " - " in title:
        artist, title = title.split(" - ", 1)
    return Found(
        title,
        artist,
        kind,
        item.media_content_id,
        item.media_content_type,
        item.thumbnail,
    )


def _bare(title: str) -> list[str]:
    """Return the words of a title without "(Remastered)", or "the" before them."""
    found = words(NOISE.sub("", title)) or words(title)
    return found[1:] if found[:1] == ["the"] and len(found) > 1 else found


def is_exact(found: Found, called: str) -> bool:
    return _bare(found.title) == _bare(called)


def choose(found: list[Found], title: str, artist: str, kind: str) -> list[Found]:
    """Keep what fits what they asked for best. Empty if nothing does."""
    if artist:
        by = set(_bare(artist))
        found = [one for one in found if not one.artist or by <= set(words(one.artist))]
        if re.fullmatch(r"(some|any)?(thing|music|songs?|tracks?)", title.strip()):
            title, kind = artist, ARTIST
    if kind == GENRE:
        # Any playlist of that kind will do.
        ranked = (PLAYLIST, STATION, GENRE, ALBUM, SONG, ARTIST)
        found = sorted(
            (one for one in found if one.kind in ranked),
            key=lambda one: ranked.index(one.kind),
        )
        return found[:1]
    asked = set(_bare(title))
    groups: dict[int, list[Found]] = {}
    for one in found:
        own = set(words(f"{one.title} {one.artist}"))
        close = 3 if is_exact(one, title) else 2 if asked <= own else 0
        if close == 2 and one.kind == SONG and not asked <= set(words(one.title)):
            # A song "by Ines Marlow" is less than Ines Marlow.
            close = 1
        if close:
            groups.setdefault(close, []).append(one)
    if not groups:
        return []
    best = groups[max(groups)]
    # A song, its album and its artist can have the same name.
    if named := [one for one in best if one.kind == kind]:
        if kind in (ARTIST, ALBUM, PLAYLIST, STATION) or len(named) == len(best):
            best = named
    unique: dict[tuple[str, str], Found] = {}
    for one in best:
        key = " ".join(_bare(one.title)), one.artist.casefold()
        if one.kind not in (SONG, ALBUM):
            key = key[0], one.kind
        if key not in unique or (one.kind == kind and unique[key].kind != kind):
            unique[key] = one
    return list(unique.values())


def _tell_apart(found: list[Found]) -> list[str]:
    """Name each one by what it has that the others don't."""
    same = len({" ".join(_bare(one.title)) for one in found}) == 1
    names = []
    for one in found:
        kind = {ARTIST: "artist", STATION: "station", SHOW: "show"}.get(
            one.kind, one.kind
        )
        by = f" by {one.artist}" if one.artist else ""
        names.append(f"the {kind}{by}" if same else f"{one.title}{by}")
    return [
        name if names.count(name) == 1 else f"{name}, the {one.kind}"
        for name, one in zip(names, found, strict=True)
    ]


def _pick(found: list[Found], labels: list[str], heard: str) -> Found | None:
    """Return the one they chose, by its name, its artist, its kind or its place."""
    lowered = [label.casefold() for label in labels]
    if (said := heard.strip(" .!").casefold()) in lowered:
        return found[lowered.index(said)]
    wanted = set(words(heard))
    for at, names in enumerate(ORDER[: len(found)]):
        if wanted & set(names):
            return found[at]
    if "last" in wanted:
        return found[-1]
    wanted -= FILLER
    fits = [
        one
        for one in found
        if wanted and wanted <= set(words(f"{one.title} {one.artist} {one.kind}"))
    ]
    return fits[0] if len(fits) == 1 else None


def _given(one: Found, label: str) -> dict[str, Any]:
    return {
        "title": one.title,
        **({"artist": one.artist} if one.artist else {}),
        "kind": one.kind.split()[0],
        **({"image": one.image} if one.image else {}),
        "say": label,
    }
