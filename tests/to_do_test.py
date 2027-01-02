"""Check which days they ask about on their lists, and how it is said.

Needs no AI. Run it inside the test home: bench.py past
"""

import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

sys.path.insert(0, "/config")
from custom_components.havelo_command_dispatch.to_do import (  # noqa: E402
    NOT_YET,
    SAYS_DONE,
    Item,
    answer_days,
    as_done,
    days_asked,
    find_done,
    is_other_deed,
    read,
    say_added,
    say_checked,
    wants_reminder,
    was_done,
    without_asking,
)

dt_util.set_default_time_zone(ZoneInfo("America/Chicago"))
right = total = 0


def check(name, got, wanted):
    global right, total
    total, good = total + 1, got == wanted
    right += good
    print("PASS" if good else f"FAIL {got!r} is not {wanted!r}", "|", name)


def at(day, hour=0, month=1):
    return datetime(2026, month, day, hour, tzinfo=ZoneInfo("America/Chicago"))


# Tuesday and Saturday, both in the evening.
TUESDAY, SATURDAY = at(6, 20), at(10, 20)
for text, now, wanted in (
    ("what do I need to do this week", TUESDAY, (6, 13)),
    ("what do I need to do this week", SATURDAY, (10, 17)),
    ("what do I need to do next week", TUESDAY, (12, 19)),
    ("what's left for tonight", TUESDAY, (6, 7)),
    ("what's due tomorrow morning", TUESDAY, (7, 8)),
    ("anything due on Friday", TUESDAY, (9, 10)),
    ("chores for the weekend", TUESDAY, (10, 12)),
    ("what's on my list", TUESDAY, None),
):
    found = days_asked(text, now)
    days = found and (found.start.day, found.end.day)
    check(f"{text} ({now:%a})", days, wanted)

# The clock changes on March 8, so that day has 23 hours.
found = days_asked("what do I need to do this week", at(6, 20, month=3))
check("a week with a short day", (found.end.day, found.end.hour), (13, 0))

OPEN = [
    "Wash the car",
    "Call the plumber",
    "Call the dentist",
    "Water plants",
    "牛奶",
    "The",
]
open_items = read([{"summary": name, "status": "needs_action"} for name in OPEN])
for text, wanted in (
    ("I called the plumber", ["Call the plumber"]),
    ("I already watered the plants", ["Water plants"]),
    ("we washed the car", ["Wash the car"]),
    ("I fed the dog", []),
):
    check(text, [item.summary for item in find_done(open_items, text)], wanted)

for text, wanted in (
    ("I washed the car", True),
    ("we've washed the car", True),
    ("we went out and had pizza", True),
    ("I need the car washed", False),
    ("I'd like the car washed", False),
    ("we have to get the car washed", False),
    ("I haven't washed the car", False),
):
    check(f"{text} is done", bool(SAYS_DONE.search(text)), wanted)
check("still to do", was_done("wash the car", "I need the car washed"), False)
check("done", was_done("wash the car", "I washed the car"), True)
# The AI may write down what they did instead of what there was to do.
check("did it", was_done("talked to the plumber", "I talked to the plumber"), True)
for item in (
    "Call the plumber",
    "Take the bins out",
    "Pay the gas bill",
    "Wash the car",
):
    one = Item(item, item)
    check(f"{as_done(item)} is {item}", find_done([one], as_done(item)), [one])
for text, wanted in (
    ("I paid the plumber", True),
    ("I called the plumber", False),
    ("I need to pay the plumber", False),
):
    check(f"{text} is another deed", is_other_deed("Call the plumber", text), wanted)

given = read(
    [
        {"summary": "Bins", "uid": "a", "status": "needs_action", "due": "2026-01-07"},
        {
            "summary": "Bill",
            "uid": "b",
            "status": "needs_action",
            "due": "2026-01-06T21:30:00+00:00",
        },
        {"summary": "Tea", "uid": "c", "status": "completed"},
        {"summary": "", "uid": "d", "status": "needs_action"},
    ]
)
check(
    "reading a list",
    [(i.summary, i.due and i.due.isoformat(), i.has_time, i.done) for i in given],
    [
        ("Bins", "2026-01-07T00:00:00-06:00", False, False),
        ("Bill", "2026-01-06T15:30:00-06:00", True, False),
        ("Tea", None, False, True),
    ],
)


def due(name, days):
    return Item(name, name, at(6) + timedelta(days=days))


week = days_asked("this week", TUESDAY)
today = days_asked("today", TUESDAY)
many = [due(f"Thing {number}", number) for number in range(1, 7)]
for name, items, asked, wanted in (
    ("nothing", [due("Later", 9)], week, "Nothing to do this week."),
    ("only overdue", [due("Bins", -1)], today, "Bins was due yesterday."),
    ("long overdue", [due("Bins", -3)], today, "Bins was due on Saturday."),
    (
        "two overdue",
        [due("Bins", -1), due("Bill", -30)],
        today,
        "Two things are overdue.",
    ),
    (
        "a few",
        [due("Bins", 1), due("Books", 4), Item("Filters", "f")],
        week,
        "Three things this week: Bins tomorrow, Books on Saturday and Filters.",
    ),
    (
        "a lot, but none today",
        many,
        week,
        "Six things this week: Thing 1 tomorrow, Thing 2 on Thursday,"
        " Thing 3 on Friday, Thing 4 on Saturday, Thing 5 on Sunday and 1 more.",
    ),
    (
        "a lot, and one today",
        [due("Bins", 0), *many],
        week,
        "Seven things. Bins is for today.",
    ),
):
    check(name, answer_days(items, asked, TUESDAY), wanted)

check("added", say_added(["tea"], [], "Shopping"), "Added tea.")
check(
    "both there",
    say_added([], ["tea", "milk"], "Shopping"),
    "Tea and milk are already on Shopping.",
)
check(
    "several of one thing",
    say_added(["tea"], ["eggs"], "Shopping"),
    "Added tea. Eggs were already on it.",
)
check("ends like several", say_added([], ["hummus"], "A"), "Hummus is already on A.")
check(
    "the last",
    say_checked(["Tea"], [], 0, "Shopping"),
    "Checked off Tea. Nothing left.",
)
check(
    "not there",
    say_checked([], ["tea"], 3, "Shopping"),
    "I didn't find tea on Shopping.",
)

for text, for_shopping, wanted in (
    ("remind me to get batteries at the store", True, False),
    ("remind me to buy two lemons", True, False),
    ("remind me to buy milk at 5 PM", True, True),
    ("remind me to buy milk at eight", True, True),
    ("remind me to get bread tomorrow", True, True),
    ("remind me to get bread in an hour", True, True),
    ("remind me to call grandma", False, True),
    ("put milk on the list", True, False),
):
    check(text, wants_reminder(text, for_shopping), wanted)

for text, wanted in (
    ("I haven't called the plumber", True),
    ("we did not buy milk", True),
    ("don't let me forget to call the plumber", False),
    ("please do not let us forget the milk", False),
    ("I called the plumber", False),
):
    check(text, bool(NOT_YET.search(text)), wanted)

for item, wanted in (
    ("remind me to call grandma", "call grandma"),
    ("don't let me forget to take out the trash", "take out the trash"),
    ("Remember to water the ferns", "water the ferns"),
    ("call grandma", "call grandma"),
    ("drive Sam to the airport", "drive Sam to the airport"),
):
    check(item, without_asking(item), wanted)

print(f"=== {right} of {total} about lists", flush=True)
sys.exit(right != total)
