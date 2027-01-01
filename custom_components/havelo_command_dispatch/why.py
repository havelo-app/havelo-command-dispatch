"""Why something is on, who turned it off, and why something didn't happen."""

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .actions import close_devices
from .automations import (
    Stopped,
    area_of,
    async_find_stopped,
    find_automations,
    say_sun,
    say_trigger,
)
from .causes import (
    APP,
    AUTOMATION,
    PERSON,
    SCENE,
    SCRIPT,
    SPEAKER,
    UNKNOWN,
    Cause,
    Found,
    Trigger,
    look_up_causes,
    look_up_setting,
    look_up_state,
    seek,
)
from .forms import DOMAIN_KINDS, KIND_WORDS, kinds_in, may_be_one
from .home import COMMON, Device, Home, words
from .others import TV_WORDS, is_tv, join
from .over_time import DEAD, async_read
from .past import (
    async_add_time,
    called,
    is_on,
    say_name,
    say_when,
    states_of,
    verbs_of,
    wants_on,
)
from .periods import Period, past_period

REASON = re.compile(
    r"\b(why(?:['’]s)?|how come|how(?= did\b.*\b(?:on|off|open\w*|close\w*|(?:un)?lock\w*)\b)"
    r"|(?:what(?:['’]s| is| was)?|any|a|the) reason(?: (?:that|why|for))?"
    r"|what(?:['’]s| is| was| has| keeps)? (?:made|makes?|making|caus(?:ed|es|ing)|got|getting"
    r"|kept|keeping))\b",
    re.IGNORECASE,
)
# "Who turned the TV off" and "what opened the garage".
DOER = re.compile(
    r"\b(?P<asks>who|what|which (?:automation|routine|scene|script|person|one))"
    r"(?:['’]s)?(?: (?:just|has|had|have|been|was|is|keeps|even|the (?:hell|heck)))*"
    r" (?P<verb>turn(?:ed|s|ing)|switch(?:ed|es|ing)|flipped|shut|put|left|leaves|leaving"
    r"|open(?:ed|s|ing)|clos(?:ed|es|ing)|lock(?:ed|s|ing)|unlock(?:ed|s|ing)"
    r"|start(?:ed|s|ing)|stopp(?:ed|ing)|stops|raised|lowered|activated|trigger(?:ed|s)"
    r"|ran|runs|tripped|set off|killed|set|changed|adjusted|touched"
    r"|asked for|(?:mess|play|fiddl)(?:ed|ing) with)\b",
    re.IGNORECASE,
)
# What a verb does to something, when nothing else says so.
MAKES = (
    (re.compile(r"^(open|raise)"), "open"),
    (re.compile(r"^(clos|lower)"), "closed"),
    (re.compile(r"^unlock"), "unlocked"),
    (re.compile(r"^lock"), "locked"),
    (re.compile(r"^(start|r[au]n)"), "running"),
    (re.compile(r"^(stop|kill)"), "off"),
    (re.compile(r"^(activat|trigger|tripped|set off|asked)"), "on"),
    (re.compile(r"^shut"), "closed"),
)
WAY = re.compile(
    r"\b(on(?! (?:the|my|our)\b)|off|open(?:ed)?|closed|shut|(?:un)?locked|running|playing|lit"
    r"|started|stopped)\b",
    re.IGNORECASE,
)
LAST_WAY = re.compile(r"\b(on|off)\b(?! (?:and|or) (?:on|off)\b)", re.IGNORECASE)
NEVER = re.compile(
    r"n['’]t\b|\b(?:not|never|cannot|fail(?:ed|s)? to|refus(?:ed|es) to)\b",
    re.IGNORECASE,
)
WONT = re.compile(r"\bwon['’]?t\b", re.IGNORECASE)
ASKS = re.compile(
    r"^(is|are|was|were|did|do|does|has|have|had|will|would|can|could)\b", re.I
)
SAYS = re.compile(r"^(.+?) (is|are|was|were|did|has|have|had)\b(.*)$", re.IGNORECASE)
# What it did, and not how it is: "didn't turn on", but not "isn't on".
HAPPENS = re.compile(
    r"\b(turn\w*|c[ao]me?|coming|go|going|went|start\w*|stop\w*|open|close|lock|unlock"
    r"|opening|closing|run|get|got|trigger\w*|work\w*)\b",
    re.IGNORECASE,
)
FILLS = re.compile(
    r"\b(still|suddenly|just|already|randomly|again|all of a sudden|for (?:no|some) reason"
    r"|by (?:itself|themselves)|on (?:its|their) own|in the first place|right now|to)\b",
    re.IGNORECASE,
)
# "Is it on", with nothing that says what "it" is.
ONLY_IT = re.compile(
    r"^(?:is|are|was|were|did|has|have)? ?(?:it|that|this|they|them|those|these)?"
    r"(?: (?:get|been|turn(?:ed)?|come|go))*(?: (?:on|off|open(?:ed)?|closed?|(?:un)?locked"
    r"|running|playing))$",
    re.IGNORECASE,
)
LOCKS = re.compile(r"\b(un)?lock", re.IGNORECASE)
HEAT = re.compile(
    r"\b(heat(?:ing|er)?|furnace|boiler|thermostat|a\.?c\.?|air ?con\w*|air conditioning"
    r"|cooling|hvac)\b",
    re.IGNORECASE,
)
COOLS = re.compile(r"\b(a\.?c\.?|air ?con\w*|air conditioning|cooling)\b", re.I)
# "Why did the thermostat change" is about its setting, not about how warm it is.
CHANGES = re.compile(r"\b(set|chang\w*|adjusted|raised|lowered|up|down)\b", re.I)
# How long ago something can be the reason that it isn't on now.
RECENT = timedelta(hours=12)
A_DAY = timedelta(days=1)
MOST_TO_CHOOSE = 5
MOST_TO_LOOK_UP = 60
STOPPED, OFF, NOTHING = "stopped", "off", "nothing"
WAYS = {
    "lock": ("unlock", "lock"),
    "cover": ("open", "close"),
    "vacuum": ("start", "stop"),
}
# What else can move something, without Home Assistant.
BY_HAND = {
    "lock": "a key, the keypad",
    "cover": "a button, a remote",
    "vacuum": "its own button",
    "media_player": "a remote",
    "fan": "the switch, a remote",
}


@dataclass(frozen=True)
class Why:
    """A question about the reason for something."""

    text: str
    # The same as a plain question: "is the porch light on".
    about: str
    # They expected something that isn't so: "why didn't it turn on".
    never: bool = False
    # What didn't happen, and not how it is.
    happens: bool = False
    who: bool = False
    period: Period | None = None
    # It names a device and which way it went.
    sure: bool = False
    # It only says "it".
    unnamed: bool = False


def read_why(home: Home, text: str, now: datetime) -> Why | None:
    """Read a question that asks why or who, or return nothing."""
    doer, reason = DOER.search(text), REASON.search(text)
    if not (doer or reason):
        return None
    period, rest = past_period(text, now)
    things = _movable(home)
    if period and len(home.named(rest, among=things)) < len(
        home.named(text, among=things)
    ):
        # "Movie night" is a scene, and not when it was.
        period, rest = None, text
    if doer := DOER.search(rest):
        about = _undo(doer, rest[doer.end() :])
        who = doer["asks"].lower() == "who"
        found = Why(text, about, who=who, period=period)
    elif reason := REASON.search(rest):
        said = f"{rest[reason.end() :]} "
        never = bool(NEVER.search(said) or WONT.search(said))
        about = _ask(NEVER.sub(" ", WONT.sub("did ", said)))
        found = Why(text, about, never, bool(HAPPENS.search(about)), False, period)
    else:
        return None
    start = rest[: (doer or reason).start()]
    before, comma, last = found.about.rpartition(",")
    way = WAY.search(before) or WAY.search(found.about)
    way = way[0] if way else ""
    # "The porch light is on, why" and "when did it turn on and who turned it on".
    named = home.named(start, among=things)
    if named and (ONLY_IT.search(found.about) or not way):
        way = way or next((said[0] for said in [WAY.search(start)] if said), "")
    # "The sink light" after "why are the kitchen lights on" is the one they mean.
    elif not (comma and (named := home.named(last, among=things))):
        unnamed = bool(ONLY_IT.search(found.about))
        sure = bool(way) and _is_here(home, found.about)
        return replace(found, sure=sure and not unnamed, unnamed=unnamed)
    return replace(found, about=f"is {named[0].name} {way}", sure=bool(way))


def _undo(doer: re.Match[str], rest: str) -> str:
    """Return "is the TV on" for "who turned on the TV" and "who turned the TV on"."""
    verb, rest = doer["verb"].lower(), " ".join(FILLS.sub(" ", rest).split())
    way = next((way for form, way in MAKES if form.search(verb)), "")
    if said := LAST_WAY.search(rest):
        way = said[0].lower()
        rest = f"{rest[: said.start()]} {rest[said.end() :]}"
    elif verb.startswith(("left", "leav")) and WAY.search(rest):
        way = ""
    return " ".join(f"is {rest.strip(' ?.!')} {way}".split())


def _ask(said: str) -> str:
    """Return "is the light on" for "the light is on" and "the light still on"."""
    said = " ".join(FILLS.sub(" ", said).split()).strip(" ?.!,")
    if ASKS.search(said):
        return re.sub(r"^(does|do|will|would|can|could)\b", "did", said, flags=re.I)
    if (found := SAYS.search(said)) and not HAPPENS.search(found[1]):
        return f"{found[2]} {found[1]}{found[3]}"
    return f"{'did' if HAPPENS.search(said) else 'is'} {said}"


def _movable(home: Home) -> list[Device]:
    others = [d for d in home.others if "sensor" not in d.domain]
    return [*home.devices, *others, *home.locks]


def _is_here(home: Home, about: str) -> bool:
    """Whether this is about something in the home, and not the sky."""
    everything = [*_movable(home), *(d for d in home.others if "sensor" in d.domain)]
    kinds = kinds_in(about) & {DOMAIN_KINDS.get(d.domain) for d in everything}
    return bool(
        kinds
        or LOCKS.search(about)
        or home.named(about, among=everything)
        or home.names_door(about)
        or close_devices(home, about)
    )


class Reasoner:
    """Finds the reason in what Home Assistant stored, and says it."""

    def __init__(self, hass: HomeAssistant, home: Home, why: Why) -> None:
        """Keep the question."""
        self.hass, self.home, self.why = hass, home, why
        self.names: dict[str, str] = {}

    def find(self) -> bool:
        """Find what they named by its name or its room, which needs no AI."""
        about, home = self.why.about, self.home
        rooms, kinds = home.rooms_in(about), kinds_in(about)
        named = home.named(about, rooms, _movable(home))
        # "The TV" can be in any room, but "the lights" of the whole home are too many.
        if not named and len(kinds) == 1 and (rooms or TV_WORDS & set(words(about))):
            room_words = {word for room in rooms for word in home.room_words(room)}
            if not set(words(about)) - COMMON - room_words - KIND_WORDS[min(kinds)]:
                return self._show(self._of_kind())
        found = (self.hass.states.get(device.entity_id) for device in named)
        return self._show({state.entity_id: state for state in found if state})

    def _show(self, states: dict[str, State]) -> bool:
        if not states or any(verbs_of(state) is None for state in states.values()):
            return False
        self.home.show((), states.values())
        return True

    async def async_answer(self, speech: str) -> tuple[str, bool] | None:
        """Answer for the devices that were found, or return nothing.

        The speech says how they are now, if the AI was asked for that.
        """
        why, home = self.why, self.home
        among = {**home.among, **home.shown} or self._of_kind()
        asked = [
            (state, on)
            for state in among.values()
            if verbs_of(state) and (on := self._wanted(state)) is not None
        ]
        if not asked or len(asked) > MOST_TO_LOOK_UP:
            return None
        moved = [one for one in asked if one[0].domain != "binary_sensor"]
        if not (moved or why.sure):
            return None
        if not moved:
            # A sensor sees that a door opens, but not who does it.
            lead = f"I can't tell {'who' if why.who else 'why'}."
            said = await async_add_time(self.hass, home, why.about, speech)
            return f"{lead} {said}", False
        states = [state for state, _ in moved]
        self.names = await self._async_name_people()
        if all(state.state in DEAD for state in states):
            return f"{self._subject(states)} isn't connected right now.", False
        if why.never:
            return await self._async_never(moved)
        total = len(moved)
        if not why.sure and any(on for _, on in moved):
            # "Why is it so bright in here" is about the lights that are on.
            moved = [one for one in moved if one[1]]
        now_so = [one for one in moved if is_on(one[0]) == one[1]]
        speech = speech or self._say_now([state for state, _ in now_so or moved])
        found = await self._async_look_up(now_so or moved)
        if isinstance(found, str):
            return f"{found} {speech}", False
        if not why.period and not now_so:
            # "Why is it on" when it isn't any more.
            known = [one for one in found if one.when]
            last = max(known, key=lambda one: one.when, default=None)
            if not last or why.who or why.happens:
                return self._say_all([last] if last else found, speech)
            return f"{speech} {self._say([last], last=True)}", False
        return self._say_all(found, speech, total)

    async def async_answer_heat(self) -> tuple[str, bool] | None:
        """Answer from a thermostat, which has a temperature to reach for a reason."""
        why, home = self.why, self.home
        if not HEAT.search(why.text) or home.named(why.about, among=home.devices):
            return None
        rooms = home.rooms_in(why.text)
        thermostats = [
            state
            for device in home.others
            if device.domain == "climate" and (not rooms or device.area in rooms)
            if (state := self.hass.states.get(device.entity_id))
        ]
        action = "cooling" if COOLS.search(why.text) else "heating"
        runs = [s for s in thermostats if s.attributes.get("hvac_action") == action]
        thermostats = runs or thermostats
        if not thermostats:
            return None
        if len(thermostats) > 1:
            home.choices = [state.name for state in thermostats]
            return f"Which one: {_either(home.choices)}?", True
        self.names = await self._async_name_people()
        return await self._async_say_heat(thermostats[0], action), False

    async def async_answer_scene(self) -> str | None:
        """Say who started a scene."""
        scenes = [d for d in self.home.others if d.domain == "scene"]
        named = self.home.named(self.why.about, among=scenes)
        state = self.hass.states.get(named[0].entity_id) if len(named) == 1 else None
        if not state or dt_util.parse_datetime(state.state) is None:
            return None
        await self._async_store()
        self.names = await self._async_name_people()
        found = await async_read(
            self.hass, look_up_state, state.entity_id, seek(self.hass, state, True)
        )
        if isinstance(found, str):
            return None
        self.home.shown = {state.entity_id: state}
        cause, at = found.cause, _at(found.when)
        self._draw([found], cause.kind, cause)
        if who := self._who(cause.user):
            return f"{who} did, {at}." if self.why.who else f"{who} started it {at}."
        if cause.kind in (AUTOMATION, SCRIPT):
            return f"“{self._name(cause)}” started it {at}."
        if cause.kind == SPEAKER:
            return f"Someone asked {self._speaker(cause)} for it {at}."
        return f"I can't tell. It was last started {at}."

    async def _async_say_heat(self, state: State, action: str) -> str:
        about, unit = state.attributes, self.hass.config.units.temperature_unit
        self.home.shown = {state.entity_id: state}
        side = "target_temp_low" if action == "heating" else "target_temp_high"
        setting = "temperature" if about.get("temperature") is not None else side
        is_off = state.state == "off"
        await self._async_store()
        found = await async_read(
            self.hass,
            look_up_setting,
            state.entity_id,
            seek(self.hass, state, not is_off),
            None if is_off else setting,
        )
        found = Found(state, not is_off) if isinstance(found, str) else found
        self._draw([found], found.cause.kind, found.cause)
        if is_off:
            said = self._say_set(found, "turned the thermostat off")
            return f"The thermostat is off. {said or self._say_not_set(found, 'turn it off')}"
        now, target = about.get("current_temperature"), about.get(setting)
        if target is None:
            return f"It's {now:g}{unit}." if now is not None else "I can't tell why."
        self.home.cause["target"] = target
        goal = f"{target:g}{unit}"
        set_it = self._say_set(found, f"set the thermostat to {goal}")
        if self.why.who or now is None or CHANGES.search(self.why.text):
            if not set_it:
                set_it = self._say_not_set(found, f"set it to {goal}")
                if not found.when:
                    set_it += f" The thermostat is set to {goal}."
            return f"{set_it[:1].upper()}{set_it[1:]}"
        self.home.cause["now"] = now
        if not set_it and found.when:
            since = _at(found.when).removeprefix("at ")
            set_it = f"the thermostat has been set to {goal} since {since}."
        set_it = set_it or f"the thermostat is set to {goal}."
        runs, name = about.get("hvac_action"), "heat" if action == "heating" else "AC"
        lead = ""
        if runs and (runs == action) == self.why.never:
            lead = f"The {name} {'is' if self.why.never else 'isn’t'} running. "
        return f"{lead}It's {now:g}{unit}, and {set_it}"

    def _say_set(self, found: Found, did: str) -> str:
        """Say who or what set a thermostat, if that was stored."""
        cause = found.cause
        if not found.when:
            return ""
        at, who = _at(found.when), self._who(cause.user)
        if cause.kind in (AUTOMATION, SCRIPT, SCENE):
            return f"“{self._name(cause)}” {did} {at}."
        if cause.kind == PERSON and who:
            return f"{who[:1].lower() + who[1:] if who == 'You' else who} {did} {at}."
        if cause.kind == SPEAKER:
            return f"someone asked {self._speaker(cause)} for that {at}."
        if cause.kind == APP:
            return f"someone {did} with {cause.name} {at}."
        return ""

    def _say_not_set(self, found: Found, do: str) -> str:
        """Say what else it can have been. A thermostat has a schedule of its own."""
        if not found.when or found.cause.kind != UNKNOWN:
            return f"I can't tell {'who' if self.why.who else 'why'}."
        hand = "so it was the thermostat or another app"
        return f"Home Assistant didn't {do}, {hand}. That was {_at(found.when)}."

    def _of_kind(self) -> dict[str, State]:
        """Return all TVs for "who turned off the TV", as none is playing."""
        about = self.why.about
        kinds, rooms = kinds_in(about), self.home.rooms_in(about)
        states = {
            device.entity_id: state
            for device in _movable(self.home)
            if DOMAIN_KINDS.get(device.domain) in kinds
            and (not rooms or device.area in rooms)
            and (state := self.hass.states.get(device.entity_id))
        }
        if TV_WORDS & set(words(about)):
            return {id: state for id, state in states.items() if is_tv(state)}
        return states

    def _wanted(self, state: State) -> bool | None:
        on = wants_on(state, self.why.about)
        # "Why is it so dark in here" is about how the lights are now.
        return is_on(state) if on is None and not self.why.sure else on

    async def _async_look_up(
        self, asked: list[tuple[State, bool]]
    ) -> list[Found] | str:
        sought = [seek(self.hass, state, on) for state, on in asked]
        await self._async_store()
        return await async_read(
            self.hass, look_up_causes, asked[0][0].entity_id, sought, self.why.period
        )

    async def _async_store(self) -> None:
        """Wait until what happened just now is stored too."""
        if "recorder" in self.hass.config.components:
            from homeassistant.components.recorder import (  # noqa: PLC0415
                get_instance,
            )

            await get_instance(self.hass).async_block_till_done()

    async def _async_name_people(self) -> dict[str, str]:
        """Return the name of each user: that of their person, if they have one."""
        names = {
            user.id: "Another app" if user.system_generated else user.name or "Someone"
            for user in await self.hass.auth.async_get_users()
        }
        for state in self.hass.states.async_all("person"):
            if user_id := state.attributes.get("user_id"):
                names[user_id] = state.name
        return names

    def _say_all(
        self, found: list[Found], speech: str, total: int = 0
    ) -> tuple[str, bool]:
        """Say the reason, or ask which one they mean if there are several."""
        known = [one for one in found if one.when]
        if not known:
            if self.why.period:
                return self._say_never_was(found), False
            return f"I can't tell why. {speech}", False
        if len(known) > 1 and may_be_one(self.why.about):
            # "Who turned off the TV" is about the one that went off last.
            known = [max(known, key=lambda one: one.when)]
        groups: list[list[Found]] = []
        for one in sorted(known, key=lambda one: one.when):
            for group in groups:
                near = one.when - group[-1].when < timedelta(minutes=2)
                if one.on == group[0].on and one.cause.key == group[0].cause.key:
                    if near:
                        group.append(one)
                        break
            else:
                groups.append([one])
        if len(groups) > 1 and len(known) <= MOST_TO_CHOOSE:
            self.home.choices = [one.state.name for one in known]
            return f"Which one: {_either(self.home.choices)}?", True
        most = max(groups, key=lambda group: (len(group), group[-1].when))
        return self._say(most, total=total or len(found)), False

    def _say(self, group: list[Found], total: int = 1, last: bool = False) -> str:
        first = group[0]
        states = [one.state for one in group]
        self.home.shown = {state.entity_id: state for state in states}
        cause, on, domain = first.cause, first.on, first.state.domain
        self._draw(group, cause.kind, cause)
        whole = self._whole(states, total)
        did, at = _did(domain, on, whole), _at(first.when)
        name = f"“{self._name(cause)}”"
        who = self._who(cause.user)
        if last:
            did = f"last {did}"
        if cause.kind == AUTOMATION and not who:
            told = say_trigger(self.hass, cause.trigger)
            return f"{name} {did} {at}{f', {told}' if told else ''}."
        if cause.kind in (AUTOMATION, SCRIPT, SCENE):
            if not who:
                return f"{name} {did} {at}."
            ran = "ran" if cause.kind == AUTOMATION else "started"
            return f"{who} {ran} {name} {at}, which {did}."
        if cause.kind == PERSON and who:
            if self.why.who and len(group) == 1 and not last:
                return f"{who} did, {at}."
            return f"{who} {did} {at}."
        if cause.kind == SPEAKER:
            return f"Someone asked {self._speaker(cause)} for {_it(whole)} {at}."
        if cause.kind == APP:
            return f"Someone {did} with {cause.name} {at}."
        if first.by:
            return f"{first.by} {did} {at}."
        return self._say_unknown(group, whole)

    def _say_unknown(self, group: list[Found], whole: str) -> str:
        first = group[0]
        domain, verbs = first.state.domain, verbs_of(first.state)
        hand = BY_HAND.get(domain, "the switch")
        did = f"Home Assistant didn't {_do(domain, first.on, whole)}"
        lead = f"{did}, so it was {hand} or another app."
        way = verbs[0 if first.on else 1].still.removeprefix("has ")
        since = _at(first.when).removeprefix("at ")
        if first.until or len(group) > 1:
            return f"{lead} That was {_at(first.when)}."
        return f"{lead} It's {way} since {since}."

    def _say_now(self, states: list[State]) -> str:
        first = states[0]
        way = verbs_of(first)[0 if is_on(first) else 1].way
        # One TV is often listed more than once under the same name.
        if len({state.name for state in states}) > 1:
            return f"They're all {way}."
        return f"{self._subject(states)} is {way}."

    def _say_never_was(self, found: list[Found]) -> str:
        """Say that it didn't happen in the period they asked about."""
        first = found[0]
        it = "It" if len(found) == 1 else "They"
        verb = verbs_of(first.state)[0 if first.on else 1].never.partition(" ")[2]
        if verb.startswith("been "):
            was = "wasn't" if it == "It" else "weren't"
            return f"{it} {was} {verb.removeprefix('been ')} {self.why.period.said}."
        did = _do(first.state.domain, first.on, "")
        return f"{it} didn't {did.strip()} {self.why.period.said}."

    def _whole(self, states: list[State], total: int) -> str:
        """Return "it", its name, "both of them" or "4 of them"."""
        if len(states) == 1:
            state = states[0]
            known = total == 1 or called(self.home, state, self.why.text)
            return "it" if known else say_name(self.home, state)
        if len(states) < total:
            return f"{len(states)} of them"
        return "both of them" if total == 2 else f"all {total} of them"

    def _subject(self, states: list[State]) -> str:
        known = called(self.home, states[0], self.why.text)
        return known[:1].upper() + known[1:] or say_name(self.home, states[0])

    def _name(self, cause: Cause) -> str:
        """Return what it is called now, or what it was called then."""
        state = self.hass.states.get(cause.entity_id) if cause.entity_id else None
        return state.name if state else cause.name or cause.entity_id

    def _who(self, user: str | None) -> str:
        if not user:
            return ""
        return "You" if user == self.home.asker else self.names.get(user, "Someone")

    def _speaker(self, cause: Cause) -> str:
        if not cause.entity_id:
            return "Assist"
        if area := area_of(self.hass, cause.entity_id):
            return f"{area} speaker"
        state = self.hass.states.get(cause.entity_id)
        return state.name if state else "a speaker"

    async def _async_never(
        self, asked: list[tuple[State, bool]]
    ) -> tuple[str, bool] | None:
        """Say why something didn't happen."""
        why, on, now = self.why, asked[0][1], dt_util.utcnow()
        states = [state for state, _ in asked]
        rest = [one for one in asked if is_on(one[0]) != one[1]]
        found = await self._async_look_up(asked)
        if isinstance(found, str):
            return None
        known = [one for one in found if one.when]
        last = max(known, key=lambda one: one.when, default=None)
        if not rest and last:
            lead = "It did." if why.happens else "It is."
            return f"{lead} {self._say([last])}", False
        states = [state for state, _ in rest] or states
        self.home.shown = {state.entity_id: state for state in states}
        ids = {state.entity_id for state in states}
        automations = find_automations(self.hass, ids, on)
        start = dt_util.as_utc(why.period.start) if why.period else now - A_DAY
        end = dt_util.as_utc(why.period.end) if why.period else now
        stopped = await async_find_stopped(self.hass, automations, start, end)
        if last and stopped and last.when > stopped.at:
            stopped = None
        if not why.happens and not why.period:
            # "Why isn't it on" when someone just turned it off.
            ended = await self._async_look_up([(state, not on) for state in states])
            recent = [
                one
                for one in ended
                if not isinstance(ended, str)
                and one.when
                and now - one.when < RECENT
                and one.cause.kind != UNKNOWN
                and not (stopped and stopped.at > one.when)
            ]
            if recent:
                return self._say_all(recent, "")
        if stopped:
            return await self._async_say_stopped(states, stopped), False
        if off := [state for state in automations if state.state == "off"]:
            self._draw_never(states, on, OFF, off[0])
            names = join([f"“{state.name}”" for state in off])
            return f"{names} {'is' if len(off) == 1 else 'are'} turned off.", False
        if last and (why.period or why.happens) and last.when > start:
            return f"It did. {self._say([last])}", False
        self._draw_never(states, on, NOTHING)
        whole = self._whole(states, len(states))
        whole = "them" if len(states) > 1 else whole
        said = f"Nothing tried to {_do(states[0].domain, on, whole)}."
        ran = [
            (when, state)
            for state in automations
            if (when := state.attributes.get("last_triggered"))
        ]
        if ran:
            when, state = max(ran, key=lambda one: one[0])
            said += f" “{state.name}” last ran {_at(when)}."
        return said, False

    async def _async_say_stopped(self, states: list[State], stopped: Stopped) -> str:
        automation, check = stopped.automation, stopped.check
        about = {"item_id": stopped.item_id, "run_id": stopped.run_id}
        on = self._wanted(states[0])
        self._draw_never(
            states, on, STOPPED, automation, stopped.at, stopped.trigger, about
        )
        sun = say_sun(self.hass, automation.entity_id, stopped.trigger)
        at = _at(stopped.at)
        if sun:
            day = at.partition("at ")[0]
            at = f"{day}{sun}"
        told = say_trigger(self.hass, stopped.trigger)
        lead = f"“{automation.name}” started {at}{f', {told},' if told else ','}"
        if not await self._async_may_see_checks():
            return f"{lead} but one of its checks stopped it."
        if check.alias:
            return f"{lead} but its check “{check.alias}” stopped it."
        if not check.needs:
            return f"{lead} but one of its checks stopped it."
        return f"{lead} but it only runs {check.needs}{f', and {check.was}' if check.was else ''}."

    async def _async_may_see_checks(self) -> bool:
        """Home Assistant shows them to administrators. A speaker can't tell who asks."""
        if not self.home.asker:
            return True
        user = await self.hass.auth.async_get_user(self.home.asker)
        return bool(user and user.is_admin)

    def _draw(self, group: list[Found], kind: str, cause: Cause) -> None:
        """Keep what an app needs to draw the same."""
        first, user = group[0], cause.user
        verbs = verbs_of(first.state)
        drawn: dict[str, Any] = {
            "kind": kind,
            "entity_ids": [one.state.entity_id for one in group],
            "on": first.on,
            "when": dt_util.as_local(first.when).isoformat() if first.when else None,
            "context_id": cause.context,
            "user": user and {"id": user, "name": self.names.get(user, "")},
            "app": cause.name if kind == APP else None,
            "changed_by": first.by or None,
            "states": states_of(first.state, True) if verbs else None,
            "way": verbs[0].way if verbs else None,
        }
        if cause.trigger and cause.trigger.source:
            drawn["trigger"] = _trigger(cause.trigger)
        if cause.entity_id:
            by = {"entity_id": cause.entity_id}
            ids = {"item_id": cause.item_id, "run_id": cause.run_id}
            drawn["by"] = by | {name: value for name, value in ids.items() if value}
        self.home.cause = {k: value for k, value in drawn.items() if value is not None}

    def _draw_never(
        self,
        states: list[State],
        on: bool | None,
        kind: str,
        automation: State | None = None,
        when: datetime | None = None,
        trigger: Trigger | None = None,
        about: dict[str, str] | None = None,
    ) -> None:
        self.home.cause = {
            "kind": kind,
            "entity_ids": [state.entity_id for state in states],
            "on": on,
        }
        if when:
            self.home.cause["when"] = dt_util.as_local(when).isoformat()
        if automation:
            by = {"entity_id": automation.entity_id, **(about or {})}
            self.home.cause["by"] = {name: value for name, value in by.items() if value}
        if trigger:
            self.home.cause["trigger"] = _trigger(trigger)


def _trigger(trigger: Trigger) -> dict[str, str]:
    about = {"source": trigger.source, "entity_id": trigger.entity_id}
    return {name: value for name, value in about.items() if value}


def _did(domain: str, on: bool, what: str) -> str:
    """Return "turned it on", "unlocked it" or "turned on 4 of them"."""
    if domain in WAYS:
        verb = WAYS[domain][0 if on else 1]
        return f"{verb}{'d' if verb.endswith('e') else 'ped' if verb == 'stop' else 'ed'} {what}"
    way = "on" if on else "off"
    return f"turned {what} {way}" if what == "it" else f"turned {way} {what}"


def _do(domain: str, on: bool, what: str) -> str:
    """Return "turn it on" or "unlock it"."""
    if domain in WAYS:
        return f"{WAYS[domain][0 if on else 1]} {what}"
    way = "on" if on else "off"
    return f"turn {what} {way}" if what == "it" else f"turn {way} {what}"


def _at(when: datetime) -> str:
    """Return "at 6:42 PM", or "yesterday at 6:42 PM"."""
    return say_when(when).removeprefix("today ")


def _it(whole: str) -> str:
    return "them" if whole.endswith("them") else "it"


def _either(names: list[str]) -> str:
    return join(names, "or")
