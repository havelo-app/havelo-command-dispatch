"""A car, phones and a watch with everything their integrations report."""

import re

NOT_FOUND = "I can't find that. It may not be exposed to Assist in Home Assistant."
CAR = "2024 Cadillac Lyriq"


def says(*parts):
    return lambda c, s: not c and all(part in s for part in parts)


def missing(changes, speech):
    return not changes and speech == NOT_FOUND


CHARGE = says(f"{CAR} Charge State is 50%.")

LEVELS = says("Litter level is 90%", "Waste drawer is 43%")

CHECKS = {
    "is the car home": says("I can't tell for sure", "Charge Location is on"),
    "where is my car": says("I can't tell for sure", "Charge Location is on"),
    "is my car in the garage": says("I can't tell for sure"),
    "how charged is my car": CHARGE,
    "what is the charge level of my car": CHARGE,
    "what is the battery life of my car": CHARGE,
    "what's my car battery at": CHARGE,
    "what's the battery level of my car": CHARGE,
    "how full is my car": CHARGE,
    "car battery level": CHARGE,
    "what's my car's charge limit": says("Target Charge Level is 80%"),
    "how far can my car go": lambda c, s: "146.6" in s and "235.9" not in s,
    "how many miles are on my car": lambda c, s: "11376" in s and "18308" not in s,
    "what's the tire pressure on my car": lambda c, s: s.count("psi") == 4,
    "is my car charging": lambda c, s: "Galaxy" not in s and "charging" in s.lower(),
    "when was my car last plugged in": lambda c, s: re.search(
        r"last plugged in (yesterday|\w+day) at", s
    ),
    "is my car locked": says("I can't find that"),
    "did i lock the car": missing,
    "did i lock up": says("Front Door Lock is locked."),
    "what's the battery level of the galaxy tab": says("Galaxy Tab S11", "67%"),
    "what's the battery of my watch": says("Galaxy Watch 8", "71%"),
    "what is the battery life of my bicycle": missing,
    "is the pool pump running": missing,
    "how full is the litter box": LEVELS,
    "is the litter box full": LEVELS,
    "does the litter box need to be emptied": LEVELS,
    "how full is the waste drawer": lambda c, s: "43%" in s and "90%" not in s,
    "what is the litter box doing": says("docked"),
}
