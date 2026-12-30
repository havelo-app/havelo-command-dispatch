"""What happened at home, for two people who come and go, one of whom asks.

DRAWN checks what an app gets to draw. It has to say the same as the sentence.
"""

import re


def says(*parts):
    return lambda c, s: not c and all(re.search(part, s) for part in parts)


def is_said(speech):
    return lambda c, s: not c and s == speech


OUT = is_said(
    "Someone came to the front door twice, and the garage door was open for 20 minutes."
)
LAST_NIGHT = is_said(
    "The water heater leak sensor went off at 9:14 PM, for 6 minutes. The back door"
    " opened once, and Alex came home."
)

CHECKS = {
    "what happened while we were out": OUT,
    "did anything happen while we were gone": OUT,
    "what did we miss while everyone was away": OUT,
    "catch me up on what happened since we left": OUT,
    "anything going on while nobody was home": OUT,
    "how was the house while we were at the beach": OUT,
    # Sam was home then.
    "what happened while I was out": is_said(
        "Nobody came by, and no door or window opened."
    ),
    "what happened last night": LAST_NIGHT,
    "did I miss anything last night": LAST_NIGHT,
    "did anything happen while we were asleep": LAST_NIGHT,
    "was it a quiet night": LAST_NIGHT,
    "give me a rundown of last night": LAST_NIGHT,
    "what happened yesterday": says(
        r"^The water heater leak sensor went off at 9:14 PM, for 6 minutes\."
        r" Someone came to the front door 4 times, and the garage door opened twice\.$"
    ),
    "what happened in the garage yesterday evening": is_said(
        "The camera saw a vehicle at 6:40 PM, and the door was open for 7 minutes."
    ),
    "what happened in the kitchen yesterday": is_said("The back door opened once."),
    "did anything happen in the den yesterday": is_said(
        "No, no door or window opened yesterday."
    ),
    "what happened in the backyard yesterday": is_said("Nobody was there yesterday."),
    "what happened in the backyard on the porch yesterday": says("saw someone 4 times"),
    "did anything happen four days ago": says(
        r"^No, nobody came by on \w+, and no door or window opened\.$"
    ),
    "what happened two days ago": says(r"^Alex was out for 2 hours, and Sam was out"),
    "what happened six days ago": says(
        r"^The house alarm went off at 1:05 PM, for 4 minutes\."
    ),
    "what happened today": says(""),
    "what happened this past week": says(
        r"^The water heater leak sensor went off yesterday at 9:14 PM, for 6 minutes\."
        r" The house alarm went off on \w+ at 1:05 PM, for 4 minutes\."
        r" Someone came to the front door 4 times and was in the backyard on \w+ at"
        r" 11:00 AM\.$"
    ),
    # Other questions about that time.
    "did anyone come by while we were out": says("^Front Doorbell saw someone twice"),
    "was anyone at the front door while we were out": is_said(
        "Yes, twice, last at 3:12 PM."
    ),
    "did the back door open while we were out": is_said(
        "No, the back door stayed closed while you were out."
    ),
    "was the kitchen light on while we were at work": says("^No.* while you were out"),
    # About one thing, or not about the home.
    "did the back door open last night": is_said("Yes, at 10:05 PM, for 1 minute."),
    "was anyone in the backyard yesterday": says("^No"),
    "show me the backyard": is_said("Here's the backyard."),
    "what's going on in the backyard": is_said("Here's the backyard."),
    "turn on the kitchen light": lambda c, s: list(c) == ["light.kitchen"],
    "what happened to the dinosaurs": says("(?i)dinosaur|asteroid|extinct|million"),
}


def lists(*wanted, **quiet):
    """Check what is drawn, in order, and what stayed quiet."""

    def test(extra):
        activity = extra.get("activity") or {}
        drawn = [
            (h["entity_id"].split(".")[1], len(h["times"])) for h in activity["history"]
        ]
        return drawn == list(wanted) and quiet.items() <= activity["quiet"].items()

    return test


ACTIVITY = {
    "what happened while we were out": lists(
        ("front_doorbell_person", 2),
        ("garage_door", 1),
        # The last one to leave and the first to come home.
        ("sam", 1),
        ("alex", 1),
        cameras=1,
        # Not the one that was open all along.
        doors=1,
        windows=1,
        locks=1,
        alarms=3,
    ),
    "what happened last night": lists(
        ("water_heater_leak", 1), ("back_door", 1), ("alex", 1)
    ),
    "did anything happen four days ago": lists(),
    "what happened in the garage yesterday evening": lists(
        ("garage_car", 1), ("garage_door", 1)
    ),
    "did the back door open last night": lambda extra: "activity" not in extra,
}
