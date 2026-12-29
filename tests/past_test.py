"""Check what counts as a change in a device's history.

Needs no AI. Run it inside the test home: bench.py past
"""

import sys
from datetime import timedelta

from homeassistant.core import State
from homeassistant.util import dt as dt_util

sys.path.insert(0, "/config")
from custom_components.havelo_command_dispatch.past import (  # noqa: E402
    asks_past,
    find_change,
    wants_on,
)

NOW = dt_util.utcnow()


def ago(hours):
    return NOW - timedelta(hours=hours)


START = ago(240)
BEFORE = "before"
# The states with the hours since each began, the hours since each restart, and the
# hours since it last turned on, with None for never.
CASES = {
    "went off and stopped": ([("off", 200), ("on", 50), ("off", 49)], [], 50),
    "twice": ([("off", 200), ("on", 90), ("off", 80), ("on", 9)], [], 9),
    "never": ([("off", 200)], [], None),
    "never, with a restart": ([("off", 400), ("off", 70)], [70.1], None),
    "older records deleted": ([("on", 30), ("off", 29)], [300], 30),
    "older records deleted, still on": ([("on", 30)], [300], 30),
    "on before a restart": ([("on", 70)], [70.1], BEFORE),
    "on before a restart, off since": ([("on", 70), ("off", 20)], [70.1], BEFORE),
    "back after a restart": (
        [("off", 200), ("on", 90), ("unavailable", 70.1), ("on", 70)],
        [70.1],
        90,
    ),
    "lost its connection": (
        [("off", 200), ("on", 90), ("unavailable", 60), ("unknown", 59), ("on", 58)],
        [],
        90,
    ),
    "changed while away": ([("off", 200), ("unavailable", 60), ("on", 50)], [], 50),
    "on since before the records": ([("on", 400)], [], BEFORE),
    "only away": ([("unavailable", 60)], [], None),
}
right = 0
for name, (rows, restarts, wanted) in CASES.items():
    states = [
        State("light.x", value, last_changed=ago(h), last_updated=ago(h))
        for value, h in rows
    ]
    found = find_change(states, True, START, [ago(h) for h in restarts])
    got = BEFORE if found.before else found.when
    right += (
        good := got == (ago(wanted) if isinstance(wanted, (int, float)) else wanted)
    )
    if not good:
        print("FAIL", name, "|", got, "not", wanted)

TEXTS = {
    "when did the smoke detector last go off": True,
    "the smoke detector last go off": True,
    "when was the back door opened": True,
    "did the garage door open last night": True,
    "how long has the back door been open": True,
    "when was the last time the tv was on": True,
    "has the front door been opened today": True,
    "is the back door open": False,
    "did i leave the lights on": False,
    "did you turn off the oven": False,
    "when will it rain": False,
    "when is the dentist": False,
    "dim the lights like last time": False,
    "how long will the dryer take": False,
    "what's last on my shopping list": False,
    "when was the closet light last on": True,
    "tell me when the kettle was last on": True,
    "tell me when the back door was opened": True,
    "tell me when the washer is done": False,
}
for text, wanted in TEXTS.items():
    right += (good := asks_past(text) == wanted)
    if not good:
        print("FAIL", text, "| should be", wanted)
# The device, its class, the question, and whether that is about it turning on.
WANTED = [
    ("light.a", "Closet Light", "", "when was the closet light last on", True),
    ("light.a", "Closet Light", "", "when did the closet light last go off", False),
    ("light.a", "End Table Lamp", "", "when was the end table lamp last on", True),
    ("switch.a", "Tree Plug", "", "when was the tree plug last turned off", False),
    ("cover.a", "Garage Door Opener", "", "when was the garage last closed", False),
    ("binary_sensor.a", "Smoke", "smoke", "when did the smoke alarm last go off", True),
    ("binary_sensor.a", "Smoke", "smoke", "when was the smoke alarm last tested", None),
    (
        "binary_sensor.a",
        "Car Charging",
        "battery_charging",
        "when was the car last charging",
        True,
    ),
    (
        "binary_sensor.a",
        "Car Charging",
        "battery_charging",
        "when did the car finish charging",
        False,
    ),
    ("binary_sensor.a", "Hall", "motion", "when was someone last in the hall", True),
    (
        "binary_sensor.a",
        "Front Door",
        "door",
        "when was the front door last unlocked",
        None,
    ),
    (
        "lock.a",
        "Front Door Lock",
        "",
        "when was the front door lock last unlocked",
        True,
    ),
    ("lock.a", "Front Door Lock", "", "when did i last lock the front door", False),
]
for entity_id, name, kind, text, wanted in WANTED:
    about = {"friendly_name": name, "device_class": kind}
    right += (good := wants_on(State(entity_id, "off", about), text) is wanted)
    if not good:
        print("FAIL", text, "| should be", wanted)
total = len(CASES) + len(TEXTS) + len(WANTED)
print(f"=== {right} of {total} about the past")
sys.exit(right != total)
