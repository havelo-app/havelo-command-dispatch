"""Questions about the past, in a home with a week of it."""

import re


def says(*parts):
    return lambda c, s: not c and all(re.search(part, s) for part in parts)


def is_said(speech):
    return lambda c, s: not c and s == speech


NOTHING_KEPT = r"^I can only see back to \w+ \d+\.$"

CHECKS = {
    "how long was the garage open yesterday": is_said(
        "It was open for 1 hour 24 minutes, in three stretches."
    ),
    "tell me how long the garage door was open yesterday": says("1 hour 24 minutes"),
    "how long was the garage open": is_said(
        "Yesterday at 5:36 PM, for 1 hour 9 minutes."
    ),
    "was the garage open at 6 pm yesterday": is_said(
        "Yes, it was open from 5:36 to 6:45 PM."
    ),
    "when did the front door open yesterday": is_said(
        "At 7:58 AM, 8:40 AM, 3:30 PM and 6:22 PM."
    ),
    "did the front door open yesterday": is_said("Yes, 4 times, last at 6:22 PM."),
    "how often did the front door open this past week": says(
        r"^27 times, 9 of them on"
    ),
    "how often does the back door open": says(r"^Twice in the past week, both on"),
    "did the back door open yesterday": is_said(
        "No, the back door stayed closed yesterday."
    ),
    "did the back door open 20 days ago": says(NOTHING_KEPT),
    "when did the smoke detector last go off": says(
        r"^\w+ at 6:12 PM, for 4 minutes\.$"
    ),
    "did the smoke alarm go off this week": says(
        r"^Yes, on \w+ at 6:12 PM, for 4 minutes"
    ),
    "did the den window open yesterday": is_said(
        "Yes, at 4:05 PM, for 7 hours 55 minutes."
    ),
    "what's the high on friday": lambda c, s: not c and "got up" not in s,
    "which doors opened yesterday": says("Front Door opened 4 times", "Garage Door"),
    "were any lights on last night": says("Porch Light was on", "Closet Light was on"),
    "how long were the closet light and the porch light on yesterday": says(
        "Porch Light was on for 5 hours", "Closet Light was on for 1 hour 30 minutes"
    ),
    "how long was the front door unlocked yesterday": says("7 minutes, in two"),
    "is the back door open": is_said("Back Door is closed."),
    "turn on the porch light and tell me how long the garage was open yesterday": (
        lambda c, s: list(c) == ["light.porch"] and "1 hour 24 minutes" in s
    ),
}
