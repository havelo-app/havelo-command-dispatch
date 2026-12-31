"""Check how questions that ask why are read, and how an automation's checks are said.

Needs no AI. Run it inside the test home: bench.py past
"""

import asyncio
import sys
import tempfile

from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

sys.path.insert(0, "/config")
from custom_components.havelo_command_dispatch import automations  # noqa: E402
from custom_components.havelo_command_dispatch.causes import Trigger  # noqa: E402
from custom_components.havelo_command_dispatch.home import Device, Home  # noqa: E402
from custom_components.havelo_command_dispatch.why import read_why  # noqa: E402

PORCH = Device("light.porch", "light", "Porch Light", (), "Porch")
FAN = Device("fan.den", "fan", "Den Fan", (), "Den")
TV = Device("media_player.tv", "media_player", "Living Room TV", (), "Living Room")
GARAGE = Device("cover.garage", "cover", "Garage Door", (), "Garage")
HOME = Home([PORCH, FAN], [TV, GARAGE], {}, [GARAGE], [], [])
# What it asks about the home, and whether they expected something that isn't so.
READ = {
    "why is the porch light on": ("is the porch light on", False),
    "why the porch light is on": ("is the porch light on", False),
    "why's the porch light still on": ("is the porch light on", False),
    "who turned on the porch light": ("is the porch light on", False),
    "who turned the porch light off": ("is the porch light off", False),
    "who just switched off the porch light": ("is the porch light off", False),
    "who left the porch light on": ("is the porch light on", False),
    "who left the garage door open": ("is the garage door open", False),
    "who's opened the garage door": ("is the garage door open", False),
    "what made the porch light come on": ("did the porch light come on", False),
    "what's keeping the den fan on": ("is the den fan on", False),
    "what caused the den fan to turn off": ("did the den fan turn off", False),
    "how did the porch light turn on": ("did the porch light turn on", False),
    "why did the porch light turn on by itself": ("did the porch light turn on", False),
    "why isn't the porch light on": ("is the porch light on", True),
    "why is the porch light not on": ("is the porch light on", True),
    "why didn't the porch light turn on": ("did the porch light turn on", True),
    "why won't the porch light turn on": ("did the porch light turn on", True),
    "why doesn't the den fan turn on": ("did the den fan turn on", True),
    "the porch light is on, do you know why": ("is Porch Light on", False),
    "when did the porch light turn on and who turned it on": (
        "is Porch Light on",
        False,
    ),
    "why are the lights on, the porch light": ("is Porch Light on", False),
    "who turned it on, the porch light": ("is Porch Light on", False),
    "who turned it on": None,
    "why is the vacuum running": None,
    "why is the sky blue": None,
    "why is the moon out": None,
    "who opened the first supermarket": None,
    "how did the den fan do": None,
    "is the porch light on": None,
    "what's on tv": None,
    "who is at the door": None,
}
STATES = {
    "person.alex": ("home", {"friendly_name": "Alex"}),
    "zone.home": ("1", {"friendly_name": "Home"}),
    "binary_sensor.window": (
        "off",
        {"friendly_name": "Den Window", "device_class": "window"},
    ),
    "sensor.outside": (
        "64",
        {"friendly_name": "Outside Temperature", "unit_of_measurement": "°F"},
    ),
    "input_boolean.guests": ("on", {"friendly_name": "Guest mode"}),
    "light.porch": ("off", {"friendly_name": "Porch Light"}),
}
ALEX_AWAY = {"condition": "state", "entity_id": "person.alex", "state": "not_home"}
WAS_HOME = {"condition/0/entity_id/0": {"result": False, "state": "home"}}
# The condition, what the run found, what that needs and how it was.
CHECKS = [
    (ALEX_AWAY, WAS_HOME, "when Alex is away", "Alex was home"),
    (
        {"condition": "state", "entity_id": "zone.home", "state": "0"},
        {"condition/0/entity_id/0": {"result": False, "state": "1"}},
        "when everyone's away",
        "",
    ),
    (
        {"condition": "numeric_state", "entity_id": "zone.home", "below": 1},
        {},
        "when everyone's away",
        "",
    ),
    (
        {"condition": "numeric_state", "entity_id": "sensor.outside", "below": 60},
        {"condition/0/entity_id/0": {"result": False, "state": 64.0}},
        "when Outside Temperature is below 60°F",
        "it was 64°F",
    ),
    (
        {"condition": "state", "entity_id": "binary_sensor.window", "state": "on"},
        {"condition/0/entity_id/0": {"result": False, "state": "off"}},
        "when Den Window is open",
        "Den Window was closed",
    ),
    (
        {
            "condition": "not",
            "conditions": [
                {
                    "condition": "state",
                    "entity_id": "input_boolean.guests",
                    "state": "on",
                }
            ],
        },
        {
            "condition/0/conditions/0": {"result": True},
            "condition/0/conditions/0/entity_id/0": {"result": True, "state": "on"},
        },
        "when Guest mode isn't on",
        "Guest mode was on",
    ),
    (
        {"and": [{"condition": "sun", "after": "sunset"}, ALEX_AWAY]},
        {
            "condition/0/conditions/0": {"result": True},
            "condition/0/conditions/1": {"result": False},
            "condition/0/conditions/1/entity_id/0": {"result": False, "state": "home"},
        },
        "when Alex is away",
        "Alex was home",
    ),
    ({"condition": "sun", "after": "sunset"}, {}, "after sunset", ""),
    (
        {"condition": "sun", "after": "sunset", "before": "sunrise"},
        {},
        "when it's dark",
        "",
    ),
    ({"condition": "sun", "after": "sunset", "after_offset": "-00:30:00"}, {}, "", ""),
    (
        {"condition": "time", "after": "17:00:00", "before": "23:00:00"},
        {},
        "between 5:00 PM and 11:00 PM",
        "",
    ),
    (
        {"condition": "time", "weekday": ["mon", "tue", "wed", "thu", "fri"]},
        {},
        "on weekdays",
        "",
    ),
    (
        {"condition": "time", "after": "input_datetime.dusk"},
        {},
        "",
        "",
    ),
    (
        {"condition": "light.is_on", "target": {"entity_id": "light.porch"}},
        {},
        "when Porch Light is on",
        "",
    ),
    ("{{ is_state('sun.sun', 'below_horizon') }}", {}, "", ""),
]
# What Home Assistant calls a trigger, the device's new state, and how that is said.
TRIGGERS = [
    ("sun event sunset", "", ""),
    ("time", "", ""),
    ("Home Assistant starting", "", "when Home Assistant started"),
    ("state of person.alex", "not_home", "when Alex left"),
    ("state of person.alex", "home", "when Alex came home"),
    ("state of binary_sensor.window", "on", "when Den Window opened"),
    (
        "numeric state of sensor.outside",
        "64",
        "when Outside Temperature was 64°F",
    ),
    ("state of sensor.gone", "on", ""),
]


async def main():
    hass = HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    dr.async_setup(hass)
    for registry in (ar, dr, er):
        await registry.async_load(hass, load_empty=True)
    automations.async_should_expose = lambda *_: True
    for entity_id, (value, about) in STATES.items():
        hass.states.async_set(entity_id, value, about)
    right = total = 0

    def check(name, got, wanted):
        nonlocal right, total
        total += 1
        right += got == wanted
        if got != wanted:
            print("FAIL", name, "|", got, "not", wanted)

    for text, wanted in READ.items():
        why = read_why(HOME, text, dt_util.now())
        check(text, why and why.sure and (why.about, why.never) or None, wanted)
    for config, results, needs, was in CHECKS:
        steps = {"condition/0": {"result": False}, **results}
        trace = {
            "config": {"conditions": [config]},
            "trace": {path: [{"result": result}] for path, result in steps.items()},
        }
        found = automations.Checks(hass, trace).stopped_by()
        check(config, (found.needs, found.was), (needs, was))
    # A check among the actions stops the rest of them too.
    trace = {
        "config": {"actions": [{"delay": 1}, ALEX_AWAY]},
        "trace": {
            "action/0": [{"result": {"done": True}}],
            "action/1": [{"result": {"result": False}}],
            "action/1/entity_id/0": [{"result": {"result": False, "state": "home"}}],
        },
    }
    found = automations.Checks(hass, trace).stopped_by()
    check("among the actions", found and found.needs, "when Alex is away")
    for source, value, wanted in TRIGGERS:
        entity_id = source.split()[-1] if "." in source else ""
        check(
            source,
            automations.say_trigger(hass, Trigger(source, entity_id, value)),
            wanted,
        )
    await hass.async_stop(force=True)
    print(f"=== {right} of {total} reasons")
    return right == total


sys.exit(not asyncio.run(main()))
