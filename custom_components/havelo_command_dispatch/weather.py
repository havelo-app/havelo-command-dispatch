"""Answers about the weather outside, from any Home Assistant weather service.

Services differ. Some forecast by day, some by day and night, some only by the
hour, and some leave out the chance of rain. Nothing here relies on one of them.
"""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

ABOUT = ("general", "rain", "snow", "temperature", "wind", "humidity", "UV")
WHEN = ("now", "today", "tonight", "tomorrow", "weekend", "next few days")
# The kinds of forecast, with the bit each has in an entity's supported features.
FORECASTS = {"daily": 1, "hourly": 2, "twice_daily": 4}

WEEKDAYS = (
    *("monday", "tuesday", "wednesday", "thursday"),
    *("friday", "saturday", "sunday"),
)
RAIN = {"rainy", "pouring", "lightning-rainy", "hail", "snowy-rainy"}
SNOW = {"snowy", "snowy-rainy"}
# How each condition sounds now, and in a forecast.
LOOKS = {
    "clear-night": ("clear", "clear"),
    "exceptional": ("unusual weather", "unusual"),
    "fog": ("foggy", "foggy"),
    "hail": ("hailing", "likely to bring hail"),
    "lightning": ("thundery", "thundery"),
    "lightning-rainy": ("raining with thunder", "stormy"),
    "partlycloudy": ("partly cloudy", "partly cloudy"),
    "pouring": ("pouring", "very rainy"),
    "rainy": ("raining", "rainy"),
    "snowy": ("snowing", "snowy"),
    "snowy-rainy": ("raining and snowing", "wet, with rain and snow"),
    "windy-variant": ("windy and cloudy", "windy and cloudy"),
}
# Measures a service may leave out: where they are and how to say them.
MEASURED = {
    "wind": ("wind_speed", "The wind is {} {unit}", "Wind up to {} {unit}"),
    "humidity": ("humidity", "It's {}% humidity outside", "Humidity up to {}%"),
    "UV": ("uv_index", "The UV index is {}", "A UV index up to {}"),
}

PARTS = {"morning": (6, 12), "afternoon": (12, 18), "evening": (18, 24)}
GREETING = re.compile(r"^\W*good (morning|afternoon|evening|night)\b")
PART = re.compile(r"\b(morning|afternoon|evening|night)\b")
IN_DAYS = re.compile(r"\bin (\d|a couple of|two|three|four|five|six) days\b")
DAYS = {"a couple of": 2, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
NAMED_DAY = re.compile(
    rf"\b(?:(day after tomorrow)|in ({'|'.join(DAYS)}|\d) days"
    rf"|(today|tonight|tomorrow|weekend|{'|'.join(WEEKDAYS)}))\b"
    r"(?: (morning|afternoon|evening|night)\b)?"
)
# "From tomorrow to Friday" has the days between them too.
UP_TO = re.compile(r"\W*(to|through|thru|until|till?|til)( the)?\W*")
LATER = re.compile(
    r"\b(will|won['’]?t|going to|gonna|later|need|should|get|expect(ed)?|supposed|coming|forecast)\b|['’]ll\b"
)
DAY = re.compile(
    r"\b(today|tonight|tomorrow|weekend|week|days|morning|afternoon|evening|night"
    r"|(mon|tues|wednes|thurs|fri|satur|sun)day)\b"
)
STOPS = re.compile(r"\b(stop|stops|end|ends|let up|clear up|how long|until|over)\b")
# "In Paris", but not "in the garden" or "in 3 days".
ELSEWHERE = re.compile(
    r"\b(?:in|at|(?:weather|forecast|like) for(?! \w+ing\b)) (?!(?:the|a|an|my|our|your|this|that|here|home|general|about|now|today"
    r"|tonight|tomorrow|next|sun|rain|bed|work|school|case|celsius|fahrenheit|mon|me|us"
    r"|morning|afternoon|evening|night|noon|midnight|few|two|three|four|five|six|january"
    r"|february|march|april|may|june|july|august|september|october|november|december"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b)([a-z][a-z' ]+)"
)
ABOUT_WORDS = {
    "snow": re.compile(r"\b(snow\w*|blizzard|flurries)\b"),
    "rain": re.compile(
        r"\b(rain\w*|umbrella|brolly|drizzl\w*|showers|pouring|downpour|storm\w*|thunder\w*)\b"
    ),
    "wind": re.compile(r"\b(wind|windy|winds|breez\w+|gust\w*)\b"),
    "humidity": re.compile(r"\b(humid|humidity|muggy)\b"),
    "UV": re.compile(r"\b(uv|sunscreen|sunburn\w*)\b"),
    "temperature": re.compile(
        r"\b(temperatures?|temps?|degrees?|hot|warm|cold|cool|chilly|freez\w+)\b"
    ),
}


@dataclass(frozen=True)
class Span:
    """A stretch of time, and how to say it."""

    start: datetime
    end: datetime
    said: str
    title: str
    whole_day: bool = True


@dataclass(frozen=True)
class Facts:
    """What a forecast says about one stretch of time."""

    conditions: tuple[str, ...]
    high: float | None
    low: float | None
    chance: int | None
    amount: float

    @property
    def wet(self) -> bool:
        """Whether rain or snow is part of it."""
        return bool(set(self.conditions) & (RAIN | SNOW)) or self.amount > 0

    @property
    def looks(self) -> str:
        """Return the weather to name: the wettest, or the most common."""
        falling = [c for c in self.conditions if c in RAIN | SNOW]
        common = Counter(falling or self.conditions).most_common(1)
        return LOOKS.get(common[0][0], ("", common[0][0]))[1] if common else ""


def elsewhere(text: str, *known: str) -> bool:
    """Whether a place is named that isn't one of these."""
    match = ELSEWHERE.search(text.lower())
    return bool(match) and not any(
        name and (name.lower() in match[1] or match[1].strip() in name.lower())
        for name in known
    )


def _day(now: datetime, offset: int) -> Span:
    """Return one whole day, counted from today."""
    date = now.date() + timedelta(days=offset)
    start = dt_util.start_of_local_day(date)
    end = dt_util.start_of_local_day(date + timedelta(days=1))
    name = WEEKDAYS[date.weekday()].capitalize()
    if offset < 2:
        name = ("today", "tomorrow")[offset]
        return Span(max(start, now) if not offset else start, end, name, name.title())
    if offset > 6:
        name = f"next {name}"
    return Span(start, end, f"on {name}" if offset < 7 else name, name)


def _part(now: datetime, offset: int, part: str) -> Span:
    """Return a part of a day."""
    day = _day(now, offset)
    midnight = dt_util.start_of_local_day(now.date() + timedelta(days=offset))
    first, last = PARTS.get(part, (18, 30))
    name = day.title if offset > 1 else day.said
    said = f"this {part}" if not offset else f"{name} {part}"
    if not offset and part == "night":
        said = "tonight"
        if now.hour < 5:
            first, last = 0, 6
    start = midnight + timedelta(hours=first)
    return Span(
        max(start, now),
        midnight + timedelta(hours=last),
        f"on {said}" if offset > 1 else said,
        said[0].upper() + said[1:],
        whole_day=False,
    )


def _named_days(said: str, now: datetime) -> list[Span]:
    """Return each day they name, if there are several."""
    today = now.weekday()
    found: list[tuple[int, str]] = []
    matches = list(NAMED_DAY.finditer(said))
    for match in matches:
        after, ahead, name, part = match.groups()
        if after or ahead:
            offsets = [2 if after else DAYS.get(ahead) or int(ahead)]
        elif name == "weekend":
            offsets = [0] if today == 6 else [5 - today, 6 - today]
        elif name in WEEKDAYS:
            offsets = [(WEEKDAYS.index(name) - today) % 7]
        else:
            offsets = [int(name == "tomorrow")]
        part = "night" if name == "tonight" else part or ""
        found += [(offset, part) for offset in offsets]
    if len(matches) == len(found) == 2:
        (first, _), (last, _) = found
        between = said[matches[0].end() : matches[1].start()]
        both = re.search(r"\bbetween\W*$", said[: matches[0].start()])
        if UP_TO.fullmatch(between) or (both and between.strip() == "and"):
            last += 7 * (last < first)
            found = [(offset, "") for offset in range(first, last + 1)]
    parts = dict(reversed(found))
    if len(matches) < 2 or len(parts) < 2:
        return []
    return [
        _part(now, offset, part) if part else _day(now, offset)
        for offset, part in sorted(parts.items())
    ]


def say_days(days: list[Span], word: str) -> str:
    """Say several days: "tomorrow and on Friday", or "from Monday to Friday"."""
    apart = (days[-1].start.date() - days[0].start.date()).days
    if apart == len(days) - 1 > 1:
        return f"from {_plain(days[0])} to {_plain(days[-1])}"
    said = [
        _plain(day) if before and before.said.startswith("on ") else day.said
        for before, day in zip([None, *days], days, strict=False)
    ]
    return f"{', '.join(said[:-1])} {word} {said[-1]}"


def spans(text: str, guess: str, now: datetime) -> list[Span]:
    """Work out which days are meant. Nothing means right now.

    The person's own words come first. The AI's guess is for "when I wake up".
    """
    said = GREETING.sub("", text.lower())
    today = now.weekday()
    offset = None
    if several := _named_days(said, now):
        return several
    if "day after tomorrow" in said:
        offset = 2
    elif match := IN_DAYS.search(said):
        offset = DAYS.get(match[1]) or int(match[1])
    elif "tomorrow" in said:
        offset = 1
    elif found := [day for day in WEEKDAYS if re.search(rf"\b{day}\b", said)]:
        offset = (WEEKDAYS.index(found[0]) - today) % 7
    elif "weekend" in said:
        return _weekend(now)
    elif "next week" in said:
        return [_day(now, 7 - today + each) for each in range(5)]
    elif re.search(r"\b(week|(few|coming|next \w+) days)\b", said):
        return [_day(now, each) for each in range(5)]
    part = PART.search(said)
    if offset is None and re.search(r"\b(tonight|overnight)\b", said):
        return [_part(now, 0, "night")]
    if part and part[1]:
        if offset is None:
            # "In the morning" is tomorrow's, once this morning has begun.
            first, last = PARTS.get(part[1], (18, 30))
            begun = now.hour >= first and f"in the {part[1]}" in said
            offset = int(begun or now.hour >= last)
        return [_part(now, offset, part[1])]
    if offset is not None:
        return [_day(now, offset)]
    if re.search(r"\btoday\b", said) or ("later" in said and guess != "tonight"):
        return [_day(now, 0)]
    if re.search(r"\b(now|currently|at the moment)\b", said):
        return []
    if guess == "tonight":
        return [_part(now, 0, "night")]
    if guess == "tomorrow":
        return [_day(now, 1)]
    if guess == "weekend":
        return _weekend(now)
    if guess == "next few days":
        return [_day(now, each) for each in range(5)]
    return [_day(now, 0)] if guess == "today" or LATER.search(said) else []


def _weekend(now: datetime) -> list[Span]:
    today = now.weekday()
    return (
        [_day(now, 0)] if today == 6 else [_day(now, 5 - today), _day(now, 6 - today)]
    )


def _entries(
    kind: str, forecast: list[dict[str, Any]], span: Span
) -> list[dict[str, Any]]:
    """Return the parts of a forecast that fall in a stretch of time."""
    found = []
    for entry in forecast:
        start = dt_util.parse_datetime(str(entry.get("datetime")))
        if start is None:
            continue
        start = dt_util.as_local(start)
        if kind == "hourly":
            fits = span.start - timedelta(minutes=59) <= start < span.end
        else:
            fits = start.date() == span.start.date()
            if kind == "twice_daily" and not span.whole_day:
                fits = fits and entry.get("is_daytime") is (span.start.hour < 18)
        if fits:
            found.append({**entry, "start": start})
    return found


def _numbers(entries: list[dict[str, Any]], key: str) -> list[float]:
    return [entry[key] for entry in entries if entry.get(key) is not None]


def _sum_up(kind: str, entries: list[dict[str, Any]]) -> Facts:
    days = [entry for entry in entries if entry.get("is_daytime") is not False]
    nights = [entry for entry in entries if entry.get("is_daytime") is False]
    highs = _numbers(days, "temperature")
    lows = _numbers(entries, "templow") or _numbers(
        entries if kind == "hourly" else nights, "temperature"
    )
    chances = _numbers(entries, "precipitation_probability")
    return Facts(
        tuple(entry["condition"] for entry in entries if entry.get("condition")),
        max(highs, default=None),
        min(lows, default=None),
        round(max(chances)) if chances else None,
        sum(_numbers(entries, "precipitation")),
    )


def _is_wet(entry: dict[str, Any]) -> bool:
    chance = entry.get("precipitation_probability")
    return chance >= 50 if chance is not None else entry.get("condition") in RAIN | SNOW


def _clock(when: datetime) -> str:
    hour = (when + timedelta(minutes=30)).hour
    if hour in (0, 12):
        return "noon" if hour else "midnight"
    return f"{hour % 12} {'AM' if hour < 12 else 'PM'}"


def _plain(span: Span) -> str:
    return span.said.removeprefix("on ")


def _odds(chance: int, what: str) -> str:
    an = "an" if chance in (8, 11, 18) or 80 <= chance < 90 else "a"
    return f"{an} {chance}% chance of {what}"


class Forecast:
    """One weather service's view, ready to be asked about."""

    def __init__(
        self,
        name: str,
        condition: str,
        current: dict[str, Any],
        forecasts: dict[str, list[dict[str, Any]]],
        now: datetime,
    ) -> None:
        """Keep the current weather and every forecast the service has."""
        self.name, self.condition, self.current = name, condition, current
        self.forecasts = {kind: found for kind, found in forecasts.items() if found}
        self.now = now
        # Everything a weather service reports is in the unit it names here.
        self._celsius = "C" in str(current.get("temperature_unit") or "")

    def answer(self, text: str, about: str, guess: str) -> str:
        """Answer one question."""
        said = text.lower()
        about = next((a for a, w in ABOUT_WORDS.items() if w.search(said)), about)
        asked = spans(text, guess, self.now)
        if about in ("rain", "snow") and STOPS.search(said):
            if stops := self._when_it_stops(asked[0] if asked else None):
                return stops
        if about in ("rain", "snow") and not DAY.search(said):
            if re.search(
                r"\bwhen(['’]?s| (is|will|does|do|are|might|should|can))\b", said
            ):
                return self._next_fall(about)
        if about == "UV" and not self._has_uv(asked):
            about = "general"
        now = asked and asked[0].whole_day and asked[0].start <= self.now
        now = now and "later" not in said
        falls = {"rain": RAIN, "snow": SNOW}.get(about, ())
        if not asked or (now and self.condition in falls):
            return self._right_now(about)
        if not self.forecasts:
            return f"{self.name} doesn't have a forecast."
        read = [(span, self._facts(span, about)) for span in asked]
        found = [known for _, known in read if known]
        if not found:
            return f"The forecast doesn't reach {asked[0].title} yet."
        said = self._say(found, about)
        if len(asked) < 5 and not read[-1][1]:
            beyond = next(span for span, known in read if not known)
            said += f" The forecast doesn't reach {beyond.title} yet."
        return said

    def _say(self, found: list[tuple[Span, Facts]], about: str) -> str:
        if about in MEASURED:
            told = found if len(found) < 5 else found[:2]
            return " ".join(self._measured(span, about) for span, _ in told)
        if len(found) > 1:
            return self._several(found, about)
        span, facts = found[0]
        if about in ("rain", "snow"):
            return self._falling(span, facts, about)
        if about == "temperature":
            return self._temperature(span, facts)
        return self._general(span, facts)

    def _facts(self, span: Span, about: str) -> tuple[Span, Facts] | None:
        """Read the forecast that fits a stretch of time best, and what it covers."""
        # This morning's rain doesn't matter any more tonight.
        by_hour = not span.whole_day or (
            span.start == self.now and about in ("rain", "snow")
        )
        order = ("hourly", "twice_daily", "daily")
        for kind in order if by_hour else reversed(order):
            if entries := _entries(kind, self.forecasts.get(kind, []), span):
                # A daily forecast can't tell tonight from the rest of the day.
                if kind == "daily" and not span.whole_day:
                    days = (span.start.date() - self.now.date()).days
                    span = _day(self.now, days)
                return span, _sum_up(kind, entries)
        return None

    def _right_now(self, about: str) -> str:
        temperature = self.current.get("temperature")
        looks = LOOKS.get(self.condition, (self.condition,))[0]
        if about in ("rain", "snow"):
            falls = self.condition in (RAIN if about == "rain" else SNOW)
            if falls:
                return f"It's {looks} right now."
            return f"It isn't {about}ing right now. It's {looks}."
        if about in MEASURED:
            key, now_said, _ = MEASURED[about]
            value = self.current.get(key)
            if value is None:
                return f"{self.name} doesn't report that."
            unit = self.current.get("wind_speed_unit", "")
            return f"{now_said.format(round(value), unit=unit)} right now."
        if temperature is None:
            return f"It's {looks} outside."
        feels = self.current.get("apparent_temperature")
        differs = feels is not None and abs(feels - temperature) >= (
            2 if self._celsius else 4
        )
        extra = f", and it feels like {round(feels)}°" if differs else ""
        if about == "temperature":
            return f"It's {round(temperature)}° outside{extra}."
        return f"It's {looks} and {round(temperature)}° outside{extra}."

    def _what_falls(self, facts: Facts) -> str:
        conditions = set(facts.conditions)
        rain, snow = conditions & RAIN, conditions & SNOW
        if rain and snow:
            return "rain and snow"
        freezing = facts.high is not None and facts.high <= (0 if self._celsius else 32)
        return "snow" if snow or (freezing and not rain) else "rain"

    def _hours(self, span: Span) -> list[dict[str, Any]]:
        return _entries("hourly", self.forecasts.get("hourly", []), span)

    def _falling(self, span: Span, facts: Facts, about: str) -> str:
        what = self._what_falls(facts)
        unlikely = not facts.wet if facts.chance is None else facts.chance < 10
        if about == "snow" and "snow" not in what:
            rain = "" if unlikely else f" {self._falling(span, facts, 'rain')}"
            return f"No snow expected {span.said}.{rain}"
        if unlikely:
            return f"No {about} expected {span.said}."
        first = next((hour for hour in self._hours(span) if _is_wet(hour)), None)
        starts = ""
        if first and first["start"] > span.start + timedelta(hours=1):
            starts = f", starting around {_clock(first['start'])}"
        if facts.chance is None:
            return f"Expect {what} {span.said}{starts}."
        return f"There's {_odds(facts.chance, what)} {span.said}{starts}."

    def _when_it_stops(self, span: Span | None) -> str | None:
        """Find the first dry hour after the rain, when hours are known."""
        day = _day(self.now, 0)
        span = span or Span(self.now, day.end + timedelta(days=1), "", "")
        wet = None
        for hour in self._hours(
            Span(span.start, span.end + timedelta(days=1), span.said, span.title)
        ):
            if _is_wet(hour):
                wet = wet or hour
            elif wet:
                what = "snow" if wet.get("condition") in SNOW - RAIN else "rain"
                days = (hour["start"].date() - self.now.date()).days
                on = "" if not days else f" {_day(self.now, days).said}"
                return f"The {what} should stop around {_clock(hour['start'])}{on}."
        return None

    def _has_uv(self, asked: list[Span]) -> bool:
        if not asked:
            return self.current.get("uv_index") is not None
        every = [entry for found in self.forecasts.values() for entry in found]
        return bool(_numbers(every, "uv_index"))

    def _next_fall(self, about: str) -> str:
        """Find the next day with rain or snow."""
        last = None
        for offset in range(10):
            if not (known := self._facts(_day(self.now, offset), about)):
                continue
            span, facts = known
            last = span
            likely = facts.wet if facts.chance is None else facts.chance >= 30
            if likely and about in ("rain", self._what_falls(facts)):
                return self._falling(span, facts, about)
        if not last:
            return f"{self.name} doesn't have a forecast."
        return f"No {about} expected through {_plain(last)}."

    def _temperature(self, span: Span, facts: Facts) -> str:
        high, low = facts.high, facts.low
        if not span.whole_day and high is not None and low is not None:
            if span.title in ("Tonight", "Overnight") or "night" in span.said:
                return f"It'll get down to {round(low)}° {span.said}."
            if round(low) == round(high):
                return f"It'll be about {round(high)}° {span.said}."
            return f"It'll be {round(low)} to {round(high)}° {span.said}."
        if not (extent := self._extent(facts)):
            return "The forecast doesn't include temperatures."
        return f"{span.title} has {extent}."

    @staticmethod
    def _extent(facts: Facts) -> str:
        ends = [
            f"a {name} of {round(value)}°"
            for name, value in (("high", facts.high), ("low", facts.low))
            if value is not None
        ]
        return " and ".join(ends)

    def _general(self, span: Span, facts: Facts) -> str:
        said = f"{span.title} looks {facts.looks or 'uncertain'}"
        rain = facts.chance is not None and facts.chance >= 20
        odds = _odds(facts.chance or 0, self._what_falls(facts))
        if extent := self._extent(facts):
            return f"{said}, with {extent}{f', and {odds}' if rain else ''}."
        return f"{said}{f', with {odds}' if rain else ''}."

    def _measured(self, span: Span, about: str) -> str:
        key, _, later = MEASURED[about]
        for kind in ("hourly", "twice_daily", "daily"):
            entries = _entries(kind, self.forecasts.get(kind, []), span)
            if values := _numbers(entries, key):
                unit = self.current.get("wind_speed_unit", "")
                return f"{later.format(round(max(values)), unit=unit)} {span.said}."
        return (
            f"The forecast doesn't include {about if about == 'UV' else about.lower()}."
        )

    def _several(self, found: list[tuple[Span, Facts]], about: str) -> str:
        """Sum up more than one day."""
        if about not in ("rain", "snow"):
            days = []
            for span, facts in found:
                looks = "" if about == "temperature" else f" {facts.looks},"
                ends = [round(t) for t in (facts.low, facts.high) if t is not None]
                days.append(f"{span.title}:{looks} {' to '.join(map(str, ends))}°.")
            return " ".join(days)
        falls = [
            (span, facts, what)
            for span, facts in found
            if about in (what := self._what_falls(facts)) or about == "rain"
            if (facts.wet if facts.chance is None else facts.chance >= 20)
        ]
        if not falls:
            return f"No {about} expected {say_days([span for span, _ in found], 'or')}."
        days = [
            f"{what} {span.said}"
            + (f" ({facts.chance}%)" if facts.chance is not None else "")
            for span, facts, what in falls
        ]
        listed = days[0] if len(days) == 1 else f"{', '.join(days[:-1])} and {days[-1]}"
        return f"Expect {listed}."
