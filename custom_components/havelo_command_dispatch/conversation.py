"""The Havelo Command Dispatch conversation agent."""

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from typing import Any

import aiohttp
from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import intent
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import to_do
from .actions import (
    ALL_OFF,
    DOMAINS,
    HERE,
    WHOLE_HOME,
    add_named,
    async_run,
    close_devices,
    drop_excepted,
    drop_left_alone,
    drop_unasked_lights,
    exceptions,
    rooms_of,
    settle_conflicts,
    settle_rooms,
)
from .cameras import PERSON
from .comings import async_say_comings, say_who_is_home
from .comparing import WORDS, compare, compare_with_then, way_of
from .const import CONF_MODEL, CONF_URL
from .forms import (
    ACTIVITY,
    AHEAD,
    ALL_OF_IT,
    ALL_OF_THEM,
    ATE,
    BUY,
    CALENDAR,
    CAMERA,
    CHAT,
    CLOCK,
    COMMANDS,
    DO,
    DOMAIN_KINDS,
    DONE,
    DOWN,
    ELSE,
    FITS,
    FITTING,
    FROM_YOU,
    HAPPENED,
    MEANS,
    MOVES_DOOR,
    NO_ROOM,
    NONE_OF_THESE,
    PICK,
    POINTS_BACK,
    READING,
    ROOM,
    SHOWS,
    SIMPLE,
    SLIGHTLY,
    SMALL_TALK,
    STATE_WORDS,
    THING,
    UP,
    USED_UP,
    WEATHER,
    WHICH,
    WIDE,
    about_door,
    asks_ahead,
    asks_calendar,
    asks_something,
    asks_then_does,
    asks_weather,
    changes_calendar,
    fits_schema,
    has_more_parts,
    is_one,
    is_question,
    is_several,
    kinds_in,
    listed,
    may_be_one,
    may_mean_some,
    may_name_place,
    moves_door,
    names_unknown,
    needs_schema,
    needs_wide,
    note_schema,
    opening,
    pick_schema,
    plans_ahead,
    play_schema,
    questions_and_commands,
    room_schema,
    schema,
    settle_kinds,
    split_doors,
    thing_schema,
    tidy,
    waits,
    waits_on_weather,
    which_schema,
)
from .happened import (
    ASLEEP,
    UNSURE,
    Teller,
    async_find_trip,
    guess_missed,
    read_missed,
    without_trip,
)
from .home import COMMON, KINDS, Device, Home, words
from .listened import (
    ASKS_WHAT,
    SOUND,
    Listened,
    Listener,
    asks_song,
    listened,
    read_listened,
)
from .looking_back import (
    as_said,
    async_answer_number,
    async_answer_times,
    async_draw_last,
    say_amount,
)
from .ollama import NonsenseError, async_chat, async_unload
from .others import Others, about_music, busy_players, is_tv, join, the
from .over_time import (
    OUTSIDE_AIR,
    Asked,
    Source,
    ask,
    asks_number,
    compares_with_other,
    from_device,
    is_about_nothing,
    measure_of,
    measure_of_room,
    questions,
    source_elsewhere,
    source_of,
)
from .past import (
    ONLY_NOW,
    asks_past,
    async_add_time,
    each_named,
    is_on,
    only_lock,
    show_locks,
    wants_on,
)
from .periods import is_during, is_unread, past_period
from .play import KINDS as PLAY_KINDS
from .play import (
    NONE_CAN,
    NOT_PLAYED,
    PLAYS,
    Jukebox,
    Wish,
    asks_to_play,
    names_music,
    split_play,
)
from .readings import (
    ALARM,
    FULL,
    LOW,
    MOST_AT_ONCE,
    alarms,
    are_sides,
    as_it_is,
    find,
    is_part,
    is_same_kind,
    levels_of,
    low_batteries,
    of_kind,
    only_of_kind,
    other_kind,
    owners,
    say,
    say_each,
)
from .watching import CAMERA as SAYS_CAMERA
from .watching import Watcher, chosen, kind_in, look_for, read_look
from .whereabouts import find_car_locks, say_where
from .why import Reasoner, Why, read_why

_LOGGER = logging.getLogger(__name__)

# Home Assistant's looser matcher drops words it doesn't know and acts on the rest, so
# it is only trusted when a command has no other words than these and names of rooms.
UNDERSTOOD = set(
    "turn switch put set make get on off up down open close shut raise lower the a all every my"
    " our in at of to for please can could would will you me light lamp shade blind curtain fan"
    " window tv television speaker music song track volume pause play resume stop start next"
    " previous skip mute unmute timer cancel color colour brightness white black red orange"
    " yellow green blue purple brown pink turquoise vacuum dock return activate scene run".split()
)
THINGS = {
    "thermostat": "a thermostat for heating and cooling",
    "humidifier": "a humidifier",
    "TV or speaker": "a TV or speaker that plays, pauses and changes volume",
    "vacuum": "a robot vacuum",
    "list": "a shopping list and to-do lists",
}
# Small talk changes nothing, so it must never say that it did or will.
CLAIMS = re.compile(
    r"\bI(['’]ll| will|['’]ve| have|['’]m| am) (just |now |already )?(set|turn|switch|text"
    r"|send|sent|call|add|order|play|open|clos|lock|unlock|remind|start|stop|book|email"
    r"|let (her|him|them|your)|do(ing|ne)? (that|it)|take care|taken care)",
    re.IGNORECASE,
)
# Home Assistant only knows what it paused itself, and would start every player.
RESUMES = re.compile(
    r"^\W*(please )?(resume|unpause|continue|keep playing)\b", re.IGNORECASE
)
FORECAST = re.compile(
    r"\b(weather|forecast|umbrella|rain(ing|y)?|snow(ing|y)?)\b", re.IGNORECASE
)
PLEASE = re.compile(r"\W*\bplease\b\W*", re.IGNORECASE)
GREETING = re.compile(
    r"^\W*(hi|hello|hey|good (morning|afternoon|evening))( there)?\W*$", re.IGNORECASE
)
THANKS = re.compile(r"^\W*(ok(ay)?\W+)?(thanks|thank you)\b", re.IGNORECASE)
WHAT_CAN_YOU_DO = re.compile(
    r"\bwhat (all )?(can|do) you (do|control|help)\b", re.IGNORECASE
)
CANNOT = "I can't do that yet."
YES = re.compile(
    r"^\W*(yes|yeah|yep|yup|ok(?:ay)?|sure|please|do it|go ahead|correct|that['’]?s (it|right|the one))\b(\W+\w+){0,2}\W*$",
    re.IGNORECASE,
)
NO = re.compile(
    r"^\W*(no|nope|nah|never ?mind|forget (it|about it)|cancel|don['’]?t( bother)?)(\W+(thanks?|thank you|never ?mind|forget it))?\W*$",
    re.IGNORECASE,
)
# Not an answer to "Which room?". Speech recognition can hear one in the end of a
# question that was spoken aloud.
SOUNDS = re.compile(
    r"^\W*((yes|yeah|yep|yup|ok(ay)?|right|alright|sure|well|so|oh|ah|a?ha|uh|um|er|huh"
    r"|h?m+|mhm)\b\W*)+$",
    re.IGNORECASE,
)
NOT_HEARD = "I didn't catch that. Ask me again."
NOT_FOUND = "I can't find that. It may not be exposed to Assist in Home Assistant."
MINE = re.compile(r"\b(my|our|his|her|their)\b", re.IGNORECASE)
# "I fed the dog, turn off the light" has more to do than what was done.
THEN_DO = re.compile(rf"(,|;|\.|\b(and|so|then))\s.*{COMMANDS.pattern}", re.IGNORECASE)
SAYS_SELF = re.compile(r"\b(i|we|me|us)\b|\b(i|we)['’]", re.IGNORECASE)
NO_VERB = re.compile(
    r"^\W*(the|my|our|his|her|their)\b(?!.*\b(on|off|up|down)\W*$)"
    r"(?!.*\b(is|are|was|were|gets?|needs?|feels?|seems?|looks?)\b)",
    re.IGNORECASE,
)
IS_IT = re.compile(r"^\W*(is|are|did|has|have)\b", re.IGNORECASE)
TELL_ME = re.compile(r"\b(tell me|let me know)\b", re.IGNORECASE)
# What people say around the name when they answer "Which one?".
AROUND_A_NAME = set(
    "the my our a that this one 1 in on at of by it its i mean meant think is"
    " uh um oh please just both and room".split()
)
NO_DOORS = "I can't open, close or lock doors."
ROOM_DONE = re.compile(r"(Turned (?:on|off)) the (?:lights|fans)")
CANNOT_REST = "I can't do the rest yet."
# "Warm up the car" doesn't need to know which room that is.
VEHICLES = set(words("car truck van suv vehicle motorcycle"))
NOTHING_TO_DO = "Okay, I haven't changed anything."
NO_CLOCK = "I don't know when that was. Ask with the time, like from 9 AM to 5 PM."
# What can be turned off right after asking which of them are on.
KIND_NAMES = {*KINDS.values(), "TV or speaker", "humidifier", "thermostat"}
NONSENSE = (
    "The AI stopped making sense, so I'm restarting it. Ask me again in a minute."
)
NO_CALENDAR = "I can't see a calendar. Expose one to Assist in Home Assistant first."
ONLY_READS = "I can only read the calendar, not change it."
NO_CAMERAS = "I can't see a camera. Expose one to Assist in Home Assistant first."
NOT_WATCHED = "I can't find a camera for that."
NO_WEATHER = "I can't see the weather. Expose a weather entity to Assist in Home Assistant first."
OUTDOORS = re.compile(r"\b(outside|outdoors?|out)\b", re.IGNORECASE)
STALE_AIR = re.compile(
    r"\b(smell\w*|stink\w*|stuffy|musty|damp|steam\w*|humid|air(ing)?( it)? out|fumes|smok\w+)\b",
    re.IGNORECASE,
)
# "Don't touch the lights" and "leave the fan alone", with nothing else to do.
CHANGES_NOTHING = re.compile(
    r"^\W*((please|just|no|nah|okay|ok|oh|hey|so|wait|actually|(can|could) you) )*"
    r"(leave (?!.*\b(turn|switch|shut|close|open|dim|set)\b).*\b(alone|be|as (they|it) (are|is))"
    r"|(don['’]?t|do not|never) (touch|turn|switch|change|open|close|shut|move)\b[^,;]*)\W*(please)?\W*$",
    re.IGNORECASE,
)
CHAT_PROMPT = (
    "Now answer what I said in one or two short spoken "
    "sentences, without JSON, lists, markdown or emoji. You cannot control devices, play "
    "media, set timers or look anything up, and you don't know live information such "
    "as news or weather. If they ask for one of those, say you can't do that. Never "
    "say you did something."
)


@dataclass
class Waiting:
    """A request that needs an answer first."""

    text: str
    # What to do when the answer is yes.
    offer: str = ""
    # The unknown room that the answer replaces.
    place: str = ""
    # What to play, once they say where or which one.
    wish: Wish | None = None

    def answered(self, home: Home, heard: str) -> str:
        """Put the answer in the request."""
        if self.offer and YES.match(heard):
            return self.offer
        # Something else entirely, instead of an answer.
        if COMMANDS.search(heard) and kinds_in(heard):
            return heard
        if self.place:
            room = re.sub(r"^\W*((in|it['’]?s|i mean|i meant|the|my) )*", "", heard)
            # "The box room one" is the box room, but some homes have a "Bedroom 1".
            rooms = [words(name) for name in home.rooms]
            if [{"one": "1"}.get(word, word) for word in words(room)] not in rooms:
                room = re.sub(r"\W+(ones?|1)\W*$", "", room)
            place = rf"\b((the|my|our) )?{re.escape(self.place)}(?!\w)"
            return re.sub(place, lambda _: f"the {room}", self.text, flags=re.I)
        return f"{self.text}, {heard}"


def _targets(states: Iterable[State]) -> list[intent.IntentResponseTarget]:
    """Name devices the way Home Assistant's own answers do."""
    kind = intent.IntentResponseTargetType.ENTITY
    return [
        intent.IntentResponseTarget(name=state.name, type=kind, id=state.entity_id)
        for state in states
    ]


def _name_devices(response: intent.IntentResponse) -> None:
    """Say which devices where Home Assistant's own answer leaves that out."""
    states = response.matched_states
    if not response.success_results:
        response.success_results = _targets(states)
    # It says "the fans" for a room's only fan.
    speech = response.speech.get("plain", {}).get("speech", "")
    if len(states) == 1 and (done := ROOM_DONE.fullmatch(speech)):
        response.async_set_speech(f"{done[1]} {states[0].name}.")


def _only_names(home: Home, heard: str) -> bool:
    """Whether this can only be an answer, such as "the living room one"."""
    known = {word for room in home.rooms for word in home.room_words(room)}
    for device in (*home.devices, *home.others):
        known.update(words(" ".join((device.name, *device.aliases))))
    return bool(said := set(words(heard))) and said <= known | AROUND_A_NAME


def _is_asked(action: dict[str, Any], text: str) -> bool:
    """Whether a check is about what they said, and not the nearest thing there is."""
    if action["what"] == "sensor":
        measure = words(action.get("measure") or "")
        return is_one(action) or bool(set(measure) & set(words(text)))
    return is_one(action) or action["what"] not in (*SIMPLE, "everything")


def _has_time(home: Home) -> bool:
    """Whether the answer is a time already, like that of the last self-test."""
    return any(
        state.attributes.get("device_class") == "timestamp"
        for state in home.shown.values()
    )


def _asks_what_played(text: str, states: list[State]) -> bool:
    """Whether the AI took this for a question about music or a TV, and it is over."""
    return bool(states) and all(
        state.domain == "media_player"
        and bool(ASKS_WHAT.search(text) or SOUND.search(text))
        for state in states
    )


def _repeats(
    home: Home,
    text: str,
    actions: list[dict[str, Any]],
    action: dict[str, Any],
    one: dict[str, Any],
) -> bool:
    """Whether what was asked of one device is only asked of its room again."""
    kinds = {one["what"], *kinds_in(one.get("device") or "")}
    if action["what"] not in kinds or action["do"] != one["do"]:
        return False
    # "Telly off, and the music off in the kitchen" is about two places, unless the
    # kitchen is only there for something else.
    places = set(action.get("where") or ()) - set(one["where"])
    places -= rooms_of(actions, action)
    return not one["where"] or not any(home.points_to(text, r) for r in places)


class UnsureError(Exception):
    """Something has to be asked before anything is done."""

    def __init__(self, speech: str, *, offer: str = "", place: str = "") -> None:
        """Keep the question, and what its answer changes."""
        super().__init__(speech)
        self.speech, self.offer, self.place = speech, offer, place


def _may_be_place(text: str, place: str) -> bool:
    """Whether the AI quoted a place, and not something else they said."""
    # "The whole street can see in" isn't a room.
    long = len(set(words(place)) - {"the", "my", "our", "in", "of"}) > 3
    return bool(place) and place in text.lower() and not (kinds_in(place) or long)


def _unknown(place: str) -> UnsureError:
    return UnsureError(f"I don't know where {_the(place)} is. Which room?", place=place)


def _the(place: str) -> str:
    """Put "the" before a place that has no word like it yet."""
    taken = ("the ", "my ", "our ", "your ", "his ", "her ", "their ", "where ")
    return place if place.startswith(taken) or "'" in place else f"the {place}"


def _asks_how_it_was(home: Home, text: str, away: bool = False) -> Asked | None:
    """Read a question about the past, unless it is something to do."""
    does = COMMANDS.search(TELL_ME.sub("", text)) or waits(text)
    if does and not is_question(text):
        return None
    return ask(
        text,
        dt_util.now(),
        inside=bool(home.rooms_in(text) or home.rooms_called(text)),
        named=bool(find(home, text)),
        away=away,
    )


def _names_other_time(text: str, now: datetime) -> bool:
    """Whether "during my shift" says when, which no one knows here."""
    if not is_question(text) or ASLEEP.search(text) or without_trip(text, now)[1]:
        return False
    return is_during(past_period(text, now)[1])


def _two_days(asked: Asked) -> tuple[Asked, Asked] | None:
    """Return both days of "how does today compare to yesterday"."""
    other = asked.period
    if not other or not other.than or way_of(asked.text):
        return None
    period, about = past_period(asked.about, dt_util.now())
    if not period or period.at or period.start == other.start:
        return None
    return (
        replace(asked, about=about, period=period),
        replace(asked, about=about, period=replace(other, than=False)),
    )


def _places(sources: list[Source], values: list[float]) -> list[tuple[str, float]]:
    """Name what a number was measured at: "the Nursery", or "outside"."""
    names = (s.place.strip() or s.room or s.state.name for s in sources)
    return list(zip(names, values, strict=True))


def _compare_then(asked: Asked, sources: list[Source], numbers: list[float]) -> str:
    """Answer which was warmer, from the numbers that are said after it."""
    units = {source.unit for source in sources}
    measure = measure_of(asked.text)
    if len(numbers) != len(sources) or len(units) != 1 or not measure:
        return ""
    unit = units.pop()
    if not asked.period or not asked.period.than:
        usual = "" if asked.period and asked.period.at else " on average"
        return compare(asked.text, measure, unit, _places(sources, numbers), usual)
    current = sources[0].read(sources[0].state)
    if len(sources) > 1 or current is None:
        return ""
    current = as_said(current, unit)
    return compare_with_then(asked.text, measure, unit, current, numbers[0])


def _resumes_media(text: str) -> bool:
    """Whether this only asks to go on playing what was paused."""
    return bool(
        RESUMES.search(text)
        and (kinds_in(text) == {"TV or speaker"} or len(words(text)) == 1)
        and not is_several(text)
    )


def _only_plays(actions: list[dict[str, Any]]) -> bool:
    wanted = {(action["what"], action["do"]) for action in actions}
    return wanted == {("TV or speaker", "play")}


OWN_SUBJECT = re.compile(
    r"\S\W+(?:i|we|he|she|they|there)(?:['’]\w+)? \w+|\b(?:i|we|he|she|they|it|there)['’]\w+\b",
    re.IGNORECASE,
)
IN_A_TIME = re.compile(
    r"\b(?:in|after)\b(?=[^,;.]*\b(?:second|minute|hour)s?\b)", re.IGNORECASE
)
THOUGHTS = re.compile(r"[,;.]|\b(?:because|since|so|as|before)\b", re.IGNORECASE)
POLITE = re.compile(r"\b(please|thanks|thank|you|okay)\b", re.IGNORECASE)
LIST_SENTENCES = {
    "HassListAddItem": "add",
    "HassShoppingListAddItem": "add",
    "HassListCompleteItem": "remove",
    "HassShoppingListCompleteItem": "remove",
}
MORE_ITEMS = re.compile(r"[,&+]|\b(and|plus)\b", re.IGNORECASE)


def _tells_when(home: Home, before: str) -> bool:
    """Whether a time belongs to something else: "warm up the car, we leave in ten minutes"."""
    if OWN_SUBJECT.search(before):
        return True
    *command, last = [part for part in THOUGHTS.split(before) if part.strip()] or [""]
    if not command or len(words(last)) < 2 or POLITE.search(last):
        return False
    about_home = kinds_in(last) or home.rooms_in(last) or POINTS_BACK.search(last)
    return not (about_home or COMMANDS.search(last) or ALL_OF_IT.search(last))


def _is_left_to_us(
    home: Home, text: str, listed: list[dict[str, Any]], result: Any
) -> bool:
    """Skip what Home Assistant leaves to other AI agents, and what it misreads."""
    name = result.intent.name
    if "conversation_command" in result.entities:
        return _tells_when(home, IN_A_TIME.split(text)[0])
    # It adds what is on the list already once more, and "milk and eggs" as one thing.
    if (do := LIST_SENTENCES.get(name)) and home.has("todo"):
        said = {key: str(slot.value) for key, slot in result.entities.items()}
        if not MORE_ITEMS.search(said["item"]):
            named = {"device": said["name"]} if "name" in said else {}
            listed.append({"what": "list", "do": do, "items": [said["item"]], **named})
        return True
    # It takes "turn the lights way down" for the volume.
    return name in (intent.INTENT_GET_STATE, "HassMediaSearchAndPlay") or (
        "Volume" in name and kinds_in(text) != {"TV or speaker"}
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the agent."""
    async_add_entities([CommandDispatchAgent(entry)])


class CommandDispatchAgent(conversation.ConversationEntity):
    """Home Assistant first, then a small AI that can only fill in a form."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    def __init__(self, entry: ConfigEntry) -> None:
        """Remember where the AI is."""
        self._url: str = entry.data[CONF_URL]
        self._model: str = entry.data[CONF_MODEL]
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(entry.domain, entry.entry_id)},
            name=entry.title,
            model=self._model,
            entry_type=dr.DeviceEntryType.SERVICE,
        )
        self._waiting: dict[str, Waiting] = {}

    @property
    def supported_languages(self) -> list[str]:
        """Return the only language the replies and the checks are written in."""
        return ["en"]

    async def async_added_to_hass(self) -> None:
        """Load the model now, so the first request doesn't wait for it."""
        await super().async_added_to_hass()
        self._async_warm_up_soon()

    def _async_warm_up_soon(self, reload: bool = False) -> None:
        self.platform.config_entry.async_create_background_task(
            self.hass, self._async_warm_up(reload), "havelo_command_dispatch_warm_up"
        )

    async def _async_warm_up(self, reload: bool) -> None:
        home = Home.async_read(self.hass)
        try:
            if not reload:
                try:
                    await self._async_fill_in(home, "hello")
                    return
                except NonsenseError as err:
                    _LOGGER.warning("%s wrote %r", self._model, str(err))
            await async_unload(self.hass, self._url, self._model)
            await self._async_fill_in(home, "hello")
        except (
            aiohttp.ClientError,
            TimeoutError,
            KeyError,
            ValueError,
            NonsenseError,
        ) as err:
            _LOGGER.warning("Couldn't load %s: %s", self._model, err)

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
    ) -> conversation.ConversationResult:
        """Answer one request."""
        waiting = self._waiting.pop(chat_log.conversation_id, None)
        home = Home.async_read(self.hass)
        home.asker = user_input.context.user_id
        heard = tidy(user_input.text)
        resumes = _resumes_media(heard)
        # Home Assistant would open a door that is called by its full name.
        door = about_door(heard) or home.names_door(heard)
        # A plain sentence about a list doesn't need the AI.
        listed: list[dict[str, Any]] = []
        exact = not (
            # Home Assistant takes "the living room one" for a brightness of 1%.
            ((waiting or "one" in words(heard)) and _only_names(home, heard))
            or resumes
            or door
            or SLIGHTLY.search(heard)
            or asks_ahead(home, heard)
            or self._spares_tv(home, user_input)
            or (waiting and waiting.wish)
        )
        if exact and (
            response := await conversation.async_handle_intents(
                self.hass,
                user_input,
                chat_log,
                intent_filter=partial(_is_left_to_us, home, user_input.text, listed),
            )
        ):
            _LOGGER.debug("%s: Home Assistant's own sentence", heard)
            _name_devices(response)
            speech = response.speech.get("plain", {}).get("speech", "")
            chat_log.async_add_assistant_content_without_tools(
                conversation.AssistantContent(
                    agent_id=user_input.agent_id, content=speech
                )
            )
            return conversation.ConversationResult(
                response=response, conversation_id=chat_log.conversation_id
            )
        if exact and not listed and self._is_plain(home, heard):
            result = await conversation.async_converse(
                self.hass,
                user_input.text,
                chat_log.conversation_id,
                user_input.context,
                user_input.language,
                conversation.HOME_ASSISTANT_AGENT,
                user_input.device_id,
                user_input.satellite_id,
            )
            kind = result.response.response_type
            # An answer to something that wasn't a question is a misreading.
            answers = kind is intent.IntentResponseType.QUERY_ANSWER
            if kind is not intent.IntentResponseType.ERROR and (
                not answers or is_question(heard)
            ):
                _LOGGER.debug("%s: Home Assistant's looser match", heard)
                _name_devices(result.response)
                return result

        text = waiting.answered(home, heard) if waiting else heard
        asks, question, failed = False, None, True
        try:
            if waiting and NO.match(heard):
                speech = "Okay, never mind."
            elif SOUNDS.match(heard) and not (waiting and waiting.offer):
                speech = NOT_HEARD
            elif listed:
                here = self._room_of(user_input)
                outcome = await async_run(
                    self.hass, home, listed[-1:], text, user_input.context, here
                )
                speech, asks = " ".join(outcome.said), outcome.asks
            elif found := await self._async_play_on(home, waiting, heard, user_input):
                speech, asks = found
            else:
                speech, asks = await self._async_answer(home, text, user_input)
            failed = False
        except UnsureError as unsure:
            speech, asks, question, failed = unsure.speech, True, unsure, False
        except TimeoutError:
            _LOGGER.warning("The AI server took too long to answer")
            speech = "The AI took too long to answer. Ask me again in a minute."
        except aiohttp.ClientError as err:
            _LOGGER.warning("The AI server didn't answer: %s", err)
            speech = "The AI server isn't answering."
        except NonsenseError as err:
            _LOGGER.warning("%s wrote %r", self._model, str(err))
            self._async_warm_up_soon(reload=True)
            speech = NONSENSE
        except (KeyError, TypeError, ValueError) as err:
            _LOGGER.warning("The AI's answer couldn't be used: %s", err)
            speech = "Sorry, I didn't understand that."
        if asks:
            self._waiting[chat_log.conversation_id] = Waiting(
                home.restated or text,
                question.offer if question else home.offer,
                question.place if question else "",
                home.wish,
            )

        chat_log.async_add_assistant_content_without_tools(
            conversation.AssistantContent(agent_id=user_input.agent_id, content=speech)
        )
        response = intent.IntentResponse(language=user_input.language)
        # For apps that show more than the words. Voice devices leave it out.
        extra: dict[str, Any] = {}
        if asks and home.choices:
            extra["choices"] = list(dict.fromkeys(home.choices))
        if home.events:
            extra["events"] = home.events
        if home.todo:
            extra["todo"] = home.todo
        if home.history:
            extra["history"] = home.history
        if home.activity:
            extra["activity"] = home.activity
        if home.cause:
            extra["cause"] = home.cause
        if home.music:
            extra["music"] = home.music
        response.async_set_speech(speech, extra_data=extra or None)
        # Not async_set_states: Home Assistant can answer that with only a beep.
        response.async_set_results(
            _targets((home.shown or home.unchanged).values()),
            _targets(home.failed.values()),
        )
        if failed:
            response.async_set_error(
                intent.IntentResponseErrorCode.FAILED_TO_HANDLE, speech
            )
        return conversation.ConversationResult(
            response=response,
            conversation_id=chat_log.conversation_id,
            continue_conversation=asks,
        )

    async def _async_answer(
        self, home: Home, text: str, user_input: conversation.ConversationInput
    ) -> tuple[str, bool]:
        """Handle a request, and look in the past if it asks about that."""
        parts = questions_and_commands(home, text)
        if len(parts) == 1:
            parts = questions(text, dt_util.now())
        if len(parts) > 1:
            return await self._async_each(home, parts, user_input)
        if both := asks_then_does(text):
            return await self._async_ask_then_do(home, *both, user_input)
        now, before = dt_util.now(), home.shown
        home.shown, home.among, home.changed = {}, {}, False
        try:
            if is_question(text) and (found := only_lock(self.hass, home, text)):
                return found, False
            missed = read_missed(home, text, now)
            asked = None if missed else _asks_how_it_was(home, text)
            looks_back = missed or asked or HAPPENED.search(text)
            if looks_back and _names_other_time(text, now):
                return NO_CLOCK, False
            if missed:
                teller = Teller(self.hass, home, missed, text)
                return await teller.async_answer(), False
            if found := await self._async_while_out(home, text, user_input):
                return found
            if found := await async_say_comings(self.hass, home, text):
                return found, False
            if found := say_who_is_home(self.hass, home, text):
                return found, False
            if look := read_look(self.hass, home, text, now):
                watcher = Watcher(self.hass, home, look, text)
                return await watcher.async_answer(), False
            if is_question(text) and (found := say_where(self.hass, home, text)):
                return found, False
            told = not (is_question(text) or THEN_DO.search(text))
            if told and to_do.SAYS_DONE.search(text):
                teller = Others(
                    self.hass, home, {"do": "check"}, text, user_input.context, None
                )
                if found := await teller.async_done():
                    return found, False
            about, away = without_trip(text, now)
            why = read_why(home, about if away else text, now)
            if why and away:
                trip = await async_find_trip(self.hass, home, away)
                if not trip.period:
                    return trip.lead, False
                why = replace(why, period=trip.period)
            if why and (found := await self._async_reason(home, why, user_input)):
                return found
            asks_it = is_question(text) or not COMMANDS.search(text)
            if heard := read_listened(home, text, now):
                return await self._async_listen(home, heard, user_input), False
            if asked and not asks_calendar(text):
                return await self._async_look_back(home, asked, user_input)
            if found := self._compare_now(home, text, user_input):
                return found, False
            past = asks_it and asks_past(text)
            if past and (several := each_named(self.hass, home, text)):
                home.show(several)
                said = await async_add_time(self.hass, home, text, "", each=True)
                if said and not said.startswith(ONLY_NOW):
                    return said.strip(), False
                home.shown = {}
            # "Is it locked" isn't about whether the door is closed.
            of_lock = past or (IS_IT.search(text) and not has_more_parts(text))
            speech, asks = of_lock and self._show_locks(home, text), False
            if not speech:
                speech, asks = await self._async_act(home, text, user_input)
            shows = home.shown or home.among
            if home.changed:
                return speech, asks
            if why and shows and not asks:
                # The words didn't say what it is about, but the AI knew.
                found = await Reasoner(self.hass, home, why).async_answer(speech)
                return found or (speech, False)
            if home.look or home.missed:
                speech = await self._async_watch(home, text, speech)
            elif past and _asks_what_played(text, list(shows.values())):
                heard = listened(text, now)
                return await self._async_listen(home, heard, user_input), False
            elif past and shows and not (home.events or _has_time(home)):
                speech = await async_add_time(self.hass, home, text, speech)
                await async_draw_last(self.hass, home)
        finally:
            home.shown = before | home.shown
        return speech, asks

    async def _async_listen(
        self, home: Home, asked: Listened, user_input: conversation.ConversationInput
    ) -> str:
        """Say what played before."""
        if is_during(asked.about):
            return NO_CLOCK
        if is_unread(asked.about):
            return UNSURE
        here = self._room_of(user_input)
        home.shown = {}
        return await Listener(self.hass, home, asked, here).async_answer()

    async def _async_play_on(
        self,
        home: Home,
        waiting: Waiting | None,
        heard: str,
        user_input: conversation.ConversationInput,
    ) -> tuple[str, bool] | None:
        """Play what they asked for, now that they say where or which one."""
        if not (waiting and waiting.wish):
            return None
        jukebox = Jukebox(self.hass, home, heard, user_input.context, None)
        return await jukebox.async_go_on(waiting.wish, heard)

    async def _async_play(
        self,
        home: Home,
        text: str,
        user_input: conversation.ConversationInput,
        here: str | None,
        sure: bool = True,
    ) -> tuple[str, bool] | None:
        """Play what they named, or nothing if they may mean something else."""
        jukebox = Jukebox(self.hass, home, text, user_input.context, here)
        if not jukebox.able:
            return (NONE_CAN, False) if sure else None
        answer = await self._async_ask(
            home, jukebox.question, play_schema(*PLAY_KINDS, NOT_PLAYED)
        )
        if not sure and answer["kind"] == NOT_PLAYED:
            return None
        return await jukebox.async_play(answer["called"], answer["kind"])

    async def _async_ask_then_do(
        self,
        home: Home,
        question: str,
        command: str,
        user_input: conversation.ConversationInput,
    ) -> tuple[str, bool]:
        """Answer "which lights are on", and turn off the ones that are."""
        speech, asks = await self._async_answer(home, question, user_input)
        found = [
            state
            for state in home.shown.values()
            if wants_on(state, question) in (None, is_on(state))
        ]
        kinds = {DOMAIN_KINDS.get(state.domain, "") for state in found}
        if asks or not found:
            return speech, asks
        if not kinds <= KIND_NAMES:
            return (
                f"{speech} {NO_DOORS if MOVES_DOOR.search(command) else CANNOT}",
                False,
            )
        names = [f"the {state.name}" for state in found]
        what = names[0] if len(names) == 1 else f"the {join(sorted(kinds))}"
        home.only = set(home.shown) & {state.entity_id for state in found}
        try:
            command = POINTS_BACK.sub(lambda _: what, command, count=1)
            done, asks = await self._async_answer(home, command, user_input)
        finally:
            home.only = None
        return f"{speech} {done}", asks

    def _show_locks(self, home: Home, text: str) -> str:
        """Say whether what they ask about is locked, if that is a door or a car."""
        locks = find_car_locks(self.hass, home, text)
        if locks is None:
            return show_locks(self.hass, home, text)
        return show_locks(self.hass, home, text, locks) if locks else NOT_FOUND

    async def _async_reason(
        self, home: Home, why: Why, user_input: conversation.ConversationInput
    ) -> tuple[str, bool] | None:
        """Answer why something is on, or who turned it off."""
        reasoner = Reasoner(self.hass, home, why)
        if found := await reasoner.async_answer_heat():
            return found
        if found := await reasoner.async_answer_scene():
            return found, False
        if why.unnamed:
            return "Which device?", True
        if not why.sure:
            return None
        speech, asks = self._show_locks(home, why.about), False
        if not speech and not reasoner.find():
            speech, asks = await self._async_act(home, why.about, user_input)
        if asks:
            return speech, True
        return await reasoner.async_answer(speech) or (speech, False)

    async def _async_while_out(
        self, home: Home, text: str, user_input: conversation.ConversationInput
    ) -> tuple[str, bool] | None:
        """Answer "did the garage open while we were out", if this is like that."""
        now = dt_util.now()
        about, away = without_trip(text, now)
        if not away or not is_question(text):
            return None
        if is_unread(past_period(about, now)[1]):
            return UNSURE, False
        # With a day in it, it is read like any other question about the past.
        about = about if away.day else f"{about} today"
        look = read_look(self.hass, home, about, now)
        asked = _asks_how_it_was(home, about, away=True)
        if not (look or asked):
            return None
        trip, asks = await async_find_trip(self.hass, home, away), False
        if look:
            watcher = Watcher(self.hass, home, look, about, trip.period)
            said = await watcher.async_answer()
        else:
            asked = replace(asked, period=trip.period or asked.period)
            said, asks = await self._async_look_back(home, asked, user_input)
        return " ".join(filter(None, (trip.lead, said, trip.cut))), asks

    async def _async_watch(self, home: Home, text: str, speech: str) -> str:
        """Add what the AI understood as a question about a camera, or everything."""
        look, missed = home.look, home.missed
        home.look = home.missed = None
        if missed:
            said = await Teller(self.hass, home, missed, text).async_answer()
        else:
            said = await Watcher(self.hass, home, look, text).async_answer()
        return " ".join(filter(None, (speech, said)))

    async def _async_look_back(
        self, home: Home, asked: Asked, user_input: conversation.ConversationInput
    ) -> tuple[str, bool]:
        """Answer how something was, from its history."""
        text, days = asked.about, _two_days(asked)
        if (
            days
            and len(found := self._sources(home, days[0].about, user_input)[0]) == 1
        ):
            return await self._async_compare_days(home, found[0], *days), False
        speech, (sources, missing) = "", self._sources(home, text, user_input)
        if not sources:
            if several := each_named(self.hass, home, text):
                said = await async_answer_times(
                    self.hass, home, asked, several, each=True
                )
                if said:
                    return said, False
            speech = self._show_locks(home, text)
            if not speech:
                speech, asks = await self._async_act(home, text, user_input)
                if asks or home.changed:
                    return speech, asks
                if missed := home.missed:
                    away = missed.away and replace(missed.away, day=asked.period)
                    home.missed = replace(missed, period=asked.period, away=away)
                if home.look or home.missed:
                    return await self._async_watch(home, asked.text, speech), False
            states = list((home.shown or home.among).values())
            if _asks_what_played(asked.text, states):
                heard = listened(asked.text, dt_util.now())
                return await self._async_listen(home, heard, user_input), False
            sources = [found for s in states if (found := source_of(s))]
            if not sources and (measure := measure_of(text)):
                found = (from_device(self.hass, state, measure) for state in states)
                sources = [source for source in found if source]
        if sources and not asks_number(asked):
            return f"{ONLY_NOW} {speech}", False
        if sources:
            home.shown = {}
            home.show(s.state for s in sources if s.state.domain != "weather")
            home.numbers = []
            said = [
                await async_answer_number(
                    self.hass, home, asked, source, len(sources) == 1 and not missing
                )
                for source in sources[:MOST_AT_ONCE]
            ]
            if not missing:
                said.insert(0, _compare_then(asked, sources, home.numbers))
            return " ".join(filter(None, (*said, missing))), False
        states = list((home.among | home.shown).values())
        if not states:
            return speech, False
        said = await async_answer_times(self.hass, home, asked, states)
        if not said:
            said = await async_add_time(self.hass, home, asked.text, speech)
            await async_draw_last(self.hass, home)
        return said, False

    def _compare_now(
        self, home: Home, text: str, user_input: conversation.ConversationInput
    ) -> str:
        """Answer "is the nursery warmer than the den" from their sensors."""
        measure = measure_of(text)
        if not (measure and way_of(text) and is_question(text)) or AHEAD.search(text):
            return ""
        sources, missing = self._sources(home, text, user_input)
        values = [source.read(source.state) for source in sources]
        same_unit = len({source.unit for source in sources}) == 1
        if missing or not same_unit or None in values:
            return ""
        unit = "°" if measure == "temperature" else "%"
        rounded = [round(value) for value in values]
        said = compare(text, measure, unit, _places(sources, rounded), now=True)
        if not said:
            return ""
        home.show(s.state for s in sources if s.state.domain != "weather")
        parts = [
            f"{value}{unit}{source.place or f' in {source.room}'}"
            for source, value in zip(sources, rounded, strict=True)
        ]
        return f"{said} It's {join(parts)}."

    def _sources(
        self, home: Home, text: str, user_input: conversation.ConversationInput
    ) -> tuple[list[Source], str]:
        """Find a room's own sensor, or the weather outside, without the AI.

        Also says which of the rooms has none.
        """
        here = self._room_of(user_input)
        rooms, called = home.rooms_in(text), home.rooms_called(text)
        if not (rooms or called) and here and HERE.search(text):
            rooms = [here]
        measure = (measure_of_room if rooms or called else measure_of)(text)
        if not measure:
            return [], ""
        others = Others(
            self.hass, home, {"do": "check"}, text, user_input.context, here
        )
        named = home.rooms_in(text)
        for room in named:
            having = [
                other
                for other in home.rooms_ending(room)
                if other not in named and others.room_reading(other, measure)
            ]
            if having and not others.room_reading(room, measure):
                rooms.remove(room)
                called[" ".join(words(room))] = having
        for end, some in called.items():
            some = [room for room in some if others.room_reading(room, measure)] or some
            # "Which bedroom was warmer" is about them all, "the bedroom" isn't.
            if len(some) > 1 and re.search(
                rf"\b(the|my|our|his|her|their|in) {end}\b", text, re.IGNORECASE
            ):
                home.choices = some
                raise UnsureError(f"Which one: {join(some, 'or')}?", place=end)
            rooms += some
        if not rooms:
            if not is_about_nothing(text):
                return [], ""
            source = source_elsewhere(self.hass, home, text, measure)
            return ([source] if source else []), ""
        found, without = [], []
        rooms.sort(key=lambda room: home.said_at(text, room))
        for room in rooms:
            reading = others.room_reading(room, measure)
            state = reading[1][0] if reading and reading[1] else None
            source = state and (
                source_of(state) or from_device(self.hass, state, measure)
            )
            if source:
                elsewhere = bool(named) and room not in named
                found.append(replace(source, room=the([room]), elsewhere=elsewhere))
            else:
                without.append(room)
        if air := OUTSIDE_AIR.search(text):
            source = source_elsewhere(self.hass, home, text, measure)
            if source:
                before = len(words(text[: air.start()]))
                first = rooms and before < home.said_at(text, rooms[0])
                found.insert(0 if first else len(found), replace(source, room="it"))
        if without:
            return found, f"I can't find a {measure} sensor in {the(without)}."
        lost = compares_with_other(home, text, rooms)
        return found, "I don't know what to compare it with." if lost else ""

    async def _async_compare_days(
        self, home: Home, source: Source, one: Asked, other: Asked
    ) -> str:
        """Answer "how does today compare to yesterday in the nursery"."""
        home.show([source.state])
        home.numbers = []
        said = [
            await async_answer_number(self.hass, home, asked, source, alone=True)
            for asked in (one, other)
        ]
        if len(home.numbers) < 2:
            return " ".join(dict.fromkeys(said))
        ahead = home.numbers[0] - home.numbers[1]
        measure = "humidity" if source.unit == "%" else "temperature"
        by = say_amount(abs(ahead), source.unit)
        lead = f"{by} {WORDS[measure][1 if ahead > 0 else -1]}" if ahead else "The same"
        when = [asked.period.said for asked in (one, other)]
        parts = [
            f"{text.removesuffix('.')} {day}."
            for text, day in zip(said, when, strict=True)
        ]
        return " ".join((f"{lead} on average.", *parts))

    async def _async_act(
        self, home: Home, text: str, user_input: conversation.ConversationInput
    ) -> tuple[str, bool]:
        """Try the four common kinds first, then everything the home has."""
        here = self._room_of(user_input)
        if GREETING.search(text):
            return "Hello! What can I do for you?", False
        if THANKS.search(text) and not kinds_in(text):
            return "You're welcome.", False
        if WHAT_CAN_YOU_DO.search(text):
            return self._abilities(home), False
        if rest := split_doors(home, text):
            said, asks = await self._async_act(home, rest, user_input)
            return f"{said} {NO_DOORS}", asks
        if moves_door(home, text):
            return NO_DOORS, False
        if _resumes_media(text):
            where = home.rooms_in(text)
            action = {"what": "TV or speaker", "do": "play", "where": where}
            action["scope"] = "rooms" if where else "whole home"
            outcome = await async_run(
                self.hass, home, [action], text, user_input.context, here
            )
            return " ".join(outcome.said), outcome.asks
        if parts := split_play(home, text):
            return await self._async_each(home, parts, user_input)
        if asks_to_play(home, text):
            if found := await self._async_play(home, text, user_input, here):
                return found
        if asks_weather(text) and not home.has(WEATHER) and FORECAST.search(text):
            return NO_WEATHER, False
        if SAYS_CAMERA.search(text) and SHOWS.search(text) and not home.cameras:
            return NO_CAMERAS, False
        if changes_calendar(text):
            return ONLY_READS, False
        if asks_calendar(text):
            if not home.calendars:
                return NO_CALENDAR, False
            action = {"what": CALENDAR, "do": "check"}
            outcome = await async_run(
                self.hass, home, [action], text, user_input.context, here
            )
            return " ".join(outcome.said), False
        if is_question(text) and STATE_WORDS.search(text):
            if several := each_named(self.hass, home, text):
                home.show(several)
                return " ".join(say(self.hass, state) for state in several), False
        things = [d for d in (*home.devices, *home.others) if "sensor" not in d.domain]
        if found := self._levels(home, text, home.named(text, among=things)):
            return found, False
        if found := await self._async_read(home, text):
            return found, False
        if home.look:
            return "", False
        if CHANGES_NOTHING.search(text) and len(COMMANDS.findall(text)) < 2:
            return "Okay, I'm leaving that as it is.", False
        if waits(text) and not asks_weather(text):
            return "I can't wait for that, so I haven't changed anything.", False
        if waits_on_weather(text):
            return "I can't wait for the weather, so I haven't changed anything.", False
        nothing = None
        picked = await self._async_pick(home, text, here)
        names = [action.get("device") for action in picked]
        if found := self._levels(home, text, [d for d in things if d.name in names]):
            return found, False
        if picked and not has_more_parts(text):
            outcome = await async_run(
                self.hass, home, picked, text, user_input.context, here
            )
            return " ".join(outcome.said), outcome.asks
        sees = home.cameras and is_question(text) and kind_in(text)
        for wide in (True,) if sees or needs_wide(home, text) else (False, True):
            actions = await self._async_fill_in(home, text, wide)
            actions = [{"what": CHAT, **action} for action in actions]
            if found := [a for a in actions if a["what"] == ACTIVITY]:
                now, when = dt_util.now(), found[0]["when"]
                home.missed = guess_missed(home, text, now, when)
                return "", False
            if looks := [action for action in actions if action["what"] == CAMERA]:
                home.look = chosen(home, text, looks[0])
                actions = [action for action in actions if action["what"] != CAMERA]
                if not actions:
                    return "" if home.look else NOT_WATCHED, False
            actions = picked + [
                action
                for action in actions
                if not any(_repeats(home, text, actions, action, one) for one in picked)
            ]
            wanted = [action for action in actions if action["what"] != CHAT]
            # Everything is a guess unless it was said.
            if (
                not wide
                and any(
                    action["what"] == "everything" and action["do"] != "check"
                    for action in wanted
                )
                and not (ALL_OF_IT.search(text) or WHOLE_HOME.search(text))
            ):
                continue
            wanted = settle_kinds(home, text, wanted)
            # Part of it needs something else, so look at all of it again.
            if wanted and len(wanted) < len(actions) and not wide and is_several(text):
                continue
            left_out = any(action["do"] == "not possible" for action in actions)
            if names_unknown(home, text):
                wanted = [action for action in wanted if _is_asked(action, text)]
                talks = all(action["do"] == "answer" for action in actions)
                if wide and not wanted and not talks:
                    # "How full is my car" has no word that a sensor has.
                    known = owners(home, text)
                    found = "" if known else await self._async_read(home, text, True)
                    if home.look:
                        return "", False
                    return found or NOT_FOUND, False
            if not (STATE_WORDS.search(text) or kinds_in(text)):
                wanted = [
                    action
                    for action in wanted
                    if action["do"] != "check" or action["what"] not in SIMPLE
                ]
            if wanted:
                found = await self._async_look_again(home, text, wanted, here)
                left_out = left_out or len(found) < len(wanted)
                if wide and not found:
                    return (NOTHING_TO_DO if home.only_told else CANNOT), False
                found = settle_conflicts(drop_left_alone(home, found, text), text)
                found = drop_unasked_lights(found, text)
                if has_more_parts(text) and not is_question(text):
                    found = add_named(home, found, text)
                wanted = await self._async_narrow(home, text, found)
            # "Can I wash the car tomorrow" depends on the weather.
            if not wanted and wide and plans_ahead(home, text):
                wanted = [{"what": WEATHER, "do": "check", "when": "today"}]
                left_out = False
            if not wanted and wide and asks_song(home, text):
                rooms = home.rooms_in(text)
                scope = "rooms" if rooms else "whole home"
                action = {"what": "TV or speaker", "do": "check"}
                wanted = [{**action, "where": rooms, "scope": scope}]
                left_out = False
            if not wanted:
                if not wide:
                    continue
                if nothing:
                    break
                if noted := await self._async_note(home, text, user_input, here):
                    return noted
                if home.only_told:
                    return NOTHING_TO_DO, False
                if PLAYS.search(text) and not is_question(text):
                    if found := await self._async_play(
                        home, text, user_input, here, sure=False
                    ):
                        return found
                # Anything that isn't a question or a greeting is something to do.
                talks = is_question(text) or SMALL_TALK.search(text)
                answers = all(action["do"] == "answer" for action in actions)
                if not (talks or (answers and not COMMANDS.search(text))):
                    await self._async_ask_place(home, text)
                    return CANNOT, False
                speech = await self._async_small_talk(home, text)
                if CLAIMS.search(speech):
                    speech = CANNOT
                # Talking makes the AI server drop what it read about the home.
                self._async_warm_up_soon()
                return speech, False
            if _only_plays(wanted) and names_music(home, text):
                if found := await self._async_play(home, text, user_input, here):
                    return found
            outcome = await async_run(
                self.hass, home, wanted, text, user_input.context, here
            )
            if not outcome.nothing_there:
                rest = [CANNOT_REST] if left_out and wide else []
                return " ".join(outcome.said + rest), outcome.asks
            nothing = " ".join(outcome.said)
        return nothing or CANNOT, False

    async def _async_each(
        self, home: Home, parts: list[str], user_input: conversation.ConversationInput
    ) -> tuple[str, bool]:
        """Handle each part of a request, up to one that needs an answer first."""
        said: list[str] = []
        for part in parts:
            try:
                speech, asks = await self._async_answer(home, part, user_input)
            except UnsureError as unsure:
                unsure.speech = " ".join((*said, unsure.speech))
                raise
            said.append(speech)
            if asks:
                return " ".join(said), True
        return " ".join(said), False

    async def _async_read(self, home: Home, text: str, every: bool = False) -> str:
        """Read a sensor of something they named, like a car's battery."""
        # "The charge of my car" and "car battery level" ask for it too.
        asks = (
            asks_something(text)
            or NO_VERB.search(text)
            or ALARM.search(text)
            or other_kind(text) in ("battery", "pressure")
        )
        if not asks or COMMANDS.search(TELL_ME.sub("", text)):
            return ""
        asked = find(home, text)
        if asks_weather(text) and not (asked and asked.sure):
            # "Will it rain" isn't about the rain gauge.
            return ""
        if not (asked and asked.sure and asked.exact):
            said, states = alarms(self.hass, home, text)
            if said:
                home.show(states)
                return said
        if not asked and not of_kind(self.hass, home, text):
            if not (names := owners(home, text, every)):
                return ""
            listing = ", ".join(f'"{name}"' for name in names)
            answer = await self._async_ask(
                home, f'{THING}: "{text}" with {listing}', thing_schema(names)
            )
            said, thing = answer["said"], answer["closest"]
            # "My tires" are part of the only thing that has any.
            if not is_same_kind(answer) and not (
                len(names) == 1 and is_part(home, thing, said)
            ):
                if home.cameras and kind_in(answer["means a"]) == PERSON:
                    # "Did the plumber show up" is what a camera would know.
                    home.look = look_for(home, text, PERSON)
                    return ""
                return NOT_FOUND if MINE.search(text) else ""
            asked = find(home, text, thing)
        if not asked:
            states = of_kind(self.hass, home, text)
            if states and other_kind(text) == "battery" and LOW.search(text):
                if not (states := low_batteries(self.hass, home)):
                    return "No batteries are low."
                home.show(states)
                said = [say(self.hass, state) for state in states[:MOST_AT_ONCE]]
                if (more := len(states) - MOST_AT_ONCE) > 0:
                    said.append(f"{more} more {'is' if more == 1 else 'are'} low.")
                return " ".join(said)
            home.show(states)
            return " ".join(say(self.hass, state) for state in states)
        readings = as_it_is(home, asked.readings, text)
        if asks_past(text):
            # Only these have a past that can be told.
            timed = [r for r in readings if r.entity_id.startswith("binary_sensor.")]
            readings = tuple(timed) or readings
        if not asked.exact and any(
            device.domain not in ("sensor", "binary_sensor")
            for device in close_devices(home, text)
        ):
            # "Is the washer on" is about the washer's plug.
            return ""
        several = is_several(text)
        if not several:
            readings = only_of_kind(readings, text)
        some = (
            len(readings) <= MOST_AT_ONCE
            and asked.exact
            and (several or are_sides(readings))
        )
        if (len(readings) > 1 and not some) or not asked.exact:
            sensors = [
                Device(r.entity_id, "sensor", r.name, r.aliases, None) for r in readings
            ]
            answer = await self._async_ask(
                home,
                f'{PICK}: "{text}" with {listed(sensors)}',
                # They named the thing and what it is, so one of these is the answer.
                pick_schema(sensors, text, or_none=not (asked.sure and asked.exact)),
            )
            if chosen := [r for r in readings if r.name == answer["device"]]:
                readings = chosen[:1]
            elif not asked.exact or len(readings) > MOST_AT_ONCE:
                # One shared word may be a coincidence, so it can be about anything.
                if not asked.sure and (home.rooms_in(text) or len(readings) == 1):
                    return ""
                return asked.missing
        states = [s for r in readings if (s := self.hass.states.get(r.entity_id))]
        home.show(states)
        return say_each(self.hass, states, asked.thing)

    def _levels(self, home: Home, text: str, named: list[Device]) -> str:
        """Say how full something is, from the sensors that its device has for that."""
        if not (named and FULL.search(text)):
            return ""
        owners = [device.entity_id for device in named]
        states = levels_of(self.hass, home, owners)
        home.show(states)
        things = {r.entity_id: r.thing for r in home.readings}
        thing = things[states[0].entity_id] if states else ""
        return say_each(self.hass, states, thing)

    async def _async_pick(
        self, home: Home, text: str, here: str | None
    ) -> list[dict[str, Any]]:
        """Let the AI pick a device that was called by part of its name."""
        if not (close := close_devices(home, text)):
            return []

        async def ask(devices: list[Device], or_none: bool) -> dict[str, Any]:
            return await self._async_ask(
                home,
                f'{PICK}: "{text}" with {listed(devices)}',
                pick_schema(devices, text, or_none),
            )

        answer = await ask(close, True)
        if answer["device"] == NONE_OF_THESE:
            # It quoted a whole name and still wasn't sure.
            quoted = set(words(answer["said"]))
            # All of a long request isn't a quote, and in "I'm watching the TV, so
            # turn the lights off" the TV is only mentioned.
            others = kinds_in(text) - {DOMAIN_KINDS[d.domain] for d in close}
            if len(quoted) > 8 or others:
                return []
            exact = [d for d in close if set(words(d.name)) <= quoted]
            # "The cat's litter box" has most of "Milo's Litter Box".
            if len({d.name for d in close}) == 1 and not exact:
                shared = quoted & set(words(close[0].name)) - COMMON
                # "Is the gate open" is about the only gate, the "Driveway Gate".
                name = words(close[0].name)
                its_kind = name[-1] in quoted and quoted - COMMON <= set(name)
                asked = is_question(text) and its_kind and quoted - COMMON
                exact = close if len(shared) > 1 or asked else []
            if exact:
                answer = await ask(exact, False)
        if answer["device"] == NONE_OF_THESE or "do" not in answer:
            return []
        # "The lamp" isn't the "Fern Clock" that something else was said about.
        said = answer["said"]
        shares = home.close_to(said, close) or home.named(said, among=close)
        if kinds_in(said) and not shares:
            return []
        # "The baby's room" is a place, not the "Baby Monitor" in it.
        place = "room" in set(words(said)) - set(words(answer["device"]))
        if place and not home.rooms_in(said):
            return []
        chosen = next(d for d in close if d.name == answer["device"])
        bare = home.without_room(chosen)
        same = [
            d for d in close if d.name == chosen.name or home.without_room(d) == bare
        ]
        rooms = list(dict.fromkeys(d.area for d in same if d.area))
        if spoken := [room for room in rooms if room in home.rooms_in(text)]:
            rooms = spoken
        if len(rooms) > 1 and answer["do"] not in ("check", "off", "close"):
            if here not in rooms:
                home.choices = rooms
                raise UnsureError(f"Which one: {join(rooms, 'or')}?")
            rooms = [here]
        if len(rooms) > 1:
            # Off and closed are safe for every device with that very name.
            same = [d for d in same if d.name == chosen.name]
            rooms = [room for room in rooms if room in {d.area for d in same}]
        device = next(d for d in same if not rooms or d.area in rooms)
        # Doors and gates are only looked at, like a sensor.
        door = device.domain == "cover" and device not in home.devices
        kind = "sensor" if door else DOMAIN_KINDS[device.domain]
        about = {"device": device.name, "what": kind, "scope": "rooms", "where": rooms}
        # "The floor lamps" are two of them. "The fern lamp" is one.
        alike = [
            d.name
            for d in home.close_to(said, close)
            if (d.domain, d.area) == (device.domain, device.area)
        ]
        alike = list(dict.fromkeys(alike))
        if (
            len(alike) > 1
            and device.domain in DOMAINS.values()
            and device.domain != "switch"
            and not may_be_one(said)
        ):
            names = await self._async_which(
                home, text, answer["do"], alike, device.area
            )
            about["devices"] = names or alike
            answer.pop("device")
            del about["device"]
        return [{**answer, **about}]

    async def _async_which(
        self, home: Home, text: str, do: str, names: list[str], room: str | None
    ) -> list[str]:
        """Ask which of these devices were meant. Empty means all of them."""
        verb = {"on": "turn on", "off": "turn off", "check": "look at"}.get(do, do)
        quoted = ", ".join(f'"{name}"' for name in names)
        answer = await self._async_ask(
            home, f'{WHICH}: "{text}", {verb}: {quoted}', which_schema(names)
        )
        found = list(dict.fromkeys(answer["devices"]))
        # "Light on" describes none of them, so it's all of them.
        about = set(words(answer["said"])) - (COMMON - {"main", "one"})
        about -= home.room_words(room) if room else set()
        if not about:
            return []
        found = [name for name in found if about & set(words(name))] or found
        return [] if found == [ALL_OF_THEM] or set(found) == set(names) else found

    async def _async_narrow(
        self, home: Home, text: str, actions: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Find which devices of a room were meant, when it may not be all of them.

        The AI answers with a room, but "the lamp" or "shade 3" is only part of it.
        """
        narrowed = []
        kept = exceptions(home, text)
        if kept.devices or kept.rooms:
            actions = drop_excepted(actions, text) or actions
        for action in actions:
            narrowed.append(action)
            domain = DOMAINS.get(action["what"])
            if is_one(action) or domain in (None, "switch"):
                continue
            taken = rooms_of(actions, action)
            where = settle_rooms(home, action, text, taken)["where"]
            pool = [
                device
                for device in home.devices
                if device.domain == domain
                and [device.area] == where
                and device not in kept.devices
            ]
            # "The big light off and the lamp on" can't both be the whole room.
            clash = [
                other
                for other in (*narrowed[:-1], *actions[len(narrowed) :])
                if other["what"] == action["what"]
                and other["do"] != action["do"]
                and set(other.get("where") or ()) == set(action.get("where") or ())
            ]
            used = {name for other in clash for name in other.get("devices", ())}
            used |= {other["device"] for other in clash if "device" in other}
            names = list(dict.fromkeys(device.name for device in pool))
            names = [name for name in names if name not in used]
            if used and len(names) == 1:
                narrowed[-1] = {**action, "where": where, "devices": names}
            if len(names) < 2 or home.named(kept.rest, where, pool):
                continue
            if not (clash or may_mean_some(home, kept.rest, where[0], names)):
                continue
            if some := await self._async_which(
                home, text, action["do"], names, where[0]
            ):
                narrowed[-1] = {**action, "where": where, "devices": some}
        return narrowed

    async def _async_ask_place(self, home: Home, text: str) -> None:
        """Ask about a room that isn't there, when that made the AI give up."""
        if not (
            kinds_in(text) and COMMANDS.search(text) and may_name_place(home, text)
        ):
            return
        if home.rooms_in(text) or home.named(text) or HERE.search(text):
            return
        answer = await self._async_ask(home, f'{ROOM}: "{text}"', room_schema(home))
        place = answer["place"].strip().lower()
        if answer["room"] == NO_ROOM and _may_be_place(text, place):
            if not OUTDOORS.search(place):
                raise _unknown(place)

    async def _async_look_again(
        self, home: Home, text: str, actions: list[dict[str, Any]], here: str | None
    ) -> list[dict[str, Any]]:
        """Check the AI's choices that the words don't lead to.

        It can only pick rooms and devices that exist, so for a pool house it picks
        some other room. Returns what is left to do.
        """
        found = []
        of_car = VEHICLES & set(words(text)) and not ALL_OF_IT.search(text)
        for action in actions:
            where = action.get("where") or []
            if is_one(action):
                found.append(action)
                continue
            # A car isn't warmed up with the thermostat of a room.
            apart = {*kinds_in(text), "list", WEATHER, CALENDAR}
            if of_car and action["what"] not in apart:
                continue
            guessed = where and not home.rooms_in(text)
            guessed = guessed and not any(home.points_to(text, room) for room in where)
            # "The lights in the shed" isn't the whole home when there is no shed.
            missed = not where and action.get("scope") == "whole home"
            missed = missed and may_name_place(home, text)
            missed = missed and not (WHOLE_HOME.search(text) or home.named(text))
            if (guessed or missed) and not HERE.search(text):
                answer = await self._async_ask(
                    home,
                    f'{ROOM}: "{text}"',
                    room_schema(home),
                )
                room, place = answer["room"], answer["place"].strip().lower()
                if room in where or (missed and room != NO_ROOM):
                    where = [room]
                elif not _may_be_place(text, place):
                    where = [here] if here else []
                elif room == NO_ROOM and OUTDOORS.search(place):
                    where = []
                elif room == NO_ROOM:
                    # A hot tub isn't a room, and no thermostat heats it.
                    if action["do"] != "check" and not await self._async_fits(
                        home, text, action, here, place
                    ):
                        continue
                    raise _unknown(place)
                else:
                    home.choices = [*where[:3], room]
                    ask = f"Do you mean {join(home.choices, 'or')}?"
                    raise UnsureError(ask, place=place)
                scope = "rooms" if where else "whole home"
                action = {**action, "where": where, "scope": scope}
            if action["do"] != "check" and not await self._async_fits(
                home, text, action, here
            ):
                continue
            found.append(action)
        return found

    async def _async_note(
        self,
        home: Home,
        text: str,
        user_input: conversation.ConversationInput,
        here: str | None,
    ) -> tuple[str, bool] | None:
        """Take "I called the plumber" or "I have to call them" for a to-do list."""
        lists = [device for device in home.others if device.domain == "todo"]
        if not lists or is_question(text) or not SAYS_SELF.search(text):
            return None
        if SMALL_TALK.search(text) or to_do.NOT_YET.search(text):
            return None
        answer = await self._async_ask(
            home,
            f'"{text}" is something they: {BUY}, {DO}, {DONE}, {USED_UP}, {ATE},'
            f" {FROM_YOU}, or {ELSE}?",
            note_schema(),
        )
        item = to_do.without_asking(" ".join(answer["item"].split()).strip(" ."))
        done = to_do.was_done(item, text)
        if answer["answer"] == DONE and to_do.SAYS_DONE.search(text):
            done = True
        told = bool(to_do.SAYS_DONE.search(text))
        home.only_told = told
        if answer["answer"] in (FROM_YOU, ATE, ELSE) or done is None:
            return None
        if done:
            others = Others(
                self.hass, home, {"do": "check"}, text, user_input.context, here
            )
            if found := await others.async_ask_done():
                return found, True
            return to_do.NOT_LISTED, False
        # "Fire up the hot tub, so it's ready when we're back" isn't theirs to do.
        who, where = SAYS_SELF.search(text), text.lower().find(item.lower())
        if answer["answer"] == DO and who and 0 <= where < who.start():
            return None
        item = to_do.in_their_words(item, text)
        buys = answer["answer"] in (BUY, USED_UP)
        about = to_do.TO_BUY if buys else to_do.TO_DO
        if about == to_do.TO_DO and all(map(to_do.is_for_shopping, lists)):
            return None
        action = {"what": "list", "do": "add", "items": [item], "about": about}
        outcome = await async_run(
            self.hass, home, [action], text, user_input.context, here
        )
        speech = " ".join(outcome.said)
        if outcome.asks:
            # What they name next is a list, so the rest needs no second look.
            home.restated = f"add {item} to my to-do list"
            if to_do.REMINDS.search(text):
                speech = f"I can't send reminders. {speech}"
        return speech, outcome.asks

    async def _async_fits(
        self,
        home: Home,
        text: str,
        action: dict[str, Any],
        here: str | None,
        name: str = "",
    ) -> bool:
        """Whether the device the AI picked can do what the person asked."""
        what, where = action["what"], action.get("where") or []
        # The "hot" in the name of a hot tub says nothing about heating.
        said = text.lower().replace(name, " ") if name else text
        if what in kinds_in(said) or MEANS.get(what, set()) & set(words(said)):
            return True
        thing = THINGS.get(what)
        if what == "list" and (items := action.get("items")):
            answer = await self._async_ask(
                home,
                f'"{text}" {join(items)}: {BUY}, {DO}, {DONE}, {USED_UP}, {ATE}, or {ELSE}?',
                needs_schema(),
            )
            is_for, told = answer["answer"], bool(to_do.SAYS_DONE.search(text))
            # It takes "we have milk now" for something to add, until it is asked.
            if is_for == DONE:
                action["do"] = "remove"
            elif told and is_for in (BUY, USED_UP):
                action["do"] = "add"
            action["about"] = to_do.TO_DO if is_for == DO else to_do.TO_BUY
            # It still takes the popcorn of a movie night for something to buy.
            action["asks"] = told and is_for == BUY and not to_do.SPENT.search(text)
            # And "I talked to the plumber" for something they have to do.
            if told and is_for == DO:
                left = [i for i in items if to_do.was_done(i, text) is False]
                is_for = DO if left else ELSE
            if is_for == ELSE and action["do"] == "remove":
                # "The library books are back" is about one of their lists.
                others = Others(self.hass, home, action, text, None, here)
                if await others.async_named_item():
                    return True
            home.only_told = told and is_for in (ELSE, ATE)
            return is_for not in (ELSE, ATE)
        if what == "scene":
            # Nothing says what a scene does, except its name.
            if not home.hints_at(text, action.get("name") or ""):
                return False
            thing = f'the scene "{action.get("name")}"'
        if what == "switches":
            # "Everything off" doesn't mean the plugs, which async_run knows.
            if ALL_OFF.search(text):
                return True
            switches = [d for d in home.devices if d.domain == "switch"]
            fan = home.exhaust_fan(text) if STALE_AIR.search(text) else None
            if exact := home.named(text, None, switches) or ([fan] if fan else []):
                area = exact[0].area
                action["device"] = exact[0].name
                action["where"] = [area] if area else []
                return True
            # The room they named beats the one the AI picked.
            said = [d.area for d in switches if d.area in home.rooms_in(text)]
            # Unless that room was about something else, as in "the ice maker on and
            # the light in the dining room".
            hinted = {d.area for d in switches if home.hints_at(text, d.name)}
            if not (where and hinted & set(where) and not hinted & set(said)):
                where = home.rooms_in(text) or where or ([here] if here else [])
            if not where:
                # Worth asking which room for bad air, but not for a pool heater.
                return bool(HERE.search(text) or STALE_AIR.search(text))
            # Never every plug in a room, only one that would do it.
            pool = [device for device in switches if device.area in where]
            fans = [device for device in pool if "fans" in kinds_in(device.name)]
            if named := home.named(text, where, pool):
                action["device"] = named[0].name
            elif fans and STALE_AIR.search(text):
                action["device"] = fans[0].name
            elif pool:
                answer = await self._async_ask(
                    home,
                    f'{PICK}: "{text}" with {listed(pool)}',
                    pick_schema(pool, text),
                )
                action["device"] = name = answer["device"]
                if name != NONE_OF_THESE and not home.hints_at(text, name):
                    home.choices = ["Yes", "No"]
                    raise UnsureError(
                        f"Do you mean {name}?", offer=f"turn {answer['do']} the {name}"
                    )
            action["where"] = where
            return action.get("device", NONE_OF_THESE) != NONE_OF_THESE
        if thing is None:
            return True
        answer = await self._async_ask(
            home,
            f'{FITTING}: "{text}" with {thing}',
            fits_schema(),
        )
        return answer["device"] == FITS

    def _abilities(self, home: Home) -> str:
        """Say what this home has that can be controlled."""
        plural = {
            "climate": "thermostats",
            "humidifier": "humidifiers",
            "media_player": "TVs and speakers",
            "vacuum": "the vacuum",
            "scene": "scenes",
            "todo": "your lists",
        }
        have = {device.domain for device in (*home.devices, *home.others)}
        names = [name for domain, name in {**KINDS, **plural}.items() if domain in have]
        more = ["the weather"] if home.has(WEATHER) else []
        more += ["your calendar"] if home.calendars else []
        can = f"I can control {join(names)}, and answer" if names else "I can answer"
        return f"{can} questions about {join(['your home', *more])}."

    def _spares_tv(
        self, home: Home, user_input: conversation.ConversationInput
    ) -> bool:
        """Whether "the music" is playing next to a TV that should be left alone."""
        if not about_music(user_input.text):
            return False
        here = self._room_of(user_input)
        where = home.rooms_in(user_input.text) or ([here] if here else [])
        kinds = {
            is_tv(state) for state in busy_players(self.hass, home, {"where": where})
        }
        return len(kinds) == 2

    def _is_plain(self, home: Home, text: str) -> bool:
        """Whether Home Assistant's own matcher can be trusted with this."""
        # It only knows the weather right now, and drops "tomorrow".
        if asks_weather(text) or asks_calendar(text) or changes_calendar(text):
            return False
        # It counts people whose place isn't known, and can't say how far they are.
        if say_who_is_home(self.hass, home, text):
            return False
        if read_why(home, text, dt_util.now()) or _asks_how_it_was(home, text):
            return False
        if is_question(text):
            if asks_past(text) or HAPPENED.search(text) or find(home, text):
                return False
            if CLOCK.search(text) or home.named(text):
                return True
            # It answers "the battery of my watch" with any other battery.
            if owners(home, text) or names_unknown(home, text):
                return False
            # It can answer about a speaker that shares a room's name, or count a
            # group as one more light.
            return not (
                READING.search(text) or STATE_WORDS.search(text) or kinds_in(text)
            )
        if (UP | DOWN) & set(words(text)) and kinds_in(text) != {"TV or speaker"}:
            return False
        # "We're eating on the porch, get the lights" is more than one command to it.
        clause = "," in PLEASE.sub(" ", text)
        rooms = {word for room in home.rooms_in(text) for word in home.room_words(room)}
        return not (clause or set(words(text)) - UNDERSTOOD - rooms or home.named(text))

    async def _async_fill_in(
        self, home: Home, text: str, wide: bool = False
    ) -> list[dict[str, Any]]:
        asked = f"{WIDE}: {text}" if wide else text
        reply = await self._async_ask(home, asked, schema(home, text, wide))
        for action in reply["actions"]:
            if "where" in action:
                action["where"] = list(dict.fromkeys(action["where"]))
        return reply["actions"]

    async def _async_ask(
        self,
        home: Home,
        question: str,
        form: dict[str, Any],
    ) -> dict[str, Any]:
        """Ask the AI something about this home that it answers with a form."""
        turns = [*opening(home), {"role": "user", "content": question}]
        reply = await async_chat(self.hass, self._url, self._model, turns, schema=form)
        _LOGGER.debug("...%s -> %s", question[-160:], reply)
        return json.loads(reply)

    async def _async_small_talk(self, home: Home, text: str) -> str:
        reply = (
            await async_chat(
                self.hass,
                self._url,
                self._model,
                [
                    *opening(home),
                    {"role": "user", "content": text},
                    {"role": "assistant", "content": '{"actions":[{"do":"chat"}]}'},
                    {"role": "user", "content": CHAT_PROMPT},
                ],
                max_tokens=120,
            )
        ).strip()
        # This is read aloud, so formatting marks have no place in it.
        return re.sub(r"[*_`#]+", "", reply)

    def _room_of(self, user_input: conversation.ConversationInput) -> str | None:
        """Return the room the person is speaking in, when a speaker heard them."""
        device_id, area_id = user_input.device_id, None
        if user_input.satellite_id and (
            entry := er.async_get(self.hass).async_get(user_input.satellite_id)
        ):
            area_id, device_id = entry.area_id, entry.device_id or device_id
        if not area_id and device_id:
            device = dr.async_get(self.hass).async_get(device_id)
            area_id = device.area_id if device else None
        area = ar.async_get(self.hass).async_get_area(area_id) if area_id else None
        return area.name if area else None
