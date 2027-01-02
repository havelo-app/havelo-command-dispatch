"""Questions about the past, in a home with a week of it.

DRAWN checks what an app gets to draw. It has to say the same as the sentence.
"""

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
    # Not when the shades in there closed, and not every time.
    "at what time was the bedroom door closed for the last time yesterday?": is_said(
        "At 11:40 PM."
    ),
    "when did the bedroom door first open yesterday": is_said(
        "At 7:10 AM, for 2 minutes."
    ),
    "when did the bedroom window last close yesterday": is_said("At 10:30 AM."),
    "when did the bedroom shades last close yesterday": says(
        "Alex Shades last closed at 8:00 PM and", "Sam Shades last closed at 8:00 PM"
    ),
    "what was the last time the garage door opened this week": says(
        r"^Yesterday at 5:36 PM, for 1 hour 9 minutes\.$"
    ),
    "are the bedroom shades closed": says("No shades are open in the Main Bedroom"),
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
    "how long was the garage open yesterday and how cold did the nursery get last night": (
        says("1 hour 24 minutes, in three", "down to 66.4 °F at 10:15 PM")
    ),
    "what's the highest temperature in the nursery this week": says(r"73\.5 °F"),
    "what's the high on friday": lambda c, s: not c and "got up" not in s,
    "which doors opened yesterday": says("Front Door opened 4 times", "Garage Door"),
    "were any lights on last night": says("Porch Light was on", "Closet Light was on"),
    "how long were the closet light and the porch light on yesterday": says(
        "Porch Light was on for 5 hours", "Closet Light was on for 1 hour 30 minutes"
    ),
    "garage door openings yesterday": is_said("3 times."),
    "how many garage door openings yesterday": is_said("3 times."),
    "how many garage door openings were there yesterday": is_said("3 times."),
    "number of front door openings this past week": says("^27 times, 9 of them on"),
    "when were the garage door openings yesterday": says("^At 7:42 AM, 12:15 PM and"),
    "how many times was the garage door opened yesterday": is_said("3 times."),
    "front door and garage door openings yesterday": is_said(
        "Front Door opened 4 times. Garage Door opened 3 times."
    ),
    # Each one that they name, also those that didn't.
    "when were the front door and the garage door last opened yesterday": is_said(
        "Front Door last opened at 6:22 PM, for 2 minutes."
        " Garage Door last opened at 5:36 PM, for 1 hour 9 minutes."
    ),
    "when did the front door and back door last open yesterday": is_said(
        "Front Door last opened at 6:22 PM, for 2 minutes."
        " Back Door stayed closed yesterday."
    ),
    "how often did the front door and the garage open yesterday": is_said(
        "Front Door opened 4 times. Garage Door opened 3 times."
    ),
    "did the back door or the bedroom window open yesterday": is_said(
        "Back Door stayed closed yesterday."
        " Main Bedroom Window opened at 10:00 AM, for 30 minutes."
    ),
    "were the front door and the garage open at 6 pm yesterday": is_said(
        "Front Door was closed at 6:00 PM. Garage Door was open from 5:36 to 6:45 PM."
    ),
    "when was the closet light and porch light last on": says(
        "^Closet Light last turned on yesterday at 7:30 PM, for 1 hour 30 minutes",
        "Porch Light last turned on yesterday at 6 PM, for 5 hours",
    ),
    "is the den window open and lock the front door": is_said(
        "Den Window is open. I can't open, close or lock doors."
    ),
    "how long was the front door unlocked yesterday": says("7 minutes, in two"),
    "how humid was the basement this past week": is_said(
        "Between 51% and 70%, and 61% on average."
    ),
    "what was the average humidity in the basement this week": says("61% on average"),
    "how cold did the nursery get last night": is_said(
        "It got down to 66.4 °F at 10:15 PM."
    ),
    "when was the nursery warmest this week": says(r"73\.5 °F on \w+ at 3:20 PM"),
    "did it get above 80 in the nursery this week": says(r"^No, it got up to 73\.5"),
    "did the freezer go above 10 degrees yesterday": says(r"^Yes, it got up to 14\.5"),
    "how cold did it get last night": says(r"^It got down to 24 °F outside at 9:01 PM"),
    "how cold did the den get yesterday": says(r"^It got down to 66 °F"),
    "what was the humidity in the nursery and the basement yesterday": says(
        "The Basement was between 57%", "The Nursery was between 42%"
    ),
    "did it get above 70 in the nursery and the den yesterday": says(
        r"[Tt]he Nursery got up to", r"[Tt]he Den got up to"
    ),
    # The day says that it is over, whatever the verb says.
    "how is the nursery temperature compared to the den temperature last night": says(
        "The Den was between 66 and 69 °F", "The Nursery was between 66.4 and 70.8 °F"
    ),
    "nursery vs den temperature last night": says("The Den was", "The Nursery was"),
    # Two sentences, without "I don't know what to compare it with".
    "how does the temperature of the nursery compare to the bedroom today": says(
        r"^The Nursery was [^.]+(\.\d[^.]+)*\. The Main Bedroom was [^.]+(\.\d[^.]+)*\.$"
    ),
    "how did the den compare to the nursery last night": says(
        "^The Den was between 66 and 69 °F", "The Nursery was between 66.4 and 70.8 °F"
    ),
    "how does the nursery compare to outside today": says(
        "^The Nursery was between .* on average", r"It was between .* °F outside"
    ),
    "how does today compare to yesterday in the nursery": says(
        r"^[\d.]+ °F (warmer|cooler) on average\. Between .* on average today\."
        r" Between 66\.4 and 71\.2 °F, and .* on average yesterday\.$"
    ),
    "compare today with yesterday in the den": says("on average today", "yesterday"),
    "how does the nursery compare to yesterday": says(
        r"^It's 70\.6 °F now\. It was between 66\.4 and 71\.2 °F"
    ),
    "did the front door open and close yesterday": says("^Yes, 4 times, last at"),
    "how often did the front door open and close yesterday": is_said("4 times."),
    # No one knows when that was, and all of the day isn't an answer.
    "what happened yesterday during my shift": says("^I don't know when that was"),
    "did the front door open during my shift yesterday": says(
        "^I don't know when that was"
    ),
    "what was the humidity in the basement versus the nursery yesterday": says(
        "^The Basement was between 57%", r"The Nursery was between .* on average\.$"
    ),
    "how does the nursery temperature compare to the loft last night": says(
        r"I don't know what to compare it with\.$"
    ),
    "is the nursery warmer than last night": says(
        r"^Yes, [\d.]+ °F warmer than the average\. It's 70\.6 °F now\. It was between 66\.4 and 70\.8 °F, .* last night\.$"
    ),
    "how's the freezer compared to yesterday": says(
        r"^It's 0\.4 °F now\. It was between -1\.5 and 14\.5 °F"
    ),
    "what's the temperature in the nursery": says("71° in the Nursery"),
    # "The bedroom" is the Main Bedroom, as there is no other.
    "how was the temperature of the nursery compared to the bedroom last night": says(
        "The Nursery was between 66.4", "The Main Bedroom was between 67.2 and 69 °F"
    ),
    "was the nursery warmer than outside last night": says(
        r"^Yes, by [\d.]+ °F on average\. The Nursery was between 66.4",
        "It was between 24 and .* °F outside",
    ),
    "was it colder outside than in the nursery last night": says(
        r"^Yes, by [\d.]+ °F on average\. It was between 24 and .* °F outside"
    ),
    # The first one that they name is the one that they ask about.
    "was the nursery warmer than the bedroom last night": says(
        r"^Yes, by [\d.]+ °F on average\. The Nursery .* The Main Bedroom was between"
    ),
    "was the bedroom warmer than the nursery last night": says(
        r"^No, it was [\d.]+ °F cooler on average\. The Main Bedroom .* The Nursery was"
    ),
    "which was colder last night, the nursery or the den": says(
        r"^The Den, by [\d.]+ °F on average\. The Nursery was between"
    ),
    "was the nursery warmer than the den at 3 am": says(
        r"^Yes, by [\d.]+ °F\. The Nursery was [\d.]+ °F at 3:00 AM\. The Den was"
    ),
    "was the basement more humid than the nursery yesterday": says(
        r"^Yes, by 1[567]% on average\. The Basement was .* on average\.$"
    ),
    "is the basement more humid than the nursery": is_said(
        "Yes, by 17%. It's 61% in the Basement and 44% in the Nursery."
    ),
    "is the den warmer than the nursery": is_said(
        "No, it's 3° cooler. It's 68° in the Den and 71° in the Nursery."
    ),
    "tell me if the nursery was hotter than the office yesterday": says(
        r"^Yes, by [\d.]+ °F on average\. .* The Home Office was .* on average\.$"
    ),
    # The Office has no such sensors, but there is also a Home Office.
    "how was the temperature of the nursery compared to the office last night": says(
        "The Nursery was between 66.4", "The Home Office was between 63.4 and 66 °F"
    ),
    "how cold did the office get last night": is_said(
        "The Home Office got down to 63.4 °F at 11:00 PM."
    ),
    "what's the temperature in the office": says("65° in the Home Office"),
    "is anything open in the office": is_said("Home Office Door is closed."),
    "at what time was the office door closed for the last time yesterday": says(
        "[Aa]t 5:20 PM"
    ),
    "how was the nursery temperature compared to the kitchen last night": says(
        "^The Nursery was between 66.4",
        r"I can't find a temperature sensor in the Kitchen\.$",
    ),
    "was the nursery warmer than the loft last night": says(
        "^The Nursery was between 66.4", r"I don't know what to compare it with\.$"
    ),
    # Without a verb, the AI took these for something to do.
    "nursery temperature last night": says("^Between 66.4 and 70.8 °F"),
    "show me the temperature in the nursery yesterday": says("^Between 66.4 and 71.2"),
    "make the den as warm as last night": lambda c, s: list(c) == ["climate.den"],
    "how much energy did the dryer use this past week": says(
        r"^9\.4 kWh, more than half of it on \w+\.$"
    ),
    "how much power did the dryer use yesterday": is_said("1.6 kWh."),
    # Without the statistics that Home Assistant makes of other meters.
    "how much energy did the washer use this past week": says(r"^0\.7 kWh"),
    "was the dryer running yesterday": says("^I can only tell how things are now"),
    "is the back door open": is_said("Back Door is closed."),
    # There is no car here.
    "is the car home": says("^I can't tell"),
    "turn on the porch light and tell me how long the garage was open yesterday": (
        lambda c, s: list(c) == ["light.porch"] and "1 hour 24 minutes" in s
    ),
}


def one(history, key, count):
    return len(history) == 1 and len(history[0][key]) == count


DRAWN = {
    "how long was the garage open yesterday": lambda h: (
        one(h, "times", 3)
        and (h[0]["label"], h[0]["way"]) == ("Yesterday", "open")
        and "on" in h[0]["states"]
    ),
    "how often did the front door open this past week": lambda h: one(h, "times", 27),
    "when were the front door and the garage door last opened yesterday": lambda h: (
        [(one["entity_id"], len(one["times"])) for one in h]
        == [("binary_sensor.front_door", 4), ("cover.garage_door", 3)]
    ),
    "did the back door open yesterday": lambda h: one(h, "times", 0),
    "when did the smoke detector last go off": lambda h: one(h, "times", 1),
    "how humid was the basement this past week": lambda h: (
        h[0]["marks"] == ["low", "high"]
        and (h[0]["low"]["value"], h[0]["high"]["value"], h[0]["average"])
        == (51, 70, 61)
    ),
    "how cold did the nursery get last night": lambda h: (
        h[0]["marks"] == ["low"] and h[0]["low"]["value"] == 66.4
    ),
    "how does today compare to yesterday in the nursery": lambda h: (
        [one["label"] for one in h] == ["Today", "Yesterday"]
    ),
    # Two rooms are only drawn together when these are the same.
    "how is the nursery temperature compared to the den temperature last night": (
        lambda h: (
            {one["entity_id"] for one in h}
            == {"climate.den", "sensor.nursery_temperature"}
            and len({(one["start"], one["end"], one["unit"]) for one in h}) == 1
            and h[0]["label"] == "Last night"
        )
    ),
    "how much energy did the dryer use this past week": lambda h: (
        one(h, "totals", 7)
        and round(sum(bar["value"] for bar in h[0]["totals"]), 1) == 9.4
    ),
}
