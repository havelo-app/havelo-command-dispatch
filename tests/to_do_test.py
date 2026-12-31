"""Check which days they ask about on their lists, and how it is said.

Needs no AI. Run it inside the test home: bench.py past
"""

import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

sys.path.insert(0, "/config")
from custom_components.havelo_command_dispatch.to_do import (  # noqa: E402
    Item,
    answer_days,
    days_asked,
    read,
    say_added,
    say_checked,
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

print(f"=== {right} of {total} about lists", flush=True)
sys.exit(right != total)
