"""Check what they want to play, which match is meant, and what played before.

Needs no AI. Run it inside the test home: bench.py past
"""

import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.core import State
from homeassistant.util import dt as dt_util

sys.path.insert(0, "/config")
from custom_components.havelo_command_dispatch.home import Device, Home  # noqa: E402
from custom_components.havelo_command_dispatch.listened import (  # noqa: E402
    asks_song,
    find_songs,
    read_listened,
)
from custom_components.havelo_command_dispatch.music import (  # noqa: E402
    Places,
    Song,
    join_places,
    read_song,
    say_playing,
)
from custom_components.havelo_command_dispatch.play import (  # noqa: E402
    ALBUM,
    ARTIST,
    GENRE,
    PLAYLIST,
    SONG,
    Found,
    Jukebox,
    _pick,
    _tell_apart,
    asks_to_play,
    choose,
    names_music,
    split_play,
)

dt_util.set_default_time_zone(ZoneInfo("America/Chicago"))
NOW = datetime(2026, 5, 5, 21, tzinfo=ZoneInfo("America/Chicago"))
right = total = 0


def check(name, got, wanted):
    global right, total
    total, good = total + 1, got == wanted
    right += good
    print("PASS" if good else f"FAIL {got!r} is not {wanted!r}", "|", name)


class Hass:
    """As much of Home Assistant as these need."""

    def __init__(self, states):
        self.states = {state.entity_id: state for state in states}
        self.data = {}


def player(name, state="idle", searches=True, **more):
    entity_id = "media_player." + name.lower().replace(" ", "_")
    features = 4194304 + 512 if searches else 0
    return State(
        entity_id,
        state,
        {"friendly_name": name, "supported_features": features, **more},
    )


def song(title, artist, album=""):
    return {
        "media_content_type": "music",
        "media_title": title,
        "media_artist": artist,
        "media_album_name": album,
    }


AREAS = {
    "Den Speaker": "Den",
    "Patio Speaker": "Patio",
    "Kitchen Radio": "Kitchen",
    "Kitchen Display": "Kitchen",
    "Living Room TV": "Living Room",
    "Loft Speaker": "Attic",
}


def home_with(states):
    others = [
        Device(s.entity_id, "media_player", s.name, (), AREAS.get(s.name))
        for s in states
    ]
    for name in ("Movie Night", "Baby Settle In"):
        others.append(
            Device(f"scene.{name.lower().replace(' ', '_')}", "scene", name, (), None)
        )
    lamps = [Device("light.den_lamp", "light", "Den Lamp", (), "Den")]
    return Home(lamps, others, {"Attic": ["Loft"]}, [], [], [])


STATES = [
    player("Den Speaker"),
    player("Patio Speaker"),
    player("Kitchen Radio", searches=False),
    player("Living Room TV", searches=False, device_class="tv"),
    player("Loft Speaker"),
]
HOME, HASS = home_with(STATES), Hass(STATES)


# What a player says it plays
for about, tv, wanted in (
    (song("Fern", "Juno Vale", "Glasshouse"), False, "Fern by Juno Vale"),
    ({"media_title": "Fern"}, False, "Fern"),
    ({"media_channel": "Harbor FM"}, False, "Harbor FM"),
    (
        {
            "media_channel": "Harbor FM",
            "media_title": "Fern",
            "media_artist": "Juno Vale",
        },
        False,
        "Fern by Juno Vale on Harbor FM",
    ),
    (
        {"media_series_title": "Tidewater", "media_title": "Low Water"},
        True,
        "Tidewater",
    ),
    ({"media_title": "The Long Pier"}, True, "The Long Pier"),
    ({"app_name": "Streamly"}, True, "Streamly"),
    (song("Fern", "Juno Vale"), True, "Fern by Juno Vale"),
):
    check(f"name {wanted}", read_song(about, tv).full_name, wanted)
check("nothing to name", read_song({"volume_level": 0.3}, False), None)

check(
    "one how",
    join_places(["in the Den", "in the Kitchen"]),
    "in the Den and the Kitchen",
)
check(
    "two hows",
    join_places(["in the Den", "on the Patio"]),
    "in the Den and on the Patio",
)


def now(*states):
    home = home_with(states)
    playing = [s for s in states if s.state == "playing"]
    return say_playing(
        home, list(states), playing, [s for s in states if s.state == "paused"]
    )


DEN = player("Den Speaker", "playing", **song("Night Bus", "Tamsin Reyes"))
PATIO = player("Patio Speaker", "playing", **song("Low Sun", "Field Notes"))
check("one plays", now(DEN), "Night Bus by Tamsin Reyes, in the Den.")
check(
    "two play and one is paused",
    now(DEN, PATIO, player("Kitchen Radio", "paused")),
    "Night Bus in the Den and Low Sun on the Patio. The Kitchen is paused.",
)
check(
    "two speakers in one room need their names",
    now(
        player("Kitchen Radio", "playing", **song("Fern", "Juno Vale")),
        player("Kitchen Display"),
    ),
    "Fern by Juno Vale, on Kitchen Radio.",
)
check(
    "a TV keeps its name",
    now(player("Living Room TV", "playing", device_class="tv", app_name="Streamly")),
    "Streamly on Living Room TV.",
)
check("nothing known", now(player("Den Speaker", "playing")), "Den Speaker is playing.")
check("a room's only speaker is the room", Places(HOME, STATES).name(STATES[0]), "Den")

# What they want to hear, and where
for text, wanted in {
    "play Paper Lanterns in the den": True,
    "can you play some jazz": True,
    "I want to listen to Ines Marlow": True,
    "play": False,
    "play music in the den": False,
    "play the next song": False,
    "press play on the den speaker": False,
    "play it again": False,
    "play Movie Night": False,
    "what did we play last night": False,
    "turn on the den lamp": False,
    "put on the kettle": False,
    "play the settle in sounds for the baby": False,
    "play Night Bus": True,
}.items():
    check(f"to play: {text}", asks_to_play(HOME, text), wanted)
# "Put on" can also be about a lamp or a kettle, so the AI tells first.
for text, wanted in {
    "put on Slow Harbour in the den": True,
    "throw on some Juno Vale": True,
    "put on the den lamp": False,
    "put on some music": False,
    "turn on the den speaker": False,
}.items():
    check(f"has a name to look up: {text}", names_music(HOME, text), wanted)
for text, rest, where in (
    ("play Paper Lanterns in the den", "Paper Lanterns", ["Den Speaker"]),
    ("Play Paper Lanterns in the Den please.", "Paper Lanterns", ["Den Speaker"]),
    ("in the den play Paper Lanterns", "Paper Lanterns", ["Den Speaker"]),
    ("play Toys in the Box on the patio speaker", "Toys in the Box", ["Patio Speaker"]),
    ("could you play some jazz for me", "some jazz", None),
    ("play fern in the kitchen and the den", "fern", ["Kitchen Radio", "Den Speaker"]),
    ("play Kitchen Sink", "Kitchen Sink", None),
    ("play Tidewater on the tv", "Tidewater", ["Living Room TV"]),
    ("play jazz in the loft", "jazz", ["Loft Speaker"]),
):
    box = Jukebox(HASS, HOME, text, None, None)
    meant = box.meant and [state.name for state in box.meant]
    check(f"what and where: {text}", (box.rest, meant), (rest, where))
check(
    "one part for the lights, one for the music",
    split_play(HOME, "dim the lights in the den and play some jazz"),
    ["dim the lights in the den", "play some jazz in the Den"],
)
check("one title with a verb in it", split_play(HOME, "play stop and stare"), [])


def found(title, artist="", kind=SONG):
    return Found(title, artist, kind, f"{kind}:{title}:{artist}", "music")


SALT = [
    found("The Saltwater", "Ada Quill"),
    found("Saltwater", "The Halvorsens"),
    found("Saltwater", "The Halvorsens"),
    found("Saltwater", "Field Notes"),
    found("Saltwater Radio", kind=PLAYLIST),
]
QUEEN = [
    found("Juno Vale", kind=ARTIST),
    found("Juno Vale", "Juno Vale", ALBUM),
    found("Juno Vale", "Nobody"),
]
for name, got, wanted in (
    ("one of each artist", choose(SALT[1:], "saltwater", "", SONG), [SALT[1], SALT[3]]),
    ("of that artist", choose(SALT, "saltwater", "the halvorsens", SONG), [SALT[1]]),
    ("the playlist", choose(SALT, "saltwater radio", "", PLAYLIST), [SALT[4]]),
    ("an artist before a song", choose(QUEEN, "juno vale", "", ARTIST), [QUEEN[0]]),
    (
        "a remaster is the same song",
        choose([found("Fern (Remastered 2011)", "Juno Vale")], "fern", "", SONG)[
            0
        ].artist,
        "Juno Vale",
    ),
    ("nothing like it", choose(SALT, "glasshouse", "", SONG), []),
    ("something by someone", choose(QUEEN, "something", "Juno Vale", SONG), [QUEEN[0]]),
    (
        "a kind of music",
        choose(
            [found("Jazz", "X"), found("Jazz for Dinner", kind=PLAYLIST)],
            "jazz",
            "",
            GENRE,
        )[0].title,
        "Jazz for Dinner",
    ),
):
    check(f"choose {name}", got, wanted)
TWO = [SALT[1], SALT[3]]
LABELS = _tell_apart(TWO)
check(
    "told apart by artist",
    LABELS,
    ["the song by The Halvorsens", "the song by Field Notes"],
)
check(
    "told apart by name",
    _tell_apart([SALT[1], SALT[4]]),
    ["Saltwater by The Halvorsens", "Saltwater Radio"],
)
for heard, wanted in {
    "the song by Field Notes": TWO[1],
    "field notes": TWO[1],
    "the first one": TWO[0],
    "the Halvorsens one please": TWO[0],
    "the last one": TWO[1],
    "turn off the lights": None,
}.items():
    check(f"pick: {heard}", _pick(TWO, LABELS, heard), wanted)

# Questions about what played
for text, wanted in {
    "what did we listen to last night": True,
    "what was playing in the den at 8": True,
    "what songs played yesterday": True,
    "who did we listen to the most this week": True,
    "what was the last song": True,
    "what did we watch last night": True,
    "did we listen to Juno Vale yesterday": True,
    "when did we last play Paper Lanterns": True,
    "did anyone watch Tidewater last night": True,
    "what was on the radio yesterday morning": True,
    "who was singing in the den at 8 last night": True,
    "what's playing": False,
    "what song is this": False,
    "play the song from last night": False,
    "was the den lamp on last night": False,
    "who turned off the tv": False,
    "was the tv on last night": False,
}.items():
    check(f"played before: {text}", bool(read_listened(HOME, text, NOW)), wanted)


for text, wanted in {
    "who sings the song on the patio": True,
    "who is this by": True,
    "which album is this": True,
    "which song is the best one ever": False,
    "who made the lights so bright": False,
    "play the song on the patio": False,
}.items():
    check(f"plays now: {text}", asks_song(HOME, text), wanted)


def row(minute, state, entity_id="media_player.den_speaker", **about):
    when = NOW + timedelta(minutes=minute)
    return State(entity_id, state, about, last_changed=when, last_updated=when)


def songs(rows, among=("media_player.den_speaker",)):
    ends = NOW + timedelta(hours=1)
    return [
        (one.song.title, round(one.length.total_seconds() / 60, 1), one.players)
        for one in find_songs(rows, NOW, ends, among)
    ]


DEN_ID, PATIO_ID = ("media_player.den_speaker",), ("media_player.patio_speaker",)
FERN, MOSS, HAY = (song(name, "Juno Vale") for name in ("Fern", "Moss", "Hay"))
check("a player that was never on", songs([]), [])
check(
    "one song after another",
    songs([row(0, "playing", **FERN), row(4, "playing", **MOSS), row(7, "idle")]),
    [("Fern", 4, DEN_ID), ("Moss", 3, DEN_ID)],
)
check(
    "skipped within 30 seconds",
    songs([row(0, "playing", **FERN), row(0.3, "playing", **MOSS), row(4, "idle")]),
    [("Moss", 3.7, DEN_ID)],
)
check(
    "paused for a while",
    songs(
        [
            row(0, "playing", **FERN),
            row(1, "paused", **FERN),
            row(5, "playing", **FERN),
            row(7, "off"),
        ]
    ),
    [("Fern", 3, DEN_ID)],
)
check(
    "it already played",
    songs([row(-3, "playing", **FERN), row(2, "off")]),
    [("Fern", 2, DEN_ID)],
)
check("it still plays", songs([row(50, "playing", **FERN)]), [("Fern", 10, DEN_ID)])
TOGETHER = {**HAY, "group_members": [*DEN_ID, *PATIO_ID]}
check(
    "speakers that play together are told once",
    songs([row(0, "playing", **TOGETHER), row(4, "off")], (*DEN_ID, *PATIO_ID)),
    [("Hay", 4, (*DEN_ID, *PATIO_ID))],
)
check(
    "and not by the second one",
    songs(
        [row(0, "playing", *PATIO_ID, **TOGETHER), row(4, "off", *PATIO_ID)],
        (*DEN_ID, *PATIO_ID),
    ),
    [],
)
check("only a part of it", Song("Fern", kind="app").name, "Fern")

print(f"=== {right} of {total} about music")
sys.exit(right != total)
