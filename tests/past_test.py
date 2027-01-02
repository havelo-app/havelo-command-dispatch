"""Check what counts as a change in a device's history, and which dates are meant.

Needs no AI. Run it inside the test home: bench.py past
"""

import re
import sys
from datetime import datetime, timedelta

from homeassistant.core import State
from homeassistant.util import dt as dt_util

sys.path.insert(0, "/config")
from custom_components.havelo_command_dispatch.comparing import (  # noqa: E402
    compare,
    compare_with_then,
)
from custom_components.havelo_command_dispatch.forms import (  # noqa: E402
    tidy,
)
from custom_components.havelo_command_dispatch.happened import (  # noqa: E402
    find_trips,
    trips_on,
    without_trip,
)
from custom_components.havelo_command_dispatch.looking_back import (  # noqa: E402
    sum_up,
)
from custom_components.havelo_command_dispatch.over_time import (  # noqa: E402
    Time,
    ask,
    find_times,
)
from custom_components.havelo_command_dispatch.past import (  # noqa: E402
    asks_past,
    find_change,
    wants_on,
)
from custom_components.havelo_command_dispatch.periods import (  # noqa: E402
    past_period,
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
# The same kind of records from 200 to 0 hours ago: how often it was on in the past
# 100 hours, how many hours in total, and since how many hours that is known.
TIMES = {
    "twice": (
        [("off", 200), ("on", 90), ("off", 80), ("on", 9), ("off", 8)],
        [],
        2,
        11,
    ),
    "still on": ([("off", 200), ("on", 5)], [], 1, 5),
    "never": ([("off", 200)], [], 0, 0),
    "on when it began": ([("on", 150), ("off", 90)], [], 1, 10),
    "all the time": ([("on", 150)], [], 1, 100),
    "lost its connection": (
        [("off", 200), ("on", 50), ("unavailable", 48), ("on", 47), ("off", 40)],
        [],
        1,
        10,
    ),
    "restarted": ([("off", 200), ("on", 50), ("on", 45), ("off", 40)], [45.1], 1, 10),
    "older records deleted": ([("on", 30), ("off", 29)], [], 1, 1),
    "deleted, with a restart": ([("on", 30), ("off", 29)], [30.1], 1, 71),
    "ended, but when it began was deleted": ([("off", 30)], [], 0, 0),
}
for name, (rows, restarts, count, hours) in TIMES.items():
    states = [
        State("light.x", value, last_changed=ago(h), last_updated=ago(h))
        for value, h in rows
    ]
    found, _ = find_times(
        states, True, ago(100), NOW, [ago(h) for h in restarts], ago(100)
    )
    total = sum((time.length for time in found), timedelta()) / timedelta(hours=1)
    right += (good := (len(found), round(total)) == (count, hours))
    if not good:
        print("FAIL", name, "|", len(found), "times,", total, "hours")

# When each person was away, in hours ago, and the last time that nobody was home.
TRIPS = {
    "both out": ([[(9, 1)], [(8, 2)]], (8, 2)),
    "one of them stayed": ([[(9, 1)], []], None),
    "out twice": ([[(30, 20), (9, 5)], [(29, 21), (8, 4)]], (8, 5)),
    "one after the other": ([[(9, 6)], [(6, 2)]], None),
    "still out": ([[(9, 0)], [(3, 0)]], (3, 0)),
    "a phone that was home for a minute": ([[(9, 5), (4.98, 2)]], (9, 2)),
    "a phone that was away for a minute": ([[(9, 5), (1, 0.98)]], (9, 5)),
}
for name, (away, wanted) in TRIPS.items():
    trips = find_trips([[Time(ago(a), ago(b)) for a, b in own] for own in away])
    found = trips[-1] if trips else None
    right += (good := found == (wanted and tuple(map(ago, wanted))))
    if not good:
        print("FAIL", name, "|", found)
# What is left of a question about a trip, and whether it is about one's own.
WHILE_OUT = {
    "did anyone come by while we were out": ("did anyone come by", False),
    "did anyone come by while I was at work": ("did anyone come by", True),
    "did anyone come by while I'm away": ("did anyone come by", True),
    "what happened since we left for work": ("what happened", False),
    "what happened while nobody was home": ("what happened", False),
    "what happened while we weren't home": ("what happened", False),
    "while we were gone did the gate open": ("did the gate open", False),
    "was it quiet while we were at my sister's": ("was it quiet", False),
    "what went on during the time I was at the gym": ("what went on", True),
    "what happened while you were out": ("what happened", False),
    # About being back, or someone else.
    "what happened since I got home": ("", False),
    "what happened while the kids were home": ("", False),
    "what happened while we were watching the movie": ("", False),
    "did the gate open when I turned the light on": ("", False),
}
for text, wanted in WHILE_OUT.items():
    about, away = without_trip(text, dt_util.now())
    found = about, bool(away and away.mine)
    right += (good := found == wanted)
    if not good:
        print("FAIL", text, "|", found)

# An hour at 60 and three at 80 are 75 on average, however often each was stored.
points = [(ago(4), 60.0), (ago(3), 80.0), (ago(1), 80.0), (ago(0.5), 80.0)]
right += (good := round(sum_up(points, NOW).average) == 75)
if not good:
    print("FAIL", "average", sum_up(points, NOW))

dt_util.set_default_time_zone(dt_util.get_time_zone("America/Chicago"))
TUESDAY = datetime(2026, 12, 29, 14, 30, tzinfo=dt_util.get_default_time_zone())
# What is left of a question on that afternoon, with the first and the last moment.
DATES = {
    "how long was the gate open yesterday": ("28 00:00", "29 00:00"),
    "how cold did the den get last night": ("28 20:00", "29 08:00"),
    "how often did the gate open this past week": ("23 00:00", "29 14:30"),
    "how often did the gate open in the last week": ("23 00:00", "29 14:30"),
    "how often did the gate open last week": ("21 00:00", "28 00:00"),
    "how often did the gate open in the last 3 days": ("27 00:00", "29 14:30"),
    "how often did the gate open in the past 24 hours": ("28 14:30", "29 14:30"),
    "how often did the gate open over the weekend": ("26 00:00", "28 00:00"),
    "did the gate open on saturday": ("26 00:00", "27 00:00"),
    "did the gate open on tuesday": ("22 00:00", "23 00:00"),
    "did the gate open two days ago": ("27 00:00", "28 00:00"),
    "did the gate open on the fifth of december": ("05 00:00", "06 00:00"),
    "did the gate open on december 5": ("05 00:00", "06 00:00"),
    "how long was the gate open since sunday": ("27 00:00", "29 14:30"),
    "did the gate open since noon": ("29 12:00", "29 14:30"),
    "did the gate open two nights ago": ("27 20:00", "28 08:00"),
    "did the gate open the night before last": ("27 20:00", "28 08:00"),
    "did the gate open the weekend before last": ("19 00:00", "21 00:00"),
    "did the gate open a week ago sunday": ("20 00:00", "21 00:00"),
    "did the gate open two saturdays ago": ("19 00:00", "20 00:00"),
    "did the gate open ten days ago": ("19 00:00", "20 00:00"),
    "did the gate open in the last ten minutes": ("29 14:20", "29 14:30"),
    "did the gate open in the last half hour": ("29 14:00", "29 14:30"),
    "did the gate open an hour ago": ("29 00:00", "29 14:30"),
    "did the gate open on the 27th": ("27 00:00", "28 00:00"),
    "did the gate open on christmas": ("25 00:00", "26 00:00"),
    # The way that speech-to-text writes them.
    "did the gate open december twenty-seventh": ("27 00:00", "28 00:00"),
    "did the gate open on december twenty first": ("21 00:00", "22 00:00"),
    "did the gate open december the twenty-second": ("22 00:00", "23 00:00"),
    "did the gate open the twentieth of december": ("20 00:00", "21 00:00"),
    "did the gate open on the twenty-seventh": ("27 00:00", "28 00:00"),
    "did the gate open on the fifth": ("05 00:00", "06 00:00"),
    "did the gate open on sunday december twenty-seventh": ("27 00:00", "28 00:00"),
    "did the gate open sunday the twenty-seventh": ("27 00:00", "28 00:00"),
    "did the gate open december 27th, 2026": ("27 00:00", "28 00:00"),
    "did the gate open between two and four yesterday": ("28 14:00", "28 16:00"),
    "did the gate open between seven and nine last night": ("28 19:00", "28 21:00"),
    "did the gate open before seven last night": ("28 17:00", "28 19:00"),
    "did the gate open after half past nine last night": ("28 21:30", "29 08:00"),
    "did the gate open since a quarter to eleven": ("29 10:45", "29 14:30"),
    "did the gate open since six thirty": ("29 06:30", "29 14:30"),
    "did the gate open in the last forty-five minutes": ("29 13:45", "29 14:30"),
    # A floor and the lights on a tree are no dates.
    "were the lights on the 2nd floor on": None,
    "did the christmas lights turn on": None,
    "did the gate open after 10 pm last night": ("28 22:00", "29 08:00"),
    "did the gate open between 2 and 4 pm yesterday": ("28 14:00", "28 16:00"),
    "was the gate open at 3 am": ("29 00:00", "29 14:30"),
    "were the lights on last night": ("28 20:00", "29 08:00"),
    "how long was the porch light on this week": ("23 00:00", "29 14:30"),
    "did the den window open yesterday": ("28 00:00", "29 00:00"),
    "which doors opened yesterday": ("28 00:00", "29 00:00"),
    "which doors are closed today": None,
    "how often does the gate open": None,
    # The day says that it is over, whatever the verb says.
    "how is the nursery temperature compared to the den last night": (
        "28 20:00",
        "29 08:00",
    ),
    "nursery temperature last night": ("28 20:00", "29 08:00"),
    "show me the humidity in the den yesterday": ("28 00:00", "29 00:00"),
    "compare the nursery and den temperatures last week": ("21 00:00", "28 00:00"),
    "which is colder, the nursery or the den, yesterday": ("28 00:00", "29 00:00"),
    "nursery temperature vs last night": ("28 20:00", "29 08:00"),
    "is it warmer than last night": ("28 20:00", "29 08:00"),
    "compare the den temperature to yesterday": ("28 00:00", "29 00:00"),
    "how does the temperature of the nursery compare to the den today": (
        "29 00:00",
        "29 14:30",
    ),
    "what's the temperature difference between the den and the nursery today": (
        "29 00:00",
        "29 14:30",
    ),
    # These want something done, or are about now or later.
    "make it as warm as last night": None,
    "keep it cool like last night": None,
    "the same temperature as last night please": None,
    "it's colder than last night": None,
    "how warm is the den": None,
    "how warm is the den today": None,
    "how do the nursery and den temperatures compare": None,
    "what's the temperature on friday": None,
    "is tomorrow warmer than yesterday": None,
    # Not about the past, or not something that a history can tell.
    "what do we have on this weekend": None,
    "have we got anything on this week": None,
    "what's the high on friday": None,
    "what's the highest temperature this week": None,
    "how long is football practice on thursday": None,
    "is the gate closed today": None,
    "is the gate open today": None,
    "how cold will it get tonight": None,
    "when did the gate last open": None,
    "how long has the gate been open": None,
    "did you turn off the oven yesterday": None,
    "how much did it rain yesterday": None,
    "turn off the lights": None,
}
# Just after midnight, the parts of the day are still those of the day before.
MIDNIGHT = datetime(2026, 12, 30, 0, 3, tzinfo=dt_util.get_default_time_zone())
LATE = {
    "did the gate open this morning": ("29 04:00", "29 12:00"),
    "how often did the gate open this afternoon": ("29 12:00", "29 18:00"),
    "did the gate open this evening": ("29 17:00", "30 00:00"),
    "did the gate open tonight": ("29 17:00", "30 00:00"),
    "did the gate open after 10 this morning": ("29 10:00", "29 12:00"),
    "did the gate open today": ("30 00:00", "30 00:03"),
    "did the gate open yesterday": ("29 00:00", "30 00:00"),
    "what's the high this afternoon": None,
    "how cold will it get this morning": None,
}
EARLY = datetime(2026, 12, 30, 9, 0, tzinfo=dt_util.get_default_time_zone())
MORNING = {
    "did the gate open this morning": ("30 04:00", "30 09:00"),
    # Nothing can have happened then yet.
    "did the gate open this afternoon": None,
}
# When they were out, the question, and when that was on the day that it names.
OUTINGS = [
    ("24 09:00", "24 11:00"),
    ("26 19:00", "27 01:30"),
    ("27 20:00", "28 07:00"),
    ("28 08:30", "28 12:00"),
    ("28 17:00", "28 18:00"),
    ("29 09:00", "29 10:00"),
]
NAMED = {
    # They came home from a night out at 7 AM.
    "yesterday": [
        ("28 00:00", "28 07:00"),
        ("28 08:30", "28 12:00"),
        ("28 17:00", "28 18:00"),
    ],
    "yesterday morning": [("28 04:00", "28 07:00"), ("28 08:30", "28 12:00")],
    "yesterday evening": [("28 17:00", "28 18:00")],
    "today": [("29 09:00", "29 10:00")],
    "three days ago": [("26 19:00", "27 01:30")],
    # Getting home at 1:30 AM is still about the evening before.
    "on sunday": [("27 20:00", "28 05:00")],
    "on friday": [],
    "on christmas eve": [("24 09:00", "24 11:00")],
    "five days ago": [("24 09:00", "24 11:00")],
}


def at(when):
    day, clock = when.split()
    hour, minute = map(int, clock.split(":"))
    return TUESDAY.replace(day=int(day), hour=hour, minute=minute)


# Who is still up at 12:30 AM means the day before.
UP_LATE = {"today": NAMED["yesterday"]}
for day, wanted, now in [
    *((day, wanted, TUESDAY) for day, wanted in NAMED.items()),
    *((day, wanted, at("29 00:30")) for day, wanted in UP_LATE.items()),
]:
    text = f"what happened while I was out {day}"
    _, away = without_trip(text, now)
    trips = [(at(start), at(end)) for start, end in OUTINGS]
    trips = [trip for trip in trips if trip[1] < now]
    found = away and away.day and trips_on(trips, away, now)
    right += (good := found == [(at(start), at(end)) for start, end in wanted])
    if not good:
        print("FAIL", text, "|", found)
QUESTIONS = [
    (text, wanted, now)
    for dates, now in ((DATES, TUESDAY), (LATE, MIDNIGHT), (MORNING, EARLY))
    for text, wanted in dates.items()
]
for text, wanted, now in QUESTIONS:
    asked = ask(tidy(text), now)
    period = asked and asked.period
    got = period and tuple(f"{at:%d %H:%M}" for at in (period.start, period.end))
    whole = not asked or all(
        word in asked.about
        for word in text.split()
        if word in ("open", "on", "lights")
        if not (word == "on" and re.search("day|december|christmas$|th$", text))
    )
    right += (good := got == wanted and whole)
    if not good:
        print("FAIL", text, "|", got, "not", wanted, "|", asked and asked.about)
# What the numbers of the den, the attic and the hall say about each question.
COMPARED = {
    ("was the den warmer than the attic", 68, 66.5): "Yes, by 1.5 °F on average.",
    ("was the den warmer than the attic", 66, 68): "No, it was 2 °F cooler on average.",
    ("was the den warmer than the attic", 68, 68): (
        "No, they were the same on average."
    ),
    ("was it colder in the den than the attic", 66, 68): "Yes, by 2 °F on average.",
    ("how much warmer was the den than the attic", 68, 66): "By 2 °F on average.",
    ("how much warmer was the den than the attic", 66, 68): (
        "The den was 2 °F cooler on average."
    ),
    (
        "which was warmer, the den or the attic",
        66,
        68,
    ): "The attic, by 2 °F on average.",
    ("was the den or the attic colder", 66, 68): "The den, by 2 °F on average.",
    (
        "which was colder, the den or the attic",
        68,
        68,
    ): "They were the same on average.",
    ("was the den warmer than the attic and the hall", 68, 66, 67): (
        "Yes, by at least 1 °F on average."
    ),
    ("was the den warmer than the attic and the hall", 68, 66, 69): (
        "No, the hall was warmer on average."
    ),
    ("were the den and the attic warmer than the hall", 68, 66, 67): "",
    ("which was warmest, the den, the attic or the hall", 68, 66, 69): "",
    ("how were the den and the attic", 68, 66): "",
}
for (text, *numbers), wanted in COMPARED.items():
    places = list(zip(("the den", "the attic", "the hall"), numbers, strict=False))
    got = compare(text, "temperature", "°F", places, " on average")
    right += (good := got == wanted)
    if not good:
        print("FAIL", text, numbers, "|", got, "not", wanted)
THEN = {
    ("is it warmer than yesterday", 70, 68): "Yes, 2 °F warmer than the average.",
    ("is it warmer than yesterday", 68, 70): "No, it's 2 °F cooler than the average.",
    ("is it warmer than yesterday", 70, 70): "No, it's the same as the average.",
    ("how is it compared to yesterday", 70, 68): "",
}
for (text, *numbers), wanted in THEN.items():
    got = compare_with_then(text, "temperature", "°F", *numbers)
    right += (good := got == wanted)
    if not good:
        print("FAIL", text, numbers, "|", got, "not", wanted)
# Without AM or PM, the day or the night says which half is meant, or that it was
# just now.
MOMENTS = {
    ("at 8 last night", "29 14:30"): "28 20:00",
    ("at 7 last night", "29 14:30"): "28 19:00",
    ("at 3 last night", "29 14:30"): "29 03:00",
    ("at noon yesterday", "29 14:30"): "28 12:00",
    ("at midnight last night", "29 14:30"): "29 00:00",
    ("at 6 AM last night", "29 14:30"): "29 06:00",
    ("at 9 yesterday", "29 14:30"): "28 09:00",
    ("at 3 yesterday", "29 14:30"): "28 15:00",
    ("at 8", "29 20:35"): "29 20:00",
    ("at 9", "29 20:35"): "29 09:00",
    ("at 2", "29 14:30"): "29 14:00",
}
for (when, now), wanted in MOMENTS.items():
    now = datetime.strptime(f"2026-12-{now}", "%Y-%m-%d %H:%M")
    now = now.replace(tzinfo=dt_util.get_default_time_zone())
    period, _ = past_period(f"was the gate open {when}", now)
    got = period and period.at and f"{period.at:%d %H:%M}"
    right += (good := got == wanted)
    if not good:
        print("FAIL", when, "|", got, "not", wanted)
tables = (COMPARED, THEN, MOMENTS)
tables += (CASES, TEXTS, WANTED, TIMES, TRIPS, WHILE_OUT, NAMED, UP_LATE, QUESTIONS)
total = sum(map(len, tables)) + 1
print(f"=== {right} of {total} about the past")
sys.exit(right != total)
