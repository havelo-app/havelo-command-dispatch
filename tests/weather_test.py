"""Check the weather answers against services that offer different forecasts.

Needs no AI. Run it inside the test home: bench.py weather
"""

import importlib.util
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

path = next(iter(sys.argv[1:]), "weather.py")
spec = importlib.util.spec_from_file_location("weather", path)
weather = importlib.util.module_from_spec(spec)
sys.modules["weather"] = weather
spec.loader.exec_module(weather)

# condition, high, low, chance; Wednesday first. Tomorrow's rain is from 2 to 6 PM.
DAYS = [
    ("partlycloudy", 74, 58, 10),
    ("rainy", 66, 55, 80),
    ("cloudy", 62, 50, 40),
    ("sunny", 60, 41, 0),
    ("snowy", 31, 20, 70),
    ("windy", 50, 35, 5),
    ("sunny", 55, 38, 0),
]


def service(now, kinds, celsius=False, chances=True, days=7):
    def unit(value):
        return round((value - 32) / 1.8, 1) if celsius else value

    def entry(start, condition, chance, **more):
        found = {"datetime": start.astimezone(dt_util.UTC).isoformat()}
        found |= {"condition": condition, "wind_speed": 12, **more}
        return found | ({"precipitation_probability": chance} if chances else {})

    midnight = dt_util.start_of_local_day(now)
    found = {kind: [] for kind in kinds}
    for offset, (condition, high, low, chance) in enumerate(DAYS[:days]):
        start = dt_util.start_of_local_day(midnight.date() + timedelta(days=offset))
        if "daily" in kinds:
            ends = {"temperature": unit(high), "templow": unit(low)}
            found["daily"].append(entry(start, condition, chance, **ends))
        if "twice_daily" in kinds:
            for hour, end, day in ((6, high, True), (18, low, False)):
                if start + timedelta(hours=hour + 12) > now:
                    more = {"temperature": unit(end), "is_daytime": day}
                    at = start + timedelta(hours=hour)
                    found["twice_daily"].append(entry(at, condition, chance, **more))
        if "hourly" in kinds and offset < 2:
            for hour in range(24):
                at = start + timedelta(hours=hour)
                if at + timedelta(hours=1) <= now:
                    continue
                wet = condition != "rainy" or 14 <= hour < 18
                degrees = low + (high - low) * (1 - abs(hour - 15) / 15)
                found["hourly"].append(
                    entry(
                        at,
                        condition if wet else "cloudy",
                        chance if wet else 5,
                        temperature=unit(degrees),
                    )
                )
    current = {"temperature": unit(70), "temperature_unit": "°C" if celsius else "°F"}
    current |= {"wind_speed": 9, "wind_speed_unit": "km/h" if celsius else "mph"}
    return weather.Forecast("Forecast Home", "partlycloudy", current, found, now)


ZONES = {"us": "America/New_York", "de": "Europe/Berlin", "nz": "Pacific/Auckland"}


def at(day, hour, zone="us"):
    dt_util.set_default_time_zone(ZoneInfo(ZONES[zone]))
    return datetime(2026, 12, day, hour, 10, tzinfo=dt_util.get_default_time_zone())


ALL, NIGHTS = ("daily", "hourly"), ("hourly", "twice_daily")
# The 23rd is a Wednesday. The guess is what the AI put in the form.
CASES = [
    # Any service, whatever kinds of forecast it has.
    *(
        (
            at,
            (23, 9),
            dict(kinds=kinds),
            "will it rain tomorrow",
            "rain",
            "now",
            "80% chance of rain tomorrow",
        )
        for kinds in (ALL, NIGHTS, ("daily",), ("hourly",), ("twice_daily",))
    ),
    *(
        (
            at,
            (23, 9),
            dict(kinds=kinds),
            "how warm will it be tomorrow",
            "temperature",
            "now",
            "high of 66° and a low of 55°",
        )
        for kinds in (ALL, NIGHTS, ("daily",), ("twice_daily",))
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will it rain tomorrow",
        "rain",
        "now",
        "starting around 2 PM",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL, chances=False),
        "will it rain tomorrow",
        "rain",
        "now",
        "Expect rain tomorrow, starting around 2 PM.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL, chances=False),
        "do I need an umbrella",
        "rain",
        "now",
        "No rain expected today.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("daily",), chances=False),
        "will it snow on sunday",
        "snow",
        "now",
        "Expect snow on Sunday.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will it snow tomorrow",
        "snow",
        "now",
        "No snow expected tomorrow. There's an 80% chance of rain",
    ),
    # Days.
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "what's the weather on saturday",
        "general",
        "now",
        "Saturday looks sunny",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "weather for wednesday",
        "general",
        "now",
        "Today looks partly cloudy",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "forecast for the day after tomorrow",
        "general",
        "now",
        "Friday looks cloudy",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will it rain in 3 days",
        "rain",
        "now",
        "No rain expected on Saturday.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "is it going to be nice this weekend",
        "general",
        "now",
        "Saturday: sunny, 41 to 60°. Sunday: snowy, 20 to 31°.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "any rain this weekend",
        "rain",
        "now",
        "Expect snow on Sunday (70%).",
    ),
    (at, (27, 9), dict(kinds=ALL), "weekend weather", "general", "now", "Today looks"),
    (
        at,
        (23, 9),
        dict(kinds=("daily",), days=3),
        "weather on sunday",
        "general",
        "now",
        "doesn't reach Sunday yet",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("daily",), days=3),
        "what's the weather this week",
        "general",
        "now",
        "Friday: cloudy",
    ),
    # Several days.
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will it rain tomorrow and friday",
        "rain",
        "now",
        "Expect rain tomorrow (80%) and rain on Friday (40%).",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will it rain on saturday or monday",
        "rain",
        "now",
        "No rain expected on Saturday or Monday.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "weather for today and tomorrow",
        "general",
        "now",
        "Today: partly cloudy, 58 to 74°. Tomorrow: rainy, 55 to 66°.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "how windy will it be tomorrow and saturday",
        "wind",
        "now",
        "Wind up to 12 mph tomorrow. Wind up to 12 mph on Saturday.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("daily",), days=3),
        "will it rain tomorrow or sunday",
        "rain",
        "now",
        "tomorrow. The forecast doesn't reach Sunday yet.",
    ),
    # Parts of a day, and late at night.
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "how cold will it get tonight",
        "temperature",
        "now",
        "It'll get down to",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("daily",)),
        "how cold will it get tonight",
        "temperature",
        "now",
        "Today has a high of 74° and a low of 58°.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("twice_daily",)),
        "how cold will it get tonight",
        "temperature",
        "now",
        "low of 58°",
    ),
    (
        at,
        (23, 23),
        dict(kinds=ALL),
        "will it rain tonight",
        "rain",
        "now",
        "10% chance of rain tonight",
    ),
    (
        at,
        (23, 23),
        dict(kinds=("twice_daily",)),
        "will it rain today",
        "rain",
        "now",
        "10% chance of rain today",
    ),
    (
        at,
        (24, 2),
        dict(kinds=ALL),
        "will it rain tonight",
        "rain",
        "now",
        "rain tonight",
    ),
    (
        at,
        (23, 13),
        dict(kinds=ALL),
        "do I need a coat in the morning",
        "temperature",
        "now",
        "tomorrow morning",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will it rain tomorrow evening",
        "rain",
        "now",
        "No rain expected tomorrow evening.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will it rain when I walk the dog later",
        "rain",
        "tonight",
        "tonight",
    ),
    (
        at,
        (24, 15),
        dict(kinds=("hourly",)),
        "when will it rain tomorrow",
        "rain",
        "now",
        "rain",
    ),
    (
        at,
        (24, 15),
        dict(kinds=ALL),
        "when will the rain stop",
        "rain",
        "now",
        "The rain should stop around 6 PM tomorrow.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("daily",)),
        "will it rain tomorrow evening",
        "rain",
        "now",
        "80% chance of rain tomorrow.",
    ),
    # The next rain, and "in the morning" said in the morning.
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "when is it supposed to rain",
        "rain",
        "now",
        "80% chance of rain tomorrow, starting around 2 PM.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("daily",)),
        "when will it snow",
        "snow",
        "now",
        "70% chance of snow on Sunday.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=("daily",), days=1),
        "when will it snow",
        "snow",
        "now",
        "No snow expected through today.",
    ),
    (
        at,
        (23, 11),
        dict(kinds=ALL),
        "is it too hot to run in the morning",
        "temperature",
        "now",
        "tomorrow morning",
    ),
    (
        at,
        (23, 7),
        dict(kinds=ALL),
        "will it rain this morning",
        "rain",
        "now",
        "this morning",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "will I need sunscreen this afternoon",
        "UV",
        "now",
        "This afternoon looks partly cloudy",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "good morning, what's the weather today",
        "general",
        "now",
        "Today looks partly cloudy",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "do I need a brolly later",
        "rain",
        "tomorrow",
        "chance of rain today",
    ),
    (
        at,
        (25, 9),
        dict(kinds=ALL),
        "will it snow this weekend",
        "snow",
        "now",
        "No snow expected tomorrow or on Sunday.",
    ),
    # Right now.
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "is it raining",
        "rain",
        "now",
        "It isn't raining right now. It's partly cloudy.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=()),
        "how is it outside",
        "general",
        "now",
        "It's partly cloudy and 70° outside.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=()),
        "will it rain tomorrow",
        "rain",
        "now",
        "doesn't have a forecast",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "how windy is it",
        "wind",
        "now",
        "The wind is 9 mph right now.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "how windy will it be tomorrow",
        "wind",
        "now",
        "Wind up to 12 mph tomorrow.",
    ),
    (
        at,
        (23, 9),
        dict(kinds=ALL),
        "what's the uv index",
        "UV",
        "now",
        "It's partly cloudy and 70° outside.",
    ),
    # Elsewhere, in °C and km/h.
    (
        at,
        (23, 9, "de"),
        dict(kinds=ALL, celsius=True),
        "how warm will it be tomorrow",
        "temperature",
        "now",
        "high of 19° and a low of 13°",
    ),
    (
        at,
        (23, 9, "nz"),
        dict(kinds=ALL, celsius=True),
        "weather on saturday",
        "general",
        "now",
        "Saturday looks sunny",
    ),
    (
        at,
        (23, 9, "de"),
        dict(kinds=("daily",), celsius=True),
        "will it snow on sunday",
        "snow",
        "now",
        "70% chance of snow on Sunday",
    ),
    (
        at,
        (23, 9, "de"),
        dict(kinds=ALL, celsius=True),
        "how windy is it",
        "wind",
        "now",
        "9 km/h",
    ),
]

right = 0
for make, when, options, text, about, guess, wanted in CASES:
    said = service(make(*when), **options).answer(text, about, guess)
    good = wanted in said
    right += good
    print(
        "PASS" if good else "FAIL",
        f"{text} {options['kinds']}: {said}",
        "" if good else f"(wanted {wanted})",
    )
PLACES = {
    **dict.fromkeys(
        (
            "weather in paris",
            "is it raining in new york",
            "forecast for tokyo tomorrow",
        ),
        True,
    ),
    **dict.fromkeys(
        (
            "is it raining in the garden",
            "will it rain in 3 days",
            "weather for tomorrow",
            "will it rain in december",
            "is it cold at home",
            "weather for saturday",
            "forecast for the next few days",
            "weather at the cabin",
            "weather for me",
            "is the weather ok for hanging the laundry out",
            "is the weather good for running",
            "weather in springfield",
        ),
        False,
    ),
}
for text, wanted in PLACES.items():
    good = weather.elsewhere(text, "Springfield", "Forecast Home") == wanted
    right += good
    if not good:
        print("FAIL", text, "should be elsewhere" if wanted else "is not elsewhere")
# Asked on Wednesday the 23rd at 9 AM.
NAMED = {
    "tomorrow and friday": "Tomorrow, Friday",
    "friday or tomorrow": "Tomorrow, Friday",
    "today and tomorrow": "Today, Tomorrow",
    "tonight and tomorrow": "Tonight, Tomorrow",
    "tomorrow evening and saturday": "Tomorrow evening, Saturday",
    "tomorrow, friday and monday": "Tomorrow, Friday, Monday",
    "friday and the weekend": "Friday, Saturday, Sunday",
    "tomorrow and the day after tomorrow": "Tomorrow, Friday",
    "from tomorrow to sunday": "Tomorrow, Friday, Saturday, Sunday",
    "between friday and monday": "Friday, Saturday, Sunday, Monday",
    "monday through wednesday": "Monday, Tuesday, Next Wednesday",
    "tomorrow": "Tomorrow",
    "tomorrow morning": "Tomorrow morning",
    "this weekend": "Saturday, Sunday",
    "the day after tomorrow": "Friday",
}
for text, wanted in NAMED.items():
    found = weather.spans(text, "now", at(23, 9))
    said = ", ".join(span.title[0].upper() + span.title[1:] for span in found)
    right += said == wanted
    if said != wanted:
        print("FAIL", f"{text}: {said} (wanted {wanted})")
total = len(CASES) + len(PLACES) + len(NAMED)
print(f"=== {right} of {total}")
sys.exit(right != total)
