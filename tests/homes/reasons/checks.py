"""Why something changed, who did it, and why something didn't happen."""

import re

AT = r"(yesterday )?at \d{1,2}(:\d\d)? [AP]M"


def says(form):
    """Nothing changed, and the reply is this, whatever the time is."""
    return lambda c, s: not c and re.fullmatch(form.replace("{at}", AT), s)


def is_off(changes):
    return all(new["state"] == "off" for _, new in changes.values())


MOTION = says(
    "“Hallway motion” turned it on {at}, when there was motion in the Hallway."
)
ALEX_DID = says("Alex did, {at}.")
SUNSET = says("“Sunset lights” turned on 4 of them {at}.")
NOT_AWAY = says(
    "“Away lights” started {at}, but it only runs when Alex is away, and Alex was home."
)
NOT_SET = says(
    "Home Assistant didn't set it to 70°F, so it was the thermostat or another app."
    " That was {at}."
)

ONLY_LOCK = says("I can only see its lock. Front Door Lock is unlocked.")

CHECKS = {
    # It has no sensor, and the back door is another door.
    "why is the front door open": ONLY_LOCK,
    "is the front door open": ONLY_LOCK,
    "who opened the front door": ONLY_LOCK,
    "is the back door open": says("Back Door is open."),
    "which doors are open and close them": says(
        "Back Door is open. I can't open, close or lock doors."
    ),
    "why is the porch light on": MOTION,
    "why did the porch light turn on": MOTION,
    "how come the porch light is on": MOTION,
    "what turned on the porch light": MOTION,
    "do you know what made the porch light come on": MOTION,
    "is there a reason the porch light is still on": MOTION,
    "why are the living room lights on": SUNSET,
    "who turned off the TV": ALEX_DID,
    "why isn't the TV on": says("Alex turned it off {at}."),
    "who switched the living room TV off": ALEX_DID,
    "why is the TV off": says("Alex turned it off {at}."),
    "why did the counter light turn off": says(
        "Sam started “Movie Night” {at}, which turned it off."
    ),
    "who turned on the bedside lamp": says(
        "Someone asked Bedroom Speaker for it {at}."
    ),
    "why is the garage light on": says(
        "Home Assistant didn't turn it on, so it was the switch or another app."
        " It's been on since .*"
    ),
    "who opened the patio shade": ALEX_DID,
    "who unlocked the front door": says("Keypad unlocked it {at}."),
    "why is the heat on": says(
        "It's 67°F, and “Good morning” set the thermostat to 70°F {at}."
    ),
    "why did the living room heat last change": NOT_SET,
    "who turned up the living room thermostat": NOT_SET,
    "why is the living room heat not running": says(
        "It's 70°F, and the thermostat has been set to 70°F since .*"
    ),
    "who set the thermostat to 70": says(
        "“Good morning” set the thermostat to 70°F {at}."
    ),
    "why is the den fan running": says("Someone turned it on with Apple Home {at}."),
    ("why are the kitchen lights on", "the sink light"): says(
        "Alex turned it on {at}."
    ),
    "why didn't the back yard light turn on": NOT_AWAY,
    "why isn't the back yard light on": NOT_AWAY,
    "why didn't the garden light come on": says("“Garden at dusk” is turned off."),
    "why didn't the closet light turn on": says("Nothing tried to turn it on."),
    "why did the porch light turn on yesterday": says(
        "(It didn't turn on yesterday|“Hallway motion” .*)."
    ),
    "who locked the front door": says("Alex locked it .*"),
    "who triggered movie night": says("Sam did, {at}."),
    "who has been messing with the thermostat": says(
        "“Good morning” set the thermostat to 70°F {at}."
    ),
    "why is it so bright in the living room": SUNSET,
    ("who turned it on", "the porch light"): MOTION,
    "when did the porch light turn on and who turned it on": MOTION,
    "who asked for the bedside lamp": says(
        "Someone asked Bedroom Speaker for it {at}."
    ),
    "why did the attic light turn on while we were out": says(
        "Home Assistant didn't turn it on, so it was the switch or another app."
        " That was .*"
    ),
    # That automation only turns it off.
    "why isn't the attic light on": says("Nothing tried to turn it on."),
    "why didn't the porch light come on": says("It did. “Hallway motion” .*"),
    "who opened the back door": says("I can't tell who. The back door .*"),
    "why is it so dark in the closet": says("I can't tell why. .*"),
    "why is the sky blue": lambda c, s: not c and "sky" in s.lower(),
    ("turn on the reading lamp", "who turned on the reading lamp"): (
        lambda c, s: len(c) == 1 and re.fullmatch(f"You did, {AT}.", s)
    ),
    # These come last, as they change who turned them on.
    "which lights are on and turn them off": lambda c, s: (
        s.startswith("9 lights are on") and is_off(c) and len(c) == 9
    ),
    "is the porch light on? if so, turn it off": lambda c, s: (
        list(c) == ["light.porch"] and is_off(c)
    ),
    "is the attic light on and turn it off": says(".*[Oo]ff.*"),
}
