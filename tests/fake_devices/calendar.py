"""Made-up calendars. Their events are always the same number of days from today."""

from datetime import timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.util import dt as dt_util

from . import Fake, setup

# calendar, days from today, hour or None for all day, minutes, name
EVENTS = [
    ("Family", 1, 9, 45, "Dentist"),
    ("Family", 1, 17.5, 90, "Football practice"),
    ("Work", 1, 12, 60, "Lunch with Priya"),
    ("Work", 1, 9, 45, "Dentist"),
    ("Family", 3, None, 0, "Bin day"),
    ("Work", 9, 14, 60, "Budget review"),
    ("Family", 40, None, 0, "Emma's birthday"),
    ("Family", 200, 10, 30, "Car service"),
]


class C(Fake, CalendarEntity):
    @property
    def event(s):
        return None

    def one(s, days, hour, minutes, name):
        date = dt_util.now().date() + timedelta(days=days)
        if hour is None:
            return CalendarEvent(date, date + timedelta(days=1), name)
        start = dt_util.start_of_local_day(date) + timedelta(hours=hour)
        return CalendarEvent(start, start + timedelta(minutes=minutes), name)

    async def async_get_events(s, hass, start_date, end_date):
        found = [s.one(*rest) for name, *rest in EVENTS if name == s.e["name"]]
        return [
            e
            for e in found
            if e.start_datetime_local < end_date and e.end_datetime_local > start_date
        ]


async_setup_platform = setup(C, "calendar")
