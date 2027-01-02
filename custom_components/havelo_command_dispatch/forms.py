"""The form the AI fills in, and how it is explained."""

import re
from itertools import pairwise
from typing import Any

from homeassistant.util import dt as dt_util

from .cameras import SEES
from .home import COMMON, KINDS, Device, Home, words
from .periods import past_period
from .to_do import TO_BUY, TO_DO
from .weather import ABOUT, WHEN

CHAT = "chat"
SIMPLE = [*KINDS.values(), "everything"]
MORE = {
    "climate": "thermostat",
    "humidifier": "humidifier",
    "media_player": "TV or speaker",
    "vacuum": "vacuum",
    "scene": "scene",
    "todo": "list",
}
WEATHER = "weather"
CALENDAR = "calendar"
CAMERA = "camera"
ACTIVITY = "activity"
KIND_WORDS = {
    "lights": {"light", "lamp", "chandelier", "sconce", "pendant"},
    "shades": {
        *("shade", "blind", "curtain", "window", "shutter", "awning", "drape"),
    },
    "fans": {"fan"},
    "switches": {"switch", "plug", "outlet", "socket"},
    "thermostat": {"thermostat", "heat", "heating", "ac", "degree", "radiator"},
    "humidifier": {"humidifier", "dehumidifier"},
    "TV or speaker": {
        *("tv", "television", "telly", "speaker", "music", "song", "volume", "radio"),
    },
    "vacuum": {"vacuum", "vacuuming", "hoover"},
    "scene": {"scene"},
    "list": {"list"},
}

# Enough to know the kind of device without asking the AI again.
MEANS = {
    "thermostat": {
        *("warm", "warmer", "hot", "cold", "cool", "cooler", "chilly", "freezing"),
        "temperature",
    },
    "TV or speaker": {
        *("play", "playing", "pause", "resume", "unpause", "skip", "mute", "unmute"),
        *("loud", "louder", "quiet", "quieter", "watching", "listening"),
        *("noise", "sound"),
    },
    "list": {"buy", "groceries"},
}

SKIPS = re.compile(
    r"\b(except|excluding|but|not|don['’]?t|leave|keep|besides|without|apart|skip"
    r"|others?|only|just)\b",
    re.IGNORECASE,
)
AMOUNT = re.compile(
    r"\d|%|\b(half|halfway|quarters?|thirds?|percent|full|max|maximum|min|minimum|low"
    r"|ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)\b",
    re.IGNORECASE,
)

# One request is one action, unless the words join several.
SEVERAL = re.compile(
    r"\b(and|also|then|plus|but|while|leave|keep)\b|[,;&]", re.IGNORECASE
)
# Without one of these, a question isn't about a reading in the home.
READING = re.compile(
    r"\b(temperature|temps?|thermostat|degrees?|warm|hot|cold|cool|heat|heating|humid|humidity"
    r"|damp|dry|air|co2|carbon|motion|moving|movement|anyone|anybody|someone|somebody"
    r"|doors?|windows?|open|closed|shut)\b",
    re.IGNORECASE,
)
AIR = re.compile(
    r"\b(temperature|temps?|warm|hot|cold|cool|humid|humidity|damp|dry)\b",
    re.IGNORECASE,
)
# Only a shortcut past the first step: without these words, the AI still gets there.
WIDE_HINTS = re.compile(
    r"\b(freezing|cold|colder|chilly|temperature|temp|warmer|loud|louder|quiet|quieter|noisy"
    r"|playing|song|warm (?:up|it|the|my|this)|vacuum|humid|humidity|groceries|store"
    r"|(?:have|has|need|needs|left|got) to do|to-do|chores?|tasks?|errands?|due|overdue)\b",
    re.IGNORECASE,
)
# A question about lights, shades, fans or switches has one of these, or names one.
STATE_WORDS = re.compile(
    r"\b(on|off|open|opened|closed|shut|running|lit|dark|bright|left|leave)\b",
    re.IGNORECASE,
)
LIGHT_HINTS = re.compile(
    r"\b(dim|dimmer|bright|brighter|brighten|dark|darker)\b", re.IGNORECASE
)
# A plain question may only look, never change anything.
QUESTION = re.compile(
    r"^\W*((the )?(temperature|temp|humidity|status)|am i|is|are|was|were|did|does|has|have (i|you|we|they)|which|who|whose|where|when|why|how(?! about)"
    r"|(can|could|will|would) you (tell|check|see)|tell me (if|whether|what|which|how|where|who)"
    r"|what(?! about)|what['’]?s|anyone|anybody|anything|any(?! chance))\b",
    re.IGNORECASE,
)
VERB = re.compile(
    r"\b(turn|switch|set|open|close|shut|dim|start|stop|pause|mute|add)\b",
    re.IGNORECASE,
)
POLITE = re.compile(r"\b(can|could|will|would|may) (you|i|we)\b", re.IGNORECASE)
# Each of these starts something to do. "Go ahead and turn it on" is one thing.
COMMANDS = re.compile(
    r"\b(turn|switch|set|put|open|close|shut|dim|start|stop|pause|mute|add|kill|bring|play"
    r"|run|raise|lower|tell me|remind|send|lock|unlock)\b",
    re.IGNORECASE,
)
_EVENT = (
    r"(when|whenever|once|after|as soon as) (?!(will|is|are|does|do|did|was|were|can|could"
    r"|should|would|have|has|you|possible|more|again|that|ready)\b)\w+"
)
# "When the movie ends, turn the lights off" and "tell me when the washer is done",
# but not "set it to 66, we sleep better when it's cold".
_SAME_THOUGHT = r"(?:(?!\b(?:i|we|he|she|they|it['’]?s|that['’]?s|i['’]?m|we['’]?re|because|since|so)\b)[^,.;])*"
WAITS = re.compile(
    rf"^\W*({_EVENT}|((please|can|could|would|will|you|just|then) )*{COMMANDS.pattern}"
    rf"{_SAME_THOUGHT}\b{_EVENT})",
    re.IGNORECASE,
)
# "Tell me when the kettle was last on" has nothing to wait for.
WHEN_IT_WAS = re.compile(
    rf"\b(tell me|let me know|check|see) when\b{_SAME_THOUGHT}\b(was|were|did|last|went)\b",
    re.IGNORECASE,
)
JOINED = re.compile(r"\s*(?:[,;]|\b(?:and|then|also|plus)\b)\s*", re.IGNORECASE)
# Where the thing to do begins: "is the lamp on? If so, turn it off".
ASK_THEN_DO = re.compile(
    r"\s*(?:[,;?.]\s*(?:and |then |if (?:so|yes|it is|they are)\b,? ?)*|\b(?:and|then)\b(?: then)?)\s*"
    rf"(?=(?:please |just )*{COMMANDS.pattern})",
    re.IGNORECASE,
)
HOW_WARM = re.compile(
    r"\bhow (warm|cold|hot|cool|humid|damp|dry) (is|are) (the|my|our) "
    r"(?!(house|home|weather|air|heat(ing)?|temperature|place|room)\b)\w+",
    re.IGNORECASE,
)
ALL_OF_IT = re.compile(
    r"\b(everything|all|whole|entire|house|home|place|lot|the rest)\b", re.IGNORECASE
)
IN_PLACE = re.compile(
    r"\b(in|inside|at|by|around|near|down|up|out|over) (the|my|our|his|her|their|\w+['’]?s) "
    r"(?!(morning|evening|afternoon|night|meantime|house|home|whole|way|moment|lights?|dark|rain"
    r"|heat(ing)?|shades?|blinds?|fans?|volume|music|sun|minute|weekend)\b)\w+",
    re.IGNORECASE,
)
ASKING = re.compile(
    r"\?|^(what|which|who|where|when|why|how|is|are|was|were|do|does|did|has|have (i|you|we|they)|any"
    r"|anything|can you tell|tell me|check)\b|\b(what['’]?s|how|whether|if)\b",
    re.IGNORECASE,
)

PROMPT = """You turn what a person says at home into actions. Answer only with JSON.
do: on, off, open, close, dim, brighten, set, check, or chat. set is for an exact percent. Use check for questions about the home, it changes nothing. Use chat for anything that is not about lights, shades, fans or switches, such as heating or a cold room, music, TV, noise, locks, cleaning, shopping, sensors, jokes or general questions.
scope: whole home when they mean all of the house, otherwise rooms. where: the rooms they mean. except: rooms they want left alone.
percent: only if they give an amount. Half or halfway is 50, a quarter is 25.
People often describe a problem instead of a command. Dark, or they can't see: lights on. Room too bright: dim lights. Sun or glare: close shades. Hot, stuffy or smelly: fans on. Give one action unless they ask for more than one thing.
This home:
"""

# Every task is explained in one fixed opening, which the AI server keeps read. A task
# explained later would have to be read again each time, which takes over ten seconds.
WIDE, PICK, WHICH, ROOM, FITTING = "ALL", "PICK", "WHICH", "ROOM", "FITS"
THING = "THING"
WIDE_PROMPT = """use every kind of device, and put what before do.
what: lights, shades, fans, switches, everything (lights and fans together), thermostat, humidifier, TV or speaker, vacuum, scene, list, sensor or chat. sensor answers questions about temperature, humidity, air, motion, doors or windows. chat is for when no device in this home can do it: "answer" for a question or conversation, "not possible" when they want something done, such as unlocking a door or playing a certain song or show.
Cold: thermostat warmer. Too loud: TV or speaker quieter. Out of something, or need to buy it: list add. A percent with no device named means lights."""
WEATHER_PROMPT = """
what can also be weather. It answers questions about outdoors: rain, snow, wind, how cold or warm it is or will be outside, and what to wear or bring. about is general for how it looks."""
CALENDAR_PROMPT = """
what can also be calendar. It answers questions about plans: events and appointments, what they have on, or whether they are free or busy."""
CAMERA_PROMPT = """
what can also be camera. It shows live video of a place they want to see, and answers who, what car or what animal is or was there. cameras: the ones that watch that place, "every camera" when they name no place, or "no such camera" when none watches it. about: person, vehicle or animal when they ask about one, otherwise live view."""
ACTIVITY_PROMPT = """
what can also be activity. It sums up how things went at home, only when they ask in general and name no visitor, car, animal, door or device. when: while away, overnight, today, yesterday or this week."""
# Quoting the person first makes a small AI far better at choosing.
PICK_PROMPT = """only look at the listed devices. said: the exact words the person used for the device. device: the listed device those words mean, by any part of its name, or "none of these" when they mean a room, a person, another device or something else. do: what it should do. A question is always check."""
# Asked whether a car's model is "my car", it calls it an electric vehicle and says no.
# It is right once it has named both kinds.
THING_PROMPT = """only find which listed thing a person means, by what it is. said: their words for the thing, not what they want to know about it. means a: what kind of thing that is, in one word. closest: the listed thing nearest to that. which is a: what kind of thing the listed one is, in one word. same kind: "yes" or "no"."""
WHICH_PROMPT = """only find which of the listed devices a person means. said: the exact words they used for those devices. devices: the listed devices those words describe, by name, number, place or what they look like, or "all of them" when they mean every one, the whole room, or don't say which."""
ROOM_PROMPT = """only find the room a person means. place: the exact words they used for the room, empty if they named none. room: the room in this home with that name, that use or another word for it, or "no such room" when this home doesn't have it."""
FITS_PROMPT = """only judge whether a device can do what a person asks. wants: what they want done, in a few words. device: "can do it" or "cannot do it"."""
# These come last, right before the request, as most requests are like them.
EXAMPLES = (
    (
        "it's roasting in the den",
        '{"actions":[{"do":"on","what":"fans","scope":"rooms","where":["den"]}]}',
    ),
    (
        "den lights off and shut the attic shades halfway",
        '{"actions":[{"do":"off","what":"lights","scope":"rooms","where":["den"]},{"do":"close","what":"shades","scope":"rooms","where":["attic"],"percent":50}]}',
    ),
    (
        "shut every shade but not in the den",
        '{"actions":[{"do":"close","what":"shades","scope":"whole home","except":["den"]}]}',
    ),
    ("it's freezing in the den", '{"actions":[{"do":"chat"}]}'),
    (
        "I'm about to read in the den",
        '{"actions":[{"do":"on","what":"lights","scope":"rooms","where":["den"]}]}',
    ),
    ("play some jazz in the den", '{"actions":[{"do":"chat"}]}'),
)
WIDE_EXAMPLES = (
    (
        "I'm freezing",
        '{"actions":[{"what":"thermostat","do":"warmer","scope":"whole home"}]}',
    ),
    (
        "stop the music in the den",
        '{"actions":[{"what":"TV or speaker","do":"pause","scope":"rooms","where":["den"]}]}',
    ),
    (
        "it's so loud in the den",
        '{"actions":[{"what":"TV or speaker","do":"quieter","scope":"rooms","where":["den"]}]}',
    ),
    (
        "skip this one",
        '{"actions":[{"what":"TV or speaker","do":"next","scope":"whole home"}]}',
    ),
    (
        "what's playing",
        '{"actions":[{"what":"TV or speaker","do":"check","scope":"whole home"}]}',
    ),
    ("the floor is dirty", '{"actions":[{"what":"vacuum","do":"start cleaning"}]}'),
    (
        "send the vacuum to its dock",
        '{"actions":[{"what":"vacuum","do":"return home"}]}',
    ),
    (
        "we bought the milk",
        '{"actions":[{"what":"list","do":"remove","items":["milk"]}]}',
    ),
    (
        "is anybody in the den",
        '{"actions":[{"what":"sensor","do":"check","scope":"rooms","where":["den"],"measure":"motion"}]}',
    ),
    ("what do we need to buy", '{"actions":[{"what":"list","do":"check"}]}'),
    ("play some jazz", '{"actions":[{"what":"chat","do":"not possible"}]}'),
)
WEATHER_EXAMPLES = (
    (
        "do I need an umbrella tomorrow",
        '{"actions":[{"what":"weather","do":"check","when":"tomorrow","about":"rain"}]}',
    ),
    (
        "what should I wear tonight",
        '{"actions":[{"what":"weather","do":"check","when":"tonight","about":"temperature"}]}',
    ),
    (
        "how is it looking out there",
        '{"actions":[{"what":"weather","do":"check","when":"now","about":"general"}]}',
    ),
)
CALENDAR_EXAMPLES = (
    (
        "am I free tomorrow",
        '{"actions":[{"what":"calendar","do":"check","when":"tomorrow"}]}',
    ),
    (
        "what do we have on this weekend",
        '{"actions":[{"what":"calendar","do":"check","when":"weekend"}]}',
    ),
)
CAMERA_EXAMPLES = (
    (
        "I want to check on the {0}",
        '{{"actions":[{{"what":"camera","do":"check","cameras":["{0}"],"about":"live view"}}]}}',
    ),
    (
        "has the mail carrier been here yet",
        '{{"actions":[{{"what":"camera","do":"check","cameras":["every camera"],"about":"person"}}]}}',
    ),
    (
        "did a van stop by the igloo",
        '{{"actions":[{{"what":"camera","do":"check","cameras":["no such camera"],"about":"vehicle"}}]}}',
    ),
)
ACTIVITY_EXAMPLES = (
    (
        "how were things here while we were on our hike",
        '{"actions":[{"what":"activity","do":"check","when":"while away"}]}',
    ),
    (
        "was it a quiet night",
        '{"actions":[{"what":"activity","do":"check","when":"overnight"}]}',
    ),
)
WHICH_EXAMPLES = (
    (
        '"it is late so put the fern lamp out and shut the den", turn off: '
        '"Fern Table Lamp", "Den Spots", "Shelf Strip"',
        '{"said":"the fern lamp","devices":["Fern Table Lamp"]}',
    ),
    (
        '"turn the den lights off please", turn off: '
        '"Fern Table Lamp", "Den Spots", "Shelf Strip"',
        '{"said":"the den lights","devices":["all of them"]}',
    ),
    (
        '"open window two in the den and start the fan", open: '
        '"Den Blind 1", "Den Blind 2", "Den Blind 3"',
        '{"said":"window two","devices":["Den Blind 2"]}',
    ),
    (
        '"I can\'t see a thing in the den", turn on: '
        '"Fern Table Lamp", "Den Spots", "Shelf Strip"',
        '{"said":"the den","devices":["all of them"]}',
    ),
)
PICK_EXAMPLES = (
    (
        '"put the fern lamp out" with "Fern Table Lamp" (light in the Den)',
        '{"said":"the fern lamp","device":"Fern Table Lamp","do":"off"}',
    ),
    (
        '"is the grill still on" with "Patio Grill Plug" (switch)',
        '{"said":"the grill","device":"Patio Grill Plug","do":"check"}',
    ),
    (
        '"it is cold in the cat\'s room" with "Cat Feeder" (switch in the Den)',
        '{"said":"the cat\'s room","device":"none of these"}',
    ),
)
THING_EXAMPLES = (
    (
        '"how far did my bike go" with "Canyon Grail 7", "Pixel 9"',
        '{"said":"my bike","means a":"bicycle","closest":"Canyon Grail 7","which is a":"bicycle","same kind":"yes"}',
    ),
    (
        '"is the battery of my camera low" with "Dyson V15"',
        '{"said":"my camera","means a":"camera","closest":"Dyson V15","which is a":"vacuum","same kind":"no"}',
    ),
    (
        '"what is my laptop battery at" with "Pixel 9", "MacBook Air"',
        '{"said":"my laptop","means a":"laptop","closest":"MacBook Air","which is a":"laptop","same kind":"yes"}',
    ),
    (
        '"how charged is my ride" with "Sony WH-1000XM6", "Polestar 4"',
        '{"said":"my ride","means a":"car","closest":"Polestar 4","which is a":"car","same kind":"yes"}',
    ),
    (
        '"how charged is my boat" with "Polestar 4"',
        '{"said":"my boat","means a":"boat","closest":"Polestar 4","which is a":"car","same kind":"no"}',
    ),
)
ROOM_EXAMPLES = (
    ('"lamps on in the {0}"', '{{"place":"{0}","room":"{0}"}}'),
    ('"heat the sauna"', '{{"place":"sauna","room":"no such room"}}'),
    ('"make it brighter"', '{{"place":"","room":"no such room"}}'),
)
FITS_EXAMPLES = (
    (
        '"play the news" with a doorbell',
        '{"wants":"hear the news","device":"cannot do it"}',
    ),
    ('"it is pitch black" with a lamp', '{"wants":"light","device":"can do it"}'),
    ('"I am cold" with a heater', '{"wants":"warmth","device":"can do it"}'),
    (
        '"start the oven" with a robot mop',
        '{"wants":"start the oven","device":"cannot do it"}',
    ),
    (
        '"get me up at eight" with the scene "Slow Morning"',
        '{"wants":"an alarm at eight","device":"cannot do it"}',
    ),
)
ALL_OF_THEM = "all of them"
NONE_OF_THESE = "none of these"
NO_ROOM = "no such room"
FITS = "can do it"
BUY, DO = "need to buy", "need to do"
DONE, ELSE = "already got or did", "not for a list"
USED_UP, ATE = "used up", "ate, drank or made"
FROM_YOU = "want you to do now"
EVERY_CAMERA, NO_CAMERA, LIVE = "every camera", "no such camera", "live view"
# When something happened, for the AI to choose from.
WHILE_AWAY, OVERNIGHT = "while away", "overnight"
SPANS = (WHILE_AWAY, OVERNIGHT, "today", "yesterday", "this week")
# All that is left to choose once they named a day.
DATED = (WHILE_AWAY, "that day")
SHOWS = re.compile(
    r"\b(show|see|look\w*|view|watch|peek|pull up|(going|happening) (on|in|at|out))\b",
    re.IGNORECASE,
)


UP = {"up", "raise", "warmer", "hotter", "higher", "increase", "louder", "crank"}
DOWN = {"down", "lower", "cooler", "colder", "decrease", "reduce", "quieter", "less"}
SMALL_TALK = re.compile(
    r"^\W*(tell me (a|an|some|about|why|how|more|something)|give me (a|an|some)|explain"
    r"|hi|hello|hey|good (morning|night|evening|afternoon)|thanks|thank you|goodbye|bye"
    r"|i love|i['’]?m (bored|sad|happy)|can you (tell|explain)|do you|are you)\b",
    re.IGNORECASE,
)
# Doors, gates and locks only answer questions.
MOVES_DOOR = re.compile(
    r"\b(open|opened|unlock|lock|close|closed|shut|let me in)\b", re.IGNORECASE
)
DOOR = re.compile(r"\b(door|gate|(un)?lock|garage|let me in)s?\b", re.IGNORECASE)
SAYS_DOOR = re.compile(r"\b(door|gate)s?\b", re.IGNORECASE)
SAYS_WINDOW = re.compile(r"\bwindows?\b", re.IGNORECASE)
MOVES = re.compile(
    r"\b(open|close|shut|raise|lower|lift|crack|pull|put|bring|let|drop|move|come|go)\b",
    re.IGNORECASE,
)
# Home Assistant's own sentences skip these words and go all the way.
SLIGHTLY = re.compile(
    r"\b(slightly|part ?way|partially|crack|an inch|a (little|(tiny |little )?bit|touch|hair|tad))\b",
    re.IGNORECASE,
)
# Home Assistant answers these itself.
CLOCK = re.compile(r"\b(timers?|alarms?|time|date|day|weather)\b", re.IGNORECASE)


# Words about the weather. The AI still finds it in other questions.
OUTSIDE = re.compile(
    r"\b(weather|forecast|rain\w*|umbrella|drizzl\w*|showers|downpour|snow\w*|blizzard"
    r"|storm\w*|thunder\w*|sunny|cloudy|overcast|foggy|wind|windy|breezy|muggy|sunscreen"
    r"|jacket|coat|sweater|brolly|outside|outdoors?|uv|(cold|hot|warm|chilly|nice|freezing) out)\b",
    re.IGNORECASE,
)
PLAN_WORDS = re.compile(
    r"\b(calendars?|agenda|appointments?|events?|meetings?|schedules?|scheduled)\b",
    re.IGNORECASE,
)
HAS_TIME = re.compile(
    r"\b(am i|are we|is \w+|will (i|we) be|if (i|we)['’]?(m| am|re| are)) (\w+ )?(free|busy|available|booked)\b"
    r"|\b(any|my|our|have) plans\b",
    re.IGNORECASE,
)
CHANGES_PLANS = re.compile(
    r"^\W*((please|can|could|would|will|you) )*(add|create|put|make|book|schedule|plan|cancel"
    r"|delete|remove|move|reschedule|change)\b.*\b(calendars?|appointments?|events?|meetings?)\b",
    re.IGNORECASE,
)
AHEAD = re.compile(
    r"\b(tonight|overnight|tomorrow|weekend|week|(mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|this (morning|afternoon|evening)|later|will|won['’]?t|going to|gonna)\b|['’]ll\b",
    re.IGNORECASE,
)

# Only a shortcut past the AI, which finds the other ways to ask.
HAPPENED = re.compile(
    r"\b(happen\w*|miss(ed)?|(going|went|gone) on|(catch|caught|fill) (me|us) (up|in)"
    r"|recap|rundown|summary|eventful)\b",
    re.IGNORECASE,
)
# "Overnight" and "this morning" can be behind or ahead.
LOOKS_BACK = re.compile(
    r"^(?!.*\b(tomorrow|tonight|later|next|will|won['’]?t|going to|gonna)\b)"
    r".*\b(was|were|did|been|went|came|happen\w*|miss(ed)?|while|since|last|yesterday"
    r"|overnight|earlier|recap|summary)\b",
    re.IGNORECASE,
)

STARTS_ASKING = re.compile(
    r"^\W*(please )?(((am|will|should|shall|can|do|does|did|has|have) (i|we|it|there|they|he|she|the|my|our|any\w*)"
    r"|is|are|was|were|what|which|who|whose|where|when|why|how|any)\b"
    r"|(tell me|let me know|check|see) (if|whether|what|which|how|where|who|about|the)\b"
    r"|(what|who|where|when|how)['’]?s\b)",
    re.IGNORECASE,
)
# These ask whether or how long something is so, which can be said of several.
IS_SO = re.compile(
    r"^\W*((tell me |let me know )?(if|whether|which|how (long|often|many times))\b"
    r"|is|are|was|were|did|has|have)\b",
    re.IGNORECASE,
)
WHEN_DID = re.compile(
    r"^\W*(tell me |let me know )?(when|what time) (did|was|were)\b", re.IGNORECASE
)
IS_LOCKED = re.compile(r"\b(un)?locked\b", re.IGNORECASE)
# What a question goes on with: "when were the kettle", "and the lamp last on".
THE_OTHER = re.compile(
    r"^\W*(the|my|our|both|all)\b|\b(last|first|yesterday)\b", re.IGNORECASE
)
# "Did the door open and close" is one question.
DID = re.compile(
    r"^\W*(did|has|have|had|when did|how (often|many times) (did|has|have))\b", re.I
)
POINTS_BACK = re.compile(r"\b(it|them|they|that|those|these|this|one|ones)\b", re.I)
NAMED_THING = re.compile(
    r"\b(?:the|my|our|his|her|their|\w+['’]s) (?:(?:last|next|first|other|only|same) )?(\w+)",
    re.IGNORECASE,
)
# General knowledge, not today's weather.
KNOWLEDGE = re.compile(r"^\W*(why|how do|how does|who|explain)\b", re.IGNORECASE)
# "Can I wash the car tomorrow?" may depend on it.
PLANS = re.compile(
    r"^\W*(can|could|should|shall|will|would|do) (i|we|it|there)\b", re.IGNORECASE
)
# "If it rains, close the shades", but not "tell me if it will rain".
ONLY_IF = re.compile(
    r"(?<!tell me )(?<!know )(?<!check )(?<!see )(?<!wonder )(?<!wondering )"
    r"\b(if|unless|when|once) (it|it['’]s|there|there['’]s|the (weather|sun|rain|wind))\b",
    re.IGNORECASE,
)

UNITS = "one two three four five six seven eight nine".split()
TEENS = (
    "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
VALUES = {
    **{word: at + 1 for at, word in enumerate(UNITS)},
    **{word: at + 10 for at, word in enumerate(TEENS)},
    **{word: (at + 2) * 10 for at, word in enumerate(TENS)},
    "a": 1,
}
_UNIT, _TEEN, _TEN = "|".join(UNITS), "|".join(TEENS), "|".join(TENS)
_BIG = rf"(?:{_TEN})(?:[ -](?:{_UNIT}))?|{_TEEN}"
ENDINGS = dict(
    zip(
        "first second third fourth fifth sixth seventh eighth ninth".split(),
        "1st 2nd 3rd 4th 5th 6th 7th 8th 9th".split(),
        strict=True,
    )
)
# Speech-to-text often leaves out the apostrophe.
SPELLED_OUT = {
    **{
        f"{word}s": f"{word}'s" for word in "how what where who when that there".split()
    },
    **{f"{word}nt": f"{word}n't" for word in "is are do does did was have has".split()},
    **{"cant": "can't", "wont": "won't", "couldnt": "couldn't", "dont": "don't"},
    **{"im": "I'm", "ive": "I've", "weve": "we've", "youre": "you're"},
    **{"theyre": "they're", "lets": "let's"},
}
# Said before getting to the point.
FILLER = re.compile(
    r"^(?:\W*\b(?:hey|hi|um+|uh+|erm?|o+h|a+h|hmm+|okay|ok|so|well|alright|right|man|yo|and|like"
    r"|listen|sorry|wait|(?:just a |a )?quick question|by the way)\b)+\W*",
    re.IGNORECASE,
)


def _amount(said: str) -> int:
    return sum(VALUES[word] for word in re.split(r"[ -]", said.lower()))


def with_digits(text: str) -> str:
    """Write amounts as digits: "sixty eight degrees" becomes "68 degrees"."""
    flags = re.IGNORECASE
    # "December twenty-seventh". A first floor keeps its name.
    text = re.sub(
        rf"\b({_TEN})[ -]({'|'.join(ENDINGS)})\b",
        lambda match: f"{_amount(match[1]) // 10}{ENDINGS[match[2].lower()]}",
        text,
        flags=flags,
    )
    text = re.sub(r"\bthirtieth\b", "30th", text, flags=flags)
    text = re.sub(
        rf"\b(a|{_UNIT}) hundred\b",
        lambda match: str(_amount(match[1]) * 100),
        text,
        flags=flags,
    )
    # "At six thirty" is a time, "to three fifty" is a number.
    text = re.sub(
        rf"\b(at|by|until|before|around|after|since) ({_UNIT}) ({_BIG})\b",
        lambda match: f"{match[1]} {_amount(match[2])}:{_amount(match[3])}",
        text,
        flags=flags,
    )
    text = re.sub(
        rf"\b({_UNIT}) ({_BIG})\b",
        lambda match: f"{_amount(match[1])}{_amount(match[2])}",
        text,
        flags=flags,
    )
    text = re.sub(
        rf"\b({_BIG})\b", lambda match: str(_amount(match[1])), text, flags=flags
    )
    return re.sub(
        rf"\b({_UNIT})(?= (degrees?|percent)\b)",
        lambda match: str(_amount(match[1])),
        text,
        flags=flags,
    )


# "I was wondering if it's on" asks the same as "tell me if it's on".
WONDERS = re.compile(
    r"^\W*(?:(?:i was|i['’]?m|just) )*(?:wondering|any idea|do you know) "
    r"(?=(?:if|whether|what|which|who|where|when|how)\b)",
    re.IGNORECASE,
)
# "At what time did it close" asks the same as "what time did it close".
LEADS_IN = re.compile(
    r"^\W*(?:at|on|in|for|about|around) "
    r"(?=(?:what(?! it\b|['’]?s\b)|which(?! case\b)|how)\b)",
    re.IGNORECASE,
)
# "Switch the speaker off" isn't about a switch.
SWITCH = re.compile(
    r"(^\W*|[,.;] ?|\b(?:and|then|please|you|to|just|also|we|i|i['’]ll) )switch"
    r"(?=\b[^,.;]*\b(?:on|off)\b)",
    re.IGNORECASE,
)


BEHIND = re.compile(
    r"\b(yesterday|ago|last (night|week|month|\w+day))\b", re.IGNORECASE
)


def tidy(text: str) -> str:
    """Repair what speech-to-text leaves out, and drop what comes before the point."""
    text = FILLER.sub("", text) or text
    text = WONDERS.sub("tell me ", text)
    text = LEADS_IN.sub("", text)
    text = SWITCH.sub(r"\1turn", text)
    text = re.sub(
        rf"\b({'|'.join(SPELLED_OUT)})\b",
        lambda match: SPELLED_OUT[match[1].lower()],
        text,
        flags=re.IGNORECASE,
    )
    # "Were gonna watch something" is we're, "were the lights on" is not, and neither
    # are "were Alex and Sam home" and "were alex and sam home last night".
    if not BEHIND.search(text):
        text = re.sub(
            r"(^|[,.;] ?|\b(?:so|and|because|since|but|now) )were"
            r" (?!(?:the|any|all|my|our|your|his|her|those|these|there|they|you|we|both"
            r"|some)\b|(?-i:[A-Z]))",
            r"\1we're ",
            text,
            flags=re.IGNORECASE,
        )
    return with_digits(text)


# "Before I go up, what lights are on" asks as much as without the first words.
LATER_QUESTION = re.compile(
    r"^\W*(?:before|while|since|as) (?:[\w'’]+,? ){1,6}?"
    r"(?:which|what|how many|did (?:i|we|you|they|anyone|anybody))\b",
    re.IGNORECASE,
)


# "Garage door openings yesterday" asks how many there were.
COUNTED = re.compile(r"\b(opening|closing)s\b", re.IGNORECASE)


def is_question(text: str) -> bool:
    """Whether this only asks something."""
    if COUNTED.search(text) and not COMMANDS.search(text):
        return True
    if any(p.search(text) for p in (QUESTION, LATER_QUESTION, WHEN_IT_WAS)):
        return True
    # "The washer still running?", but not "could you open the shades?"
    return text.rstrip().endswith("?") and not (
        POLITE.search(text) or VERB.search(text)
    )


def asks_something(text: str) -> bool:
    """Whether any part is a question, as in "close them and tell me the time"."""
    parts = re.split(r"[,.;]|\b(?:and|then|also)\b", text)
    return is_question(text) or any(ASKING.search(part.strip()) for part in parts)


def waits(text: str) -> bool:
    """Whether something should only happen later, once something else has."""
    if WHEN_IT_WAS.search(text):
        return False
    return bool(COMMANDS.search(text) and WAITS.search(text))


def split_doors(home: Home, text: str) -> str:
    """Return what else is asked next to moving a door, or nothing."""
    parts = [part for part in JOINED.split(text) if part.strip()]
    rest = [part for part in parts if not moves_door(home, part)]
    if len(rest) == len(parts) or not any(COMMANDS.search(part) for part in rest):
        return ""
    return " and ".join(rest)


def may_name_place(home: Home, text: str) -> bool:
    """Whether "in the shed" or "the shed lights" may be a room, known or not."""
    if home.rooms_in(text) or not home.rooms:
        return False
    if IN_PLACE.search(text) or HOW_WARM.search(text):
        return True
    said = words(text)
    kinds = {word for names in KIND_WORDS.values() for word in names}
    return any(
        after in kinds and word not in COMMON | kinds and not word.isdigit()
        for word, after in zip(said, said[1:], strict=False)
    )


def names_degrees(home: Home, text: str) -> bool:
    """Whether "set the bedroom to 71" is a temperature and not a brightness."""
    low, high = (15, 27) if home.celsius else (58, 82)
    amounts = [int(amount) for amount in re.findall(r"\b\d+\b", text)]
    # "The bedroom" may have its thermostat in the "Main Bedroom".
    rooms = home.rooms_in(text)
    rooms += [near for room in rooms for near in home.rooms_ending(room)]
    return bool(
        amounts
        and all(low <= amount <= high for amount in amounts)
        and not re.search(r"%|\bpercent\b", text, re.IGNORECASE)
        and not kinds_in(text)
        and any(
            device.domain == "climate" and device.area in rooms
            for device in home.others
        )
    )


def is_one(action: dict[str, Any]) -> bool:
    """Whether an action is about certain devices, not a room."""
    return "device" in action or "devices" in action


def calls_for(text: str, action: dict[str, Any]) -> bool:
    """Whether the words ask for this kind of device without naming it."""
    if action["what"] == "sensor":
        return asks_something(text) and bool(READING.search(text))
    return bool(MEANS.get(action["what"], set()) & set(words(text)))


def asks_opening(home: Home, text: str) -> bool:
    """Whether they ask about a door or window itself, and not the shades on it."""
    if (KIND_WORDS["shades"] - {"window"}) & set(words(text)) or home.named(text):
        return False
    if SAYS_DOOR.search(text):
        return True
    # Without a sensor on it, "is the window open" can only be about the shades.
    called = home.rooms_called(text).values()
    rooms = {*home.rooms_in(text), *(room for some in called for room in some)}
    if not any(d.domain == "cover" and d.area in rooms for d in home.devices):
        rooms |= {near for room in rooms for near in home.rooms_ending(room)}
    return bool(SAYS_WINDOW.search(text)) and any(
        reading.kind == "window" and (not rooms or reading.area in rooms)
        for reading in home.readings
    )


# "Everything that's still playing" is only what plays.
ALL_THAT = re.compile(
    r"\b(?:everything|anything|whatever|all)"
    r"(?: (?:that|which|what|is|are|still|currently|right|now|makes|making)"
    r"|(?:['’]s| that['’]s| it['’]s))* (?!that\b|is\b)(\w+)",
    re.IGNORECASE,
)


def all_that(text: str) -> set[str]:
    """Return the kind of device that "everything that's playing" is about."""
    said = {word for match in ALL_THAT.finditer(text) for word in words(match[1])}
    return {kind for kind, means in MEANS.items() if means & said}


def settle_kinds(
    home: Home, text: str, actions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Trust the kinds of device the person named over the AI's.

    It may call a speaker a switch, or answer "who left the TV on" with a sensor.
    """
    owned = {DOMAIN_KINDS.get(d.domain) for d in (*home.devices, *home.others)}
    said = kinds_in(text) & owned
    # "Stop the noise machine" is a speaker, whatever the AI makes of it.
    if not said and STOPS.search(text) and {"noise", "sound"} & set(words(text)):
        said = {MORE["media_player"]} & owned
        actions = [{**a, "do": "pause"} if a["do"] == "off" else a for a in actions]
    # "Stop everything that's playing" isn't about the lights.
    if only := not said and all_that(text) & owned:
        said = only
        if MORE["media_player"] in only and not ON_OFF.search(text):
            actions = [{**a, "do": "pause"} if a["do"] == "off" else a for a in actions]
    settled = []
    of_opening = asks_opening(home, text)
    for action in actions:
        if of_opening and (action["what"], action["do"]) == ("shades", "check"):
            # "When did the bedroom door close" isn't about the shades in there.
            settled.append({**action, "what": "sensor", "measure": "doors and windows"})
        elif action["what"] == "everything" and (
            only or (said and not ALL_OF_IT.search(text))
        ):
            settled += [{**action, "what": kind} for kind in sorted(said)]
        else:
            settled.append(action)
    # A light or a fan may really be on a plug.
    missing = said & set(MORE.values()) - {action["what"] for action in settled}
    strays = [
        action
        for action in settled
        if not is_one(action)
        and action["what"] not in {*said, WEATHER, CALENDAR, "everything"}
        and action["do"] in ("on", "off", "pause", "check")
        and not calls_for(text, action)
    ]
    if len(missing) == len(strays) == 1:
        at = settled.index(strays[0])
        settled[at] = {**strays[0], "what": missing.pop()}
    return settled


def moves_slightly(text: str) -> bool:
    """Whether to move something a little, not "it's a bit gloomy, open them"."""
    return bool(
        SLIGHTLY.search(text)
        and MOVES.search(text)
        and not re.search(
            r"\b(slightly|little|bit|touch|tad) (too|dark|dim|gloom|bright|sunn|hot|cold"
            r"|warm|cool|chill|stuff|glar)",
            text,
            re.IGNORECASE,
        )
    )


def about_door(text: str) -> bool:
    """Whether a door, gate or lock might be moved."""
    return bool(MOVES_DOOR.search(text) and DOOR.search(text))


def moves_door(home: Home, text: str) -> bool:
    """Whether the person wants a door, gate or lock moved."""
    return bool(
        not is_question(text)
        and not kinds_in(text)
        and (about_door(text) or home.names_door(text))
    )


def kinds_in(text: str) -> set[str]:
    """Find the kinds of device the person named."""
    said = set(words(text))
    return {kind for kind, names in KIND_WORDS.items() if names & said}


def is_several(text: str) -> bool:
    """Whether the person asked for more than one thing."""
    return bool(
        SEVERAL.search(text) or len(kinds_in(text)) > 1 or len(VERB.findall(text)) > 1
    )


# A scene can only start.
STOPS = re.compile(r"\b(stop|off|end|kill|pause|cancel|mute|quiet)\b", re.IGNORECASE)
STARTS = re.compile(
    r"\b(start|run|activate|turn on|switch on|put on|set|time|mode|scene)\b",
    re.IGNORECASE,
)
LEFT_ALONE = re.compile(
    r"\b(?:leave|keep|(?:don['’]?t|do not) (?:touch|stop|pause|turn off|mess with))\s+((?:(?!(?:and|but|then)\b)\w+\s*){1,5})",
    re.IGNORECASE,
)
ON_OFF = re.compile(r"\b(on|off)\b", re.IGNORECASE)


def has_more_parts(text: str) -> bool:
    """Whether something else is asked next to one device."""
    if not is_several(text):
        return False
    # "The den light and the telly" are two kinds for one verb.
    kinds = [found for part in JOINED.split(text) if (found := kinds_in(part))]
    if any(not one & other for one, other in pairwise(kinds)):
        return True
    # "Telly off, music off" has no verb at all.
    return len(COMMANDS.findall(text)) > 1 or len(ON_OFF.findall(text)) > 1


def may_ask_weather(home: Home, text: str) -> bool:
    """Whether this could be about the weather outside.

    "Is it cold?" is about the house. "Is it cold out?" and "will it be cold
    tomorrow?" are not.
    """
    if not home.has(WEATHER) or KNOWLEDGE.search(text):
        return False
    if OUTSIDE.search(text):
        return True
    if not (is_question(text) or ASKING.search(text) or PLANS.search(text)):
        return False
    if kinds_in(text) or home.rooms_in(text):
        return False
    return bool(AHEAD.search(text)) or not READING.search(text)


def asks_ahead(home: Home, text: str) -> bool:
    """Whether this is about weather to come. Home Assistant only knows it now."""
    return bool(home.has(WEATHER) and OUTSIDE.search(text) and AHEAD.search(text))


def _asks(part: str) -> bool:
    return bool(STARTS_ASKING.search(part)) or is_question(part)


def _commands(part: str) -> bool:
    """Whether this part is something to do: "lights off" has no verb."""
    return not _asks(part) and bool(
        COMMANDS.search(part) or (kinds_in(part) and ON_OFF.search(part))
    )


def tells(part: str) -> bool:
    """Whether this says what to do: "open the back door", not "the back door open"."""
    if _asks(part) or not (verb := COMMANDS.search(part)):
        return False
    before = part[: verb.start()]
    named = DOOR.search(before) or SAYS_WINDOW.search(before) or kinds_in(before)
    return not named


def _is_only_verb(part: str) -> bool:
    """Whether this names nothing to do it to: "close yesterday", not "close it"."""
    names = kinds_in(part) or DOOR.search(part) or SAYS_WINDOW.search(part)
    return not (names or POINTS_BACK.search(part) or NAMED_THING.search(part))


def _finishes(question: str, part: str) -> bool:
    """Whether a part without a verb is the rest of a question.

    "Is the lamp and the hall light on" asks about both. "Is it warm, and lights off"
    is a question and something to do.
    """
    if DID.search(question) and _is_only_verb(part):
        return True
    if not (IS_SO.search(question) or WHEN_DID.search(question)):
        return False
    if tells(part):
        return False
    # "Is the door locked" is all of a question, "how often did the door" isn't.
    whole = any(p.search(question) for p in (STATE_WORDS, MOVES_DOOR, IS_LOCKED))
    names_one = kinds_in(question) or DOOR.search(question)
    return bool((names_one and not whole) or THE_OTHER.search(part))


def asks_then_does(text: str) -> tuple[str, str] | None:
    """Split "which lights are on, and turn them off" into what it asks and does."""
    if not (found := ASK_THEN_DO.search(text)):
        return None
    question, command = text[: found.start()], text[found.end() :]
    if not _asks(question) or not _commands(command):
        return None
    return (question, command) if POINTS_BACK.search(command) else None


def questions_and_commands(home: Home, text: str) -> list[str]:
    """Split "lights off, and what's on tomorrow": each needs its own answer.

    One form for both makes the AI forget the question, or change what they only
    asked about.
    """
    runs: list[tuple[str, list[str]]] = []
    for part in filter(None, (part.strip() for part in JOINED.split(text))):
        kind = "do" if _commands(part) else "ask" if _asks(part) else ""
        if runs and runs[-1][0] == "ask" and _finishes(runs[-1][1][-1], part):
            kind = ""
        # "Friday" in "what's on tomorrow and Friday" goes with what came before.
        if runs and kind in ("", runs[-1][0]):
            runs[-1][1].append(part)
        else:
            runs.append((kind, [part]))
    if {kind for kind, _ in runs} != {"ask", "do"}:
        return [text]
    told = [(kind, " and ".join(parts)) for kind, parts in runs]
    # "Which lights are on, and turn them off" can only be read together.
    if any(kind == "do" and POINTS_BACK.search(part) for kind, part in told):
        return [text]
    # And "is it warm in the den, and turn the fan on" is about one room.
    first, second = told[0], told[1]
    if first[0] == "ask" and home.rooms_in(first[1]) and not home.rooms_in(second[1]):
        return [text]
    return _with_rooms(home, told)


def _with_rooms(home: Home, told: list[tuple[str, str]]) -> list[str]:
    """Return each part, with the room that a question about its air leaves out.

    "Close the kitchen shades and tell me the temperature" asks about the kitchen.
    """
    parts: list[str] = []
    for kind, part in told:
        rooms = home.rooms_in(parts[-1]) if parts else []
        elsewhere = home.rooms_in(part) or home.rooms_called(part)
        if kind == "ask" and AIR.search(part) and len(rooms) == 1 and not elsewhere:
            if not any(p.search(part) for p in (OUTSIDE, AHEAD, ALL_OF_IT)):
                part = f"{part.rstrip(' ?.!')} in the {rooms[0]}"
        parts.append(part)
    return parts


def names_unknown(home: Home, text: str) -> bool:
    """Whether this asks about something that isn't in the home, like a pool pump.

    The AI can only pick what is there, so it answers with shades or a door.
    """
    if not is_question(text) or kinds_in(text) or IN_PLACE.search(text):
        return False
    known = set(COMMON).union(*KIND_WORDS.values(), *MEANS.values())
    known |= {word for room in home.rooms for word in home.room_words(room)}
    for device in (*home.devices, *home.others, *home.readings, *home.cameras):
        known.update(words(" ".join((device.name, *device.aliases))))
    return any(
        word not in known
        and not any(p.search(word) for p in (READING, STATE_WORDS, ALL_OF_IT, CLOCK))
        for match in NAMED_THING.finditer(text)
        for word in words(match[1])
    )


def plans_ahead(home: Home, text: str) -> bool:
    """Whether someone wonders about doing something on a coming day."""
    return bool(
        PLANS.search(text)
        and AHEAD.search(text)
        and not CLOCK.search(re.sub(r"\b(to)?day\b", "", text))
        and may_ask_weather(home, text)
    )


def asks_weather(text: str) -> bool:
    """Whether this can only be about the weather."""
    return bool(
        OUTSIDE.search(text)
        and not kinds_in(text)
        and not KNOWLEDGE.search(text)
        and (is_question(text) or ASKING.search(text) or not VERB.search(text))
    )


def asks_calendar(text: str) -> bool:
    """Whether this can only be about the calendar. The AI finds the other ways to ask."""
    return bool(
        (PLAN_WORDS.search(text) or (HAS_TIME.search(text) and AHEAD.search(text)))
        and not kinds_in(text)
        and not OUTSIDE.search(text)
        and not KNOWLEDGE.search(text)
        and (is_question(text) or ASKING.search(text) or not COMMANDS.search(text))
        and not changes_calendar(text)
    )


def changes_calendar(text: str) -> bool:
    """Whether they want an event added, moved or gone."""
    return bool(CHANGES_PLANS.search(text) and not kinds_in(text))


def may_ask_calendar(home: Home, text: str) -> bool:
    """Whether this could be about someone's plans: "am I busy on Friday?"."""
    return bool(
        home.calendars
        and (is_question(text) or ASKING.search(text))
        and not (kinds_in(text) or home.rooms_in(text))
        and not (OUTSIDE.search(text) or KNOWLEDGE.search(text))
        and not READING.search(text)
    )


def may_ask_camera(home: Home, text: str) -> bool:
    """Whether this could be about what a camera sees: "is the plumber here yet?"."""
    return bool(home.cameras and not (kinds_in(text) or changes_calendar(text)))


def may_ask_activity(home: Home, text: str) -> bool:
    """Whether this could be about all that happened: "was it quiet last night?"."""
    return bool(
        home.keeps_watch
        and LOOKS_BACK.search(text)
        and not (kinds_in(text) or VERB.search(text) or KNOWLEDGE.search(text))
        and not (READING.search(text) or MOVES_DOOR.search(text))
    )


def waits_on_weather(text: str) -> bool:
    """Whether something should only happen in some weather."""
    return bool(
        ONLY_IF.search(text)
        and OUTSIDE.search(text)
        and VERB.search(text)
        and not is_question(text)
    )


def needs_wide(home: Home, text: str) -> bool:
    """Whether the words already call for more than lights, shades, fans and switches."""
    if WIDE_HINTS.search(text) or asks_weather(text) or names_degrees(home, text):
        return True
    if may_ask_weather(home, text) and (
        AHEAD.search(text) if not kinds_in(text) else ASKING.search(text)
    ):
        return True
    if may_ask_calendar(home, text) and AHEAD.search(text):
        return True
    if may_ask_camera(home, text) and SHOWS.search(text):
        return True
    if may_ask_activity(home, text) and HAPPENED.search(text):
        return True
    return bool(kinds_in(text) & set(MORE.values())) or bool(
        is_question(text) and READING.search(text) and not kinds_in(text)
    )


def opening(home: Home) -> list[dict[str, str]]:
    """Explain every task, with examples as earlier turns. The same for every request."""
    weather = any(device.domain == "weather" for device in home.others)
    room = home.rooms[0] if home.rooms else "Den"
    tasks = (
        (
            WIDE,
            WIDE_PROMPT
            + (WEATHER_PROMPT if weather else "")
            + (CALENDAR_PROMPT if home.calendars else "")
            + (ACTIVITY_PROMPT if home.keeps_watch else "")
            + (CAMERA_PROMPT if home.cameras else ""),
            WIDE_EXAMPLES
            + (WEATHER_EXAMPLES if weather else ())
            + (CALENDAR_EXAMPLES if home.calendars else ())
            + (ACTIVITY_EXAMPLES if home.keeps_watch else ())
            + tuple(
                (said.format(home.cameras[0].name), reply.format(home.cameras[0].name))
                for said, reply in (CAMERA_EXAMPLES if home.cameras else ())
            ),
        ),
        (PICK, PICK_PROMPT, PICK_EXAMPLES),
        *([(THING, THING_PROMPT, THING_EXAMPLES)] if home.readings else []),
        (WHICH, WHICH_PROMPT, WHICH_EXAMPLES),
        (
            ROOM,
            ROOM_PROMPT,
            tuple(
                (said.format(room), reply.format(room)) for said, reply in ROOM_EXAMPLES
            ),
        ),
        (FITTING, FITS_PROMPT, FITS_EXAMPLES),
    )
    rules = "\n".join(
        f"A request starting with {tag}: {rule}" for tag, rule, _ in tasks
    )
    turns = [{"role": "system", "content": f"{PROMPT}{home.describe()}\n\n{rules}"}]
    for tag, _, examples in tasks:
        for said, reply in examples:
            turns.append({"role": "user", "content": f"{tag}: {said}"})
            turns.append({"role": "assistant", "content": reply})
    for said, reply in EXAMPLES:
        turns.append({"role": "user", "content": said})
        turns.append({"role": "assistant", "content": reply})
    return turns


# What each device can be told to do, when it is picked by name.
VERBS = {
    "light": ("on", "off", "dim", "brighten"),
    "cover": ("open", "close"),
    "fan": ("on", "off", "dim", "brighten"),
    "switch": ("on", "off"),
    "climate": ("warmer", "cooler", "on", "off"),
    "humidifier": ("on", "off"),
    "media_player": (
        *("on", "off", "play", "pause", "next", "previous", "louder", "quieter"),
        *("mute", "unmute"),
    ),
    "vacuum": ("start cleaning", "stop cleaning", "return home"),
    "scene": ("on",),
}
LEVELS = ("light", "cover", "fan", "humidifier", "media_player")
DOMAIN_KINDS = {
    **{**KINDS, **MORE, "weather": WEATHER},
    **{"sensor": "sensor", "binary_sensor": "sensor"},
}


def listed(devices: list[Device]) -> str:
    """List devices with their kind and room, for the AI to pick from."""
    shown = []
    for device in devices:
        kind = "shade" if device.domain == "cover" else device.domain
        kind = MORE.get(device.domain, kind.removeprefix("binary_"))
        the = "" if "'" in (device.area or "") else "the "
        room = f" in {the}{device.area}" if device.area else ""
        shown.append(f'"{device.name}" ({kind}{room})')
    return ", ".join(dict.fromkeys(shown))


def pick_schema(
    devices: list[Device], text: str, or_none: bool = True
) -> dict[str, Any]:
    """Describe the answer to PICK_PROMPT, with what each device can do."""
    asks, said = is_question(text), {"type": "string"}
    amount = {"type": "integer", "minimum": 0, "maximum": 100}
    by_domain: dict[str, list[str]] = {}
    for device in devices:
        by_domain.setdefault(device.domain, []).append(device.name)
    forms = []
    for domain, names in by_domain.items():
        boxes = {"said": said, "device": _choice(*dict.fromkeys(names))}
        verbs = () if asks else VERBS.get(domain, ())
        check = ("check",) if asks_something(text) or not verbs else ()
        amounts = not asks and AMOUNT.search(text)
        if amounts and domain == "climate" and re.search(r"\d", text):
            # "Up 3 degrees" and "to 21 degrees" both need the number.
            moves = _choice("warmer", "cooler", "set")
            forms.append(_answer(**boxes, do=moves, degrees=amount))
            verbs = ("on", "off")
        elif amounts and domain in LEVELS:
            forms.append(_answer(**boxes, do=_choice("set"), percent=amount))
        forms.append(_answer(**boxes, do=_choice(*verbs, *check)))
    if or_none:
        forms.append(_answer(said=said, device=_choice(NONE_OF_THESE)))
    return {"anyOf": forms}


def thing_schema(names: list[str]) -> dict[str, Any]:
    """Describe the answer to THING_PROMPT."""
    text = {"type": "string"}
    return _answer(
        **{"said": text, "means a": text},
        **{"closest": _choice(*names), "which is a": text},
        **{"same kind": _choice("yes", "no")},
    )


def which_schema(names: list[str]) -> dict[str, Any]:
    """Describe the answer to WHICH_PROMPT."""
    some = {"type": "array", "items": _choice(*names), "minItems": 1}
    every = {"type": "array", "items": _choice(ALL_OF_THEM), "minItems": 1}
    devices = {"anyOf": [{**every, "maxItems": 1}, {**some, "maxItems": len(names)}]}
    return _answer(said={"type": "string"}, devices=devices)


# "The lamp", "shade 3" and "the big one" are one device, "some light" isn't.
_ONE_DEVICE = re.compile(
    r"(?<!\bsome )(?<!\bmore )(?<!\bless )(?<!\benough )(?<!\bmuch )(?<!\ba )(?<!\bany )"
    r"\b(light|lamp|bulb|shade|blind|curtain|drape|window|fan|one|number|first|second|third"
    r"|fourth|fifth|sixth|ones)\b(?! (up|of the way)\b)"
    r"|\b(?:leave|keep) the (?:rest|others?)\b",
    re.IGNORECASE,
)


def may_be_one(said: str) -> bool:
    """Whether these words are about one device: "the lamp", not "the lamps"."""
    return bool(_ONE_DEVICE.search(said))


def may_mean_some(home: Home, text: str, room: str, names: list[str]) -> bool:
    """Whether the words may be about some of these devices, not the whole room."""
    if _EVERY_ONE.search(text):
        return False
    if _ONE_DEVICE.search(text):
        return True
    said = set(words(text)) - home.room_words(room) - COMMON
    return any(said & set(words(name)) for name in names)


_EVERY_ONE = re.compile(r"\b(every|each|both|all(?! the way))\b", re.IGNORECASE)


def room_schema(home: Home) -> dict[str, Any]:
    """Describe the answer to ROOM_PROMPT."""
    return _answer(place={"type": "string"}, room=_choice(*home.rooms, NO_ROOM))


def needs_schema() -> dict[str, Any]:
    """Describe the answer to whether something still belongs on a list."""
    return _answer(answer=_choice(BUY, DO, DONE, USED_UP, ATE, ELSE))


def note_schema() -> dict[str, Any]:
    """Describe the answer to what someone told about, and whether it's done."""
    choices = _choice(BUY, DO, DONE, USED_UP, ATE, FROM_YOU, ELSE)
    return _answer(answer=choices, item={"type": "string"})


def play_schema(*kinds: str) -> dict[str, Any]:
    """Describe the answer to what they want to hear or watch."""
    return _answer(called={"type": "string"}, kind=_choice(*kinds))


def fits_schema() -> dict[str, Any]:
    """Describe the answer to FITS_PROMPT."""
    return _answer(wants={"type": "string"}, device=_choice(FITS, "cannot do it"))


def _answer(**boxes: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": boxes, "required": list(boxes)}


def _choice(*options: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(options)}


def schema(home: Home, text: str, wide: bool) -> dict[str, Any]:
    """Describe the form for this request.

    A small AI fills in every box it is shown, so a box only appears when the
    person's words call for it. Only rooms that exist can be filled in.
    """
    skips, amount = bool(SKIPS.search(text)), bool(AMOUNT.search(text))

    # Without a limit the AI can list rooms until it runs out of space.
    def rooms(*domains: str) -> dict[str, Any]:
        """Offer only rooms with this kind of device."""
        among = [d for d in (*home.devices, *home.others) if d.domain in domains]
        found = sorted({d.area for d in among if d.area}) or home.rooms
        return {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": _choice(*found),
        }

    asks = is_question(text)
    check = ["check"] if asks_something(text) else []
    setting = ["set"] if amount else []
    percent = (
        {"percent": {"type": "integer", "minimum": 0, "maximum": 100}} if amount else {}
    )
    degrees = (
        {"degrees": {"type": "integer", "minimum": 1, "maximum": 95}}
        if re.search(r"\d", text)
        else {}
    )
    forms: list[dict[str, Any]] = []

    def form(
        whats: list[str], dos: list[str], extra: dict[str, Any], **required
    ) -> None:
        if asks and whats != [CHAT]:
            dos = [do for do in dos if do == "check"]
        if not dos:
            return
        first = {"what": _choice(*whats), "do": _choice(*dos)}
        if not wide:
            first = {"do": first["do"], "what": first["what"]}
        forms.append(
            {
                "type": "object",
                "properties": {**first, **extra},
                "required": ["what", "do", *required.get("required", ())],
            }
        )

    def placed(
        whats: list[str], dos: list[str], extra: dict[str, Any], *domains: str
    ) -> None:
        # "Whole home" has no room list, so none can be left out. A home without
        # rooms has nothing else to offer.
        if home.rooms:
            form(
                whats,
                dos,
                {"scope": _choice("rooms"), "where": rooms(*domains), **extra},
                required=("scope", "where"),
            )
        form(
            whats,
            dos,
            {
                "scope": _choice("whole home"),
                **({"except": rooms(*domains)} if skips and home.rooms else {}),
                **extra,
            },
            required=("scope",),
        )

    level = ["dim", "brighten", *setting]
    if not (wide and names_degrees(home, text)):
        verbs = ["on", "off", "open", "close", *level, *check]
        placed(SIMPLE, verbs, percent, *KINDS)
    kinds = {device.domain for device in home.others} if wide else set()
    if "climate" in kinds:
        verbs = ["warmer", "cooler", "on", "off", *(["set"] if degrees else [])]
        verbs += check
        placed(["thermostat"], verbs, degrees, "climate")
    if "humidifier" in kinds:
        placed(["humidifier"], ["on", "off", *check, *setting], percent, "humidifier")
    if "media_player" in kinds:
        verbs = ["on", "off", "play", "pause", "next", "previous", "louder", "quieter"]
        verbs += ["mute", "unmute", *check, *setting]
        placed(["TV or speaker"], verbs, percent, "media_player")
    if "vacuum" in kinds:
        form(["vacuum"], ["start cleaning", "stop cleaning", "return home", *check], {})
    scenes = [d.name for d in home.others if d.domain == "scene"]
    if wide and scenes and (STARTS.search(text) or not STOPS.search(text)):
        form(["scene"], ["on"], {"name": _choice(*scenes)}, required=("name",))
    if "todo" in kinds:
        items = {"type": "array", "maxItems": 5, "items": {"type": "string"}}
        form(["list"], ["add", "remove"], {"items": items}, required=("items",))
        about = _choice(TO_BUY, TO_DO)
        form(
            ["list"],
            ["check"],
            {"about": about},
            required=("about",),
        )
    readings = ("sensor", "binary_sensor", "cover")
    if check and kinds & set(readings):
        measures = (
            "temperature",
            "humidity",
            "air quality",
            "motion",
            "doors and windows",
        )
        placed(["sensor"], check, {"measure": _choice(*measures)}, *readings)
        for item in forms[-2 if home.rooms else -1 :]:
            item["required"].append("measure")
    if wide and may_ask_weather(home, text):
        form(
            [WEATHER],
            ["check"],
            {"when": _choice(*WHEN), "about": _choice(*ABOUT)},
            required=("when", "about"),
        )
    if wide and may_ask_calendar(home, text):
        form([CALENDAR], ["check"], {"when": _choice(*WHEN)}, required=("when",))
    if wide and may_ask_camera(home, text):
        names = [camera.name for camera in home.cameras]
        some = {"type": "array", "items": _choice(*dict.fromkeys(names))}
        none = {"type": "array", "items": _choice(EVERY_CAMERA, NO_CAMERA)}
        limits = {"minItems": 1, "maxItems": min(len(names), 4)}
        cameras = {
            "anyOf": [{**some, **limits}, {**none, "minItems": 1, "maxItems": 1}]
        }
        about = _choice(LIVE, *SEES)
        form(
            [CAMERA],
            ["check"],
            {"cameras": cameras, "about": about},
            required=("cameras", "about"),
        )
    if wide and may_ask_activity(home, text):
        spans = DATED if past_period(text, dt_util.now())[0] else SPANS
        form([ACTIVITY], ["check"], {"when": _choice(*spans)}, required=("when",))
    if wide:
        form([CHAT], ["answer", "not possible"], {})
    else:
        forms.append(
            {
                "type": "object",
                "properties": {"do": _choice(CHAT)},
                "required": ["do"],
            }
        )
    return {
        "type": "object",
        "properties": {
            "actions": {
                "type": "array",
                "minItems": 1,
                "maxItems": 4 if is_several(text) else 1,
                "items": {"anyOf": forms},
            }
        },
        "required": ["actions"],
    }
