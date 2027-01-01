"""Doors, small moves, dimming, exceptions, °C, a car and calendars in this home."""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from expect import keeps, moved, no_door, only, only_off, refused

NOT_FOUND = "I can't find that. It may not be exposed to Assist in Home Assistant."
DENTIST = "Dentist at 9 AM"
# The calendars have nothing on the days before and after bin day.
TODAY = datetime.now(ZoneInfo("Europe/London"))
BINS, DAY_BEFORE = (f"{TODAY + timedelta(days=days):%A}" for days in (3, 2))


def missing(changes, speech):
    """Not an answer about whatever else there is."""
    return not changes and speech == NOT_FOUND


ONLY_NOW = "^I can only tell how things are now"
DAY = r"(yesterday|\w+day) at \w"


def says(pattern):
    return lambda c, s: not c and re.search(pattern, s)


CHECKS = {
    "open the driveway gate": refused,
    "could you open the driveway gate": refused,
    "set the driveway gate to 50 percent": refused,
    "crack the driveway gate open a little": refused,
    "open the driveway gate and turn on the lights in the kitchen": no_door,
    "is the driveway gate open": lambda c, s: not c and "closed" in s,
    "open the blackout blind a crack": moved("cover.", 1, 10),
    "close the lounge curtains a little bit": moved("cover.", -25, -1),
    "lower the lounge curtains a third of the way": moved("cover.", -33, -1),
    "dim the lounge a bit": moved("light.", -100, -1),
    "half the brightness in the lounge": moved("light.", -100, -1),
    "turn the kitchen lights way down": moved("light.", -100, -1),
    "turn off all the lights but keep the worktop lights on": keeps("Worktop Lights"),
    "turn off every light except the bedside lamp": keeps("Bedside Lamp"),
    "turn off all the lights except the landing": keeps("Landing"),
    "leave the landing light on but turn off all the others": only_off("Landing"),
    "keep the landing on, the rest of the house is fine": lambda c, s: not c,
    "everything off but leave the bedside lamp on": only_off("Bedside Lamp"),
    "turn on all the lights except the box room": keeps("Box Room Light"),
    "set the lounge heating to 21.5": moved("climate.", 2.5, 2.5),
    "set the lounge heating to 15 degrees": moved("climate.", -4, -4),
    "warm up the lounge a bit": moved("climate.", 1, 1),
    "turn down the music in the kitchen": moved("media_player.", -20, -1),
    "is it cold in the kitchen": lambda c, s: not c and "20°" in s,
    ("boil some water in the kitchen", "yes"): only("Kettle", "on"),
    ("boil some water in the kitchen", "no thanks"): lambda c, s: not c,
    ("turn on the lights in the loft", "the box room"): only("Box Room Light", "on"),
    ("turn on the lights in the loft", "i mean box room"): only("Box Room Light", "on"),
    ("turn on the lights in the loft", "the box room one"): only(
        "Box Room Light", "on"
    ),
    ("turn on the lights in the loft", "turn off the landing light"): only(
        "Landing", "off"
    ),
    "will it rain tomorrow": lambda c, s: not c and "80%" in s and "tomorrow" in s,
    "will it snow at the weekend": lambda c, s: not c and "snow" in s.lower(),
    "how much charge has the leaf got left": lambda c, s: not c and "64%" in s,
    "how much charge does the leaf have": lambda c, s: (
        s == "Nissan Leaf Battery is 64%."
    ),
    "what's the charge on the leaf": lambda c, s: s == "Nissan Leaf Battery is 64%.",
    "how far can the leaf still go": lambda c, s: not c and "171" in s,
    "is the leaf plugged in": lambda c, s: not c and "is plugged in" in s,
    "is it cold in the leaf": lambda c, s: not c and "9°" in s,
    "how much power is the dishwasher using": lambda c, s: not c and "812.4 W" in s,
    "what's the download speed": lambda c, s: not c and "843.1 Mbit/s" in s,
    "are there any leaks": lambda c, s: s == "No, both sensors are clear.",
    "will it rain today": lambda c, s: "8.2" not in s and "rain" in s,
    "which batteries are low": lambda c, s: "18%" in s and "64%" not in s,
    "what is the battery life of my bicycle": lambda c, s: not c and "%" not in s,
    "do i have any events tomorrow": lambda c, s: "Dentist at 9 AM, Lunch" in s,
    "what are we up to tomorrow evening": lambda c, s: "Football practice" in s,
    f"what's on tomorrow and {BINS}": says(
        rf"^Four events tomorrow and on {BINS}: Dentist tomorrow .* and Bin day on {BINS}\.$"
    ),
    # Not the rain gauge, which has "today" in its name.
    f"what's on today and {BINS}": says(rf"^One event .*: Bin day on {BINS}\.$"),
    f"am i free tomorrow or {DAY_BEFORE}": says(
        rf"^Three events tomorrow and on {DAY_BEFORE}: (?!.*Bin day)"
    ),
    f"do i have anything on my calendar from tomorrow to {BINS}": says(
        rf"^Four events from tomorrow to {BINS}: "
    ),
    "am i busy tomorrow": lambda c, s: "Three events tomorrow" in s,
    "when is emma's birthday": lambda c, s: "Emma's birthday is on" in s,
    "when do i see the dentist": lambda c, s: "Dentist is tomorrow at 9 AM" in s,
    "add a haircut to my calendar for friday": lambda c, s: "only read" in s,
    "what's the charge on my car": lambda c, s: s == "Nissan Leaf Battery is 64%.",
    "how many miles are on my car": lambda c, s: "28411" in s,
    "is my car home": lambda c, s: (
        s == "Nissan Leaf's location isn't exposed to Assist in Home Assistant."
    ),
    "is my car plugged in": lambda c, s: "Charging cable is plugged in" in s,
    "what's the battery of my watch": missing,
    "is the pool pump on": missing,
    "is the sprinkler running": missing,
    "is the hallway camera recording": missing,
    "did the kitchen smoke detector last go off": says(rf"(?i)^{DAY}.*, for \d+ "),
    "is the smoke detector ok": lambda c, s: "Smoke is clear" in s,
    "what's the battery of the kitchen smoke detector": lambda c, s: "88%" in s,
    "when was the last time the kettle was on": says(rf"(?i)^{DAY}.*, for \d+ "),
    "when did the carbon monoxide detector last go off": says(
        r"hasn't gone off in the last \d+ days"
    ),
    "when was the smoke detector last tested": says(ONLY_NOW),
    "when did the back door last open": says(
        rf"^The back door has been open since {DAY}"
    ),
    "when was the back door last closed": says(rf"(?i)^{DAY}[^,]*\.$"),
    "did the back door close": says(r"^Back Door is open\.$"),
    "are the floor lamp and the bedside lamp on": lambda c, s: not c,
    "how long were the floor lamp and the bedside lamp on yesterday": lambda c, s: (
        not c
    ),
    "is the back door or the gate open": says(
        r"^Back Door is open\. Driveway Gate is closed\.$"
    ),
    # A question changes nothing, wherever it is split.
    "when were the kettle and the floor lamp last on": says("^Kettle last turned on"),
    "is the gate open": says(r"^Driveway Gate is closed\.$"),
    "when was the gate last open": says(rf"(?i)^{DAY}.*, for \d+ "),
    "did the gate close": says(rf"^The gate has been closed since {DAY}"),
    # Its connection was lost 70 times since.
    "when were the fairy lights last on": says(rf"(?i)^{DAY}.*, for \d+ "),
    "when was the front door last unlocked": says(
        r"^(Today|Yesterday) at .*, for 1 hour"
    ),
    "is the front door locked": says(r"^Front Door Lock is locked\.$"),
    "when was the back door last unlocked": says(ONLY_NOW),
    "turn off the lounge lights and tell me when the kettle was last on": lambda c, s: (
        "light.lounge_ceiling" in c and re.search(rf"(?i){DAY}.*, for \d+ ", s)
    ),
    ("turn on the lights in the loft", "yeah"): lambda c, s: (
        not c and "didn't catch that" in s
    ),
    "mm-hmm": lambda c, s: not c and "didn't catch that" in s,
    "turn off the lounge lights and tell me what's on tomorrow": lambda c, s: (
        only("Lounge Ceiling Light", "off")(c, s) and DENTIST in s
    ),
    "what's on my calendar tomorrow and switch the kettle on": lambda c, s: (
        only("Kettle", "on")(c, s) and DENTIST in s
    ),
    "switch the kettle on and tell me how much charge my car has": lambda c, s: (
        only("Kettle", "on")(c, s) and "64%" in s
    ),
    "what's the tire pressure on the car": lambda c, s: "2.4 bar" in s,
    "the charge of my car": lambda c, s: s == "Nissan Leaf Battery is 64%.",
    "turn off the lounge light and the telly": lambda c, s: (
        {"light.lounge_ceiling", "media_player.lounge_telly"} <= set(c)
    ),
    "what's the pressure of my tyres": lambda c, s: "2.4 bar" in s,
    "is my bike plugged in": missing,
}
