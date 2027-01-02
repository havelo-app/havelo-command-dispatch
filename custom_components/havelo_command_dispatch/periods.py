"""Which hours or days of the past a question is about."""

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from homeassistant.util import dt as dt_util

from .weather import WEEKDAYS

MONTHS = (
    *("january", "february", "march", "april", "may", "june", "july"),
    *("august", "september", "october", "november", "december"),
)
ORDINALS = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth"
    " thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth"
    " twentieth"
).split()
# The first and last hour of each part, counted from midnight.
PARTS = {"morning": (4, 12), "afternoon": (12, 18), "evening": (17, 24)}
NIGHT = (20, 32)
# Until then, who is still up means the day before.
DAWN = 5
_PART = r"(?P<part>morning|afternoon|evening|night)"
_DAYS = "|".join(WEEKDAYS)
_WEEKDAY = rf"(?P<weekday>{_DAYS})s?"
# "Sunday the 27th" says it twice.
_ITS_DAY = rf"(?:(?:{_DAYS}),? (?:the )?)?"
_MONTH = "|".join(rf"{month[:3]}(?:{month[3:]})?" for month in MONTHS)
_NTH = rf"(?:(?P<nth>\d{{1,2}})(?:st|nd|rd|th)?|(?P<word>{'|'.join(ORDINALS)}))"
_BEFORE = r"(?:\b(?:in|over|during|for|within|from|at|of) )?(?:\bthe )?"
_ON = r"(?:\bon )?(?:\bthe )?"
_AFTER = r"\b(?! (?:room|light|lamp|scene|mode))"
COUNTS = {
    **{
        word: at
        for at, word in enumerate(
            "a two three four five six seven eight nine ten eleven twelve".split(), 1
        )
    },
    **{"an": 1, "one": 1, "couple": 2, "few": 3, "several": 5},
    **{"fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40},
}
_NUMBER = rf"(?P<number>\d+|(?:a )?couple(?: of)?|(?:a )?few|{'|'.join(COUNTS)})"
UNITS = {"minute": 1 / 60, "hour": 1, "day": 24, "week": 168, "month": 720}
# The month and the day of those that are always on the same one.
HOLIDAYS = {
    "christmas eve": (12, 24),
    "christmas": (12, 25),
    "new year eve": (12, 31),
    "new year": (1, 1),
    "halloween": (10, 31),
}
# "On the 27th" and "on Christmas", but not "on the 2nd floor" or the Christmas lights.
_ENDS = r"(?=\W*$|[?.!,]| (?:while|when|at|after|before|around|between|did|was|were)\b)"

# The first that fits is what they mean, so the longer ones come first.
FORMS = {
    name: re.compile(
        (_ON if name in ("weekday", "date", "date of", "day part") else _BEFORE)
        + rf"\b(?:{form})"
        + _AFTER,
        re.IGNORECASE,
    )
    for name, form in {
        "before yesterday": r"day before yesterday",
        "night before last": r"night before last",
        "weekday before last": rf"{_WEEKDAY} before last",
        "weekend before last": r"weekend before last",
        "week before last": r"week before last",
        "weekday ago": (
            rf"{_NUMBER} (?:weeks? ago (?:on )?{_WEEKDAY}|(?P<earlier>{_DAYS})s? ago)"
        ),
        "part ago": rf"{_NUMBER} {_PART}s? ago",
        "clock ago": (
            rf"(?:(?P<half>half an?) |{_NUMBER} (?P<more>and a half )?)"
            r"(?P<unit>minute|hour)s?(?P<too> and a half)? ago"
        ),
        "this time": r"(?:this|same) time yesterday",
        "day part": rf"(?P<day>{'|'.join(WEEKDAYS)}) {_PART}",
        "part": rf"(?P<day>yesterday|this|last) {_PART}",
        "tonight": r"(?:tonight|this evening)",
        "night": r"(?:overnight|(?<!every )(?<!each )night)",
        "ago": rf"{_NUMBER} (?P<unit>days?|weeks?|months?) ago",
        "rolling": (
            r"(?:this |these )?(?:last|past|previous) "
            rf"(?:(?P<half>half)(?: an)? |{_NUMBER} )?"
            r"(?P<unit>minute|hour|day|week|month)s?"
        ),
        "this week": r"(?:this|all) week",
        "this month": r"(?:this|all) month",
        "weekend": r"(?:(?P<which>this|last|past) )?weekend",
        "yesterday": r"yesterday",
        "today": r"(?:today|all day|so far)",
        "date": rf"{_ITS_DAY}(?P<month>{_MONTH})\.?,? (?:the )?{_NTH}(?:,? 20\d\d)?",
        "date of": rf"{_ITS_DAY}{_NTH} (?:of )?(?P<month>{_MONTH})",
        "nth": (
            rf"(?:(?:on )?{_ITS_DAY}the (?P<nth>\d{{1,2}})(?:st|nd|rd|th)"
            rf"|on the (?P<word>{'|'.join(ORDINALS)})){_ENDS}"
        ),
        "holiday": (
            r"(?:on )?(?:last |this )?(?P<holiday>christmas eve|christmas|new year['’]?s eve|new year['’]?s"
            rf"|halloween)(?: day)?{_ENDS}"
        ),
        "weekday": rf"(?:(?:last|this|past|this past) )?{_WEEKDAY}",
    }.items()
}
SINCE = re.compile(r"\b(ever )?since $", re.IGNORECASE)
# "Is it warmer than last night" and "compare it to yesterday" are also about now.
THAN = re.compile(
    r"(?P<by>\b(?:than|as|versus|vs\.?|compared (?:to|with))(?: (?:it|they) (?:was|were))? )$"
    r"|\bcompare\b.*(?P<to>\b(?:to|with) )$",
    re.IGNORECASE,
)
# What says when, but not in a way that any of these can read.
UNREAD = re.compile(
    r"(?<!long )(?<!years )(?<!year )\bago\b|\bbefore last\b|\bthe other (?:day|night|week)\b"
    r"|\b(?:last|past) \w+ (?:nights|mornings|evenings|weekends)\b"
    r"|\b\d{1,2}/\d{1,2}\b|\bon the \d{1,2}(?:st|nd|rd|th)\W*$",
    re.IGNORECASE,
)
# "During my shift" and "while the movie was on" say when, but not to a clock.
DURING = re.compile(
    r"\b(?:during|throughout|while)\b(?! (?:the )?(?:day|night)\b)", re.IGNORECASE
)
CALENDAR = re.compile(r"\blast (week|month)\b", re.IGNORECASE)
# "In the last week" is the past seven days, "last week" is the one before this one.
ROLLS = re.compile(r"\b(the|this) (last|past)\b|\bpast\b", re.IGNORECASE)
CLOCK = r"(?:(\d{1,2})(?!\d)(?::(\d\d))?(?: ?(a\.?m|p\.?m)\b\.?| o['’]?clock)?|(noon|midnight))"
# "Around three" and "at half past nine", but not "after two attempts".
_HOURS = "one two three four five six seven eight nine ten eleven twelve".split()
_HOUR = rf"(?P<hour>\d{{1,2}}|{'|'.join(_HOURS)})"
PART_OF_HOUR = re.compile(
    rf"\b(?:(?P<half>half)|(?:a )?quarter) (?P<way>past|after|to|till) {_HOUR}\b",
    re.IGNORECASE,
)
SPOKEN_HOUR = re.compile(
    rf"\b(?P<how>at|around|about|after|since|before|until|by|between|from|and|to) {_HOUR}"
    r"(?=\W*$|[?.,]| ?(?:[ap]\.?m|o['’]?clock|yesterday|today|tonight|last|this|on|in the"
    rf"|and|to|until|while|when|{_DAYS})\b)",
    re.IGNORECASE,
)
BETWEEN = re.compile(
    rf"\b(?:between|from) {CLOCK} (?:and|to|until|till) {CLOCK}", re.IGNORECASE
)
AT_TIME = re.compile(
    rf"\b(?P<how>at|around|about|after|since|before|until|by) {CLOCK}(?! ?(?:%|°|degrees|percent))",
    re.IGNORECASE,
)
SINCE_TIME = re.compile(rf"\b(?:ever )?since {CLOCK}(?! ?(?:%|°))", re.IGNORECASE)
IN_A_WHILE = re.compile(
    r"\bin (?:\w+ ){0,2}(?:minutes?|hours?)\b|\bhalf an hour\b", re.IGNORECASE
)
# People say "at 3" about anything close to it.
ABOUT_THEN = timedelta(minutes=30)
JUST_NOW = timedelta(hours=4)


@dataclass(frozen=True)
class Period:
    """A stretch of the past, and how to say it."""

    start: datetime
    end: datetime
    # "yesterday" or "on Sunday", for the end of a sentence.
    said: str
    # "Yesterday" or "Sunday", for apps. Empty when its dates say more.
    label: str = ""
    # The moment they ask about: "at 3 AM".
    at: datetime | None = None
    # The only parts of it that count, as when they were out twice that day.
    parts: tuple[tuple[datetime, datetime], ...] = ()
    # They compare something with how it was then.
    than: bool = False

    @property
    def is_long(self) -> bool:
        """Whether a time also needs its day."""
        return self.end - self.start > timedelta(hours=36)


def say_clock(when: datetime) -> str:
    when = dt_util.as_local(when)
    return f"{when.hour % 12 or 12}:{when.minute:02} {'AM' if when.hour < 12 else 'PM'}"


def around(period: Period, now: datetime) -> Period:
    """Return the time around a moment, if they asked about one."""
    if not period.at:
        return period
    start, end = period.at - ABOUT_THEN, period.at + ABOUT_THEN
    return Period(start, min(end, now), f"around {say_clock(period.at)}", period.label)


def is_unread(rest: str) -> bool:
    """Whether what is left of a question still says when."""
    return bool(UNREAD.search(rest))


def is_during(rest: str) -> bool:
    """Whether what is left of a question is about the time of something else."""
    return bool(DURING.search(rest))


def say_date(when: datetime, now: datetime) -> str:
    """Say a day without a preposition: "yesterday", "Sunday" or "December 5"."""
    away = (now.date() - when.date()).days
    if away in (0, 1):
        return ("today", "yesterday")[away]
    if 1 < away < 7:
        return WEEKDAYS[when.weekday()].capitalize()
    year = f", {when.year}" if when.year != now.year and away > 180 else ""
    return f"{when:%B} {when.day}{year}"


def on_day(when: datetime, now: datetime) -> str:
    """Say a day at the end of a sentence: "yesterday" or "on Sunday"."""
    said = say_date(when, now)
    return said if said in ("today", "yesterday") else f"on {said}"


def _midnight(now: datetime, ago: int) -> datetime:
    return dt_util.start_of_local_day(now.date() - timedelta(days=ago))


def _whole_day(now: datetime, ago: int) -> Period:
    start = _midnight(now, ago)
    said = say_date(start, now)
    label = said if len(said.split()) > 1 else said.capitalize()
    end = min(now, _midnight(now, ago - 1))
    return Period(start, end, on_day(start, now), label)


def day_of(when: datetime, now: datetime) -> Period:
    """Return the whole day of a moment."""
    return _whole_day(now, (now.date() - when.date()).days)


def _part_of(now: datetime, ago: int, part: str) -> Period:
    """Return a part of a day. A night begins on it and ends the next morning."""
    midnight = _midnight(now, ago)
    first, last = NIGHT if part == "night" else PARTS[part]
    if part == "night" and ago == 1:
        said = "last night"
    elif ago == 0:
        said = "tonight" if part == "night" else f"this {part}"
    elif ago > 6:
        said = f"on the {part} of {say_date(midnight, now)}"
    else:
        said = f"{on_day(midnight, now)} {part}"
    return Period(
        midnight + timedelta(hours=first),
        min(now, midnight + timedelta(hours=last)),
        said,
        said.removeprefix("on ")[:1].upper() + said.removeprefix("on ")[1:],
    )


def _days(now: datetime, first: int, last: int, said: str) -> Period:
    end = min(now, _midnight(now, last - 1))
    return Period(_midnight(now, first), end, said)


def _on_date(now: datetime, month: int, day: int) -> Period | None:
    """Return the last time that it was this date."""
    for year in (now.year, now.year - 1):
        try:
            date = now.date().replace(year=year, month=month, day=day)
        except ValueError:
            continue
        if date <= now.date():
            return _whole_day(now, (now.date() - date).days)
    return None


def _count_of(number: str) -> int:
    number = number.lower().removesuffix(" of")
    return COUNTS.get(number.split()[-1]) or int(number)


def _rolling(now: datetime, found: re.Match[str]) -> Period:
    unit = found["unit"].lower()
    if found["half"]:
        length = timedelta(hours=UNITS[unit] / 2)
        return Period(now - length, now, f"in the past half {unit}")
    count = _count_of(found["number"] or "1")
    said = f"in the past {f'{count} {unit}s' if count > 1 else unit}"
    if unit in ("minute", "hour"):
        return Period(now - timedelta(hours=count * UNITS[unit]), now, said)
    if unit == "day" and count == 1:
        return Period(now - timedelta(days=1), now, "in the past 24 hours")
    # Whole days, so that each can be counted on its own.
    return _days(now, round(count * UNITS[unit] / 24) - 1, 0, said)


def _nth(found: re.Match[str]) -> int:
    return int(found["nth"] or ORDINALS.index(found["word"].lower()) + 1)


def _since_day(now: datetime, weekday: str) -> int:
    """Return how many days ago it last was that day. Today was a week ago."""
    return (now.weekday() - WEEKDAYS.index(weekday.lower())) % 7 or 7


def _day_at(now: datetime, ago: timedelta) -> Period:
    """Return the day of a moment that was so long ago, with that moment."""
    at = now - ago
    return replace(day_of(at, now), at=at)


def _read(name: str, found: re.Match[str], now: datetime) -> Period | None:
    today = now.weekday()
    match name:
        case "before yesterday":
            return _whole_day(now, 2)
        case "night before last":
            return _part_of(now, 2, "night")
        case "weekday before last":
            return _whole_day(now, _since_day(now, found["weekday"]) + 7)
        case "weekday ago":
            back = _since_day(now, found["weekday"] or found["earlier"])
            weeks = _count_of(found["number"]) - (not found["weekday"])
            return _whole_day(now, back + 7 * weeks)
        case "week before last":
            return _days(now, today + 14, today + 8, "the week before last")
        case "weekend before last":
            begun = (today - 5) % 7 + (14 if today > 4 else 7)
            return _days(now, begun, begun - 1, "the weekend before last")
        case "part ago":
            return _part_of(now, _count_of(found["number"]), found["part"].lower())
        case "clock ago":
            count = 0.5 if found["half"] else _count_of(found["number"])
            count += 0.5 if found["more"] or found["too"] else 0
            return _day_at(now, timedelta(hours=count * UNITS[found["unit"].lower()]))
        case "this time":
            return _day_at(now, timedelta(days=1))
        case "part" | "day part":
            day, part = found["day"].lower(), found["part"].lower()
            if day == "yesterday" or (day == "last" and part == "night"):
                return _part_of(now, 1, part)
            if day == "last":
                return _part_of(now, 1, part)
            if day == "this":
                this = _part_of(now, 0, part)
                is_ahead = this.start >= now and now.hour < DAWN
                return _part_of(now, 1, part) if is_ahead else this
            return _part_of(now, _since_day(now, day), part)
        case "tonight":
            return _part_of(now, int(now.hour < DAWN), "evening")
        case "night":
            return _part_of(now, 1, "night")
        case "ago":
            count = _count_of(found["number"])
            unit = found["unit"].lower().removesuffix("s")
            return _whole_day(now, count * UNITS[unit] // 24)
        case "rolling":
            named = CALENDAR.search(found[0])
            if named and not ROLLS.search(found[0]):
                if named[1].lower() == "week":
                    return _days(now, today + 7, today + 1, "last week")
                last = now.date().replace(day=1) - timedelta(days=1)
                back = (now.date() - last).days
                return _days(now, back + last.day - 1, back, "last month")
            return _rolling(now, found)
        case "this week":
            return _days(now, 6, 0, "in the past week")
        case "this month":
            return _days(now, now.day - 1, 0, "this month")
        case "weekend":
            begun = (today - 5) % 7
            if found["which"] and found["which"].lower() == "last" and today > 4:
                begun += 7
            return _days(now, begun, max(begun - 1, 0), "over the weekend")
        case "yesterday":
            return _whole_day(now, 1)
        case "today":
            return _whole_day(now, 0)
        case "weekday":
            return _whole_day(now, _since_day(now, found["weekday"]))
        case "nth":
            last, day = now.date().replace(day=1) - timedelta(days=1), _nth(found)
            return _on_date(now, now.month if day <= now.day else last.month, day)
        case "holiday":
            said = re.sub(r"year['’]?s", "year", found["holiday"].lower())
            return _on_date(now, *HOLIDAYS[said])
    month = [name[:3] for name in MONTHS].index(found["month"][:3].lower()) + 1
    return _on_date(now, month, _nth(found))


def _hours_of(period: Period, half: str | None) -> Period:
    """Return where to look for a time of day, which for a night begins at 5 PM."""
    days = (period.end.date() - period.start.date()).days
    if days != 1 or period.end - period.start > timedelta(hours=12):
        return period
    # "At 7 last night" is in the evening, and "at 3 last night" before dawn.
    dawn = _midnight(period.end, 0) + timedelta(hours=DAWN)
    end = period.end if half else min(period.end, dawn)
    return replace(period, start=period.start - timedelta(hours=3), end=end)


def _moment(
    period: Period,
    clock: tuple[str | None, ...],
    now: datetime,
    after: datetime | None = None,
    last: bool = False,
) -> datetime | None:
    """Find a time of day in a period. "At 3" is the 3 that is in it."""
    hour, minute, half, name = clock
    period = _hours_of(period, half or name)
    if name:
        hours = [12] if name.lower() == "noon" else [0]
    else:
        hours = [int(hour or 0) % 24]
        if half:
            hours = [hours[0] % 12 + (12 if half.lower().startswith("p") else 0)]
        elif 0 < hours[0] < 13:
            hours = [hours[0] % 12, hours[0] % 12 + 12]
    midnight = dt_util.start_of_local_day(period.start.date())
    fits = sorted(
        moment
        for day in range((period.end.date() - period.start.date()).days + 1)
        for one in hours
        if period.start
        <= (
            moment := midnight
            + timedelta(days=day, hours=one, minutes=int(minute or 0))
        )
        <= period.end
        and (after is None or moment > after)
    )
    if not (hour is None or half or last):
        # Without AM or PM, 3 is in the afternoon and 9 in the morning, unless it
        # was 9 PM just now.
        fits.sort(
            key=lambda moment: (not now - moment < JUST_NOW, not 7 <= moment.hour < 19)
        )
    return fits[-1 if last else 0] if fits else None


def _narrow(period: Period, text: str, now: datetime) -> tuple[Period, str]:
    """Take a time of day into account: "after 10 PM" or "between 2 and 4"."""
    text = re.sub(r"\s+([?.!,])", r"\1", " ".join(text.split()))
    if found := BETWEEN.search(text):
        clocks = found.groups()
        # The half of the day is often said once: "between 2 and 4 PM".
        if clocks[6] and not clocks[2]:
            clocks = (*clocks[:2], clocks[6], *clocks[3:])
        start = _moment(period, clocks[:4], now)
        end = start and _moment(period, clocks[4:], now, start)
        if start and end:
            text = text[: found.start()] + text[found.end() :]
            return Period(start, end, "then", ""), text
        return period, text
    if not (found := AT_TIME.search(text)):
        return period, text
    if not (moment := _moment(period, found.groups()[1:], now)):
        return period, text
    rest = text[: found.start()] + text[found.end() :]
    how = found["how"].lower()
    if how in ("after", "since"):
        return Period(moment, period.end, period.said, period.label), rest
    if how in ("before", "until", "by"):
        start = min(period.start, _hours_of(period, None).start)
        start = period.start if moment > period.start else start
        return Period(start, moment, period.said, period.label), rest
    return Period(period.start, period.end, period.said, period.label, moment), rest


def _with_clocks(text: str) -> str:
    """Write times as digits: "around half past three" becomes "around 3:30"."""

    def hour_of(found: re.Match[str]) -> int:
        said = found["hour"].lower()
        return int(said) if said.isdigit() else _HOURS.index(said) + 1

    def part(found: re.Match[str]) -> str:
        hour, minute = hour_of(found), 30 if found["half"] else 15
        if found["way"].lower() in ("to", "till"):
            hour, minute = (hour - 1) or 12, 60 - minute
        return f"{hour}:{minute}"

    text = PART_OF_HOUR.sub(part, text)
    return SPOKEN_HOUR.sub(lambda found: f"{found['how']} {hour_of(found)}", text)


def names_time(text: str) -> bool:
    """Whether they name a time of day, or one that is a while from now."""
    return bool(AT_TIME.search(_with_clocks(text)) or IN_A_WHILE.search(text))


def past_period(text: str, now: datetime) -> tuple[Period | None, str]:
    """Find the period in a question, and return the question without it."""
    whole, text = text, _with_clocks(text)
    for name, form in FORMS.items():
        if not (found := form.search(text)):
            continue
        if not (period := _read(name, found, now)) or period.start >= now:
            continue
        rest, after = text[: found.start()], text[found.end() :]
        if period.at:
            return period, f"{rest} {after}"
        if SINCE.search(rest):
            rest = SINCE.sub("", rest)
            said = f"since {period.said.removeprefix('on ')}"
            period = Period(period.start, now, said)
        if than := THAN.search(rest):
            rest = rest[: than.start("by" if than["by"] else "to")]
        period, rest = _narrow(period, f"{rest} {after}", now)
        return replace(period, than=bool(than)), rest
    # "At 3 AM" without a day is the last time it was 3 AM.
    today = Period(now - timedelta(days=1), now, "")
    if since := SINCE_TIME.search(text):
        # "Since 3" is the last time that it was 3.
        if moment := _moment(today, since.groups(), now, last=True):
            rest = f"{text[: since.start()]} {text[since.end() :]}"
            return Period(moment, now, f"since {say_clock(moment)}"), rest
    period, rest = _narrow(today, text, now)
    if not period.at:
        return None, whole
    day = _whole_day(now, (now.date() - period.at.date()).days)
    return Period(day.start, day.end, day.said, day.label, period.at), rest


def say_length(length: timedelta) -> str:
    """Say how long: "1 hour 24 minutes"."""
    seconds = round(length.total_seconds())
    if seconds < 60:
        return _count(max(seconds, 1), "second")
    minutes = round(seconds / 60)
    days, hours, rest = minutes // 1440, minutes % 1440 // 60, minutes % 60
    parts = (
        ((days, "day"), (hours, "hour"))
        if days
        else ((hours, "hour"), (rest, "minute"))
    )
    return " ".join(_count(amount, unit) for amount, unit in parts if amount)


def _count(amount: int, unit: str) -> str:
    return f"{amount} {unit}{'' if amount == 1 else 's'}"
