"""What happened at home, for two people who come and go, one of whom asks.

DRAWN checks what an app gets to draw. It has to say the same as the sentence.
"""

import re


def says(*parts):
    return lambda c, s: not c and all(re.search(part, s) for part in parts)


def is_said(speech):
    return lambda c, s: not c and s == speech


OUT = (
    "Someone came to the front door twice, and the garage door was open for 20 minutes."
)
LAST_OUT = is_said(f"You were last out yesterday. {OUT}")
LAST_NIGHT = is_said(
    "The water heater leak sensor went off at 9:14 PM, for 6 minutes. The back door"
    " opened once, and Alex came home."
)


def has_changed(speech, count):
    """Check the answer, and how much is left on the list it changed."""
    return lambda c, s: (
        s == speech and [new["state"] for _, new in c.values()] == [str(count)]
    )


WEEK = is_said(
    "Seven things. Call the plumber was due yesterday, and two things are for today."
)
TODAY = is_said(
    "Call the plumber was due yesterday. Three things today: Water the plants,"
    " Pay the gas bill at 3:30 PM and Order air filters."
)

NOTHING = "Okay, I haven't changed anything."

CHECKS = {
    "what do I need to do this week": WEEK,
    "anything on our to-do lists for this week": WEEK,
    "what chores are left this week": WEEK,
    "what do I need to do today": TODAY,
    "which jobs do we still have to get done today": TODAY,
    "what's due tomorrow": is_said("One thing tomorrow: Take the bins out."),
    "what's on the house list": is_said(
        "House: Call the plumber, Water the plants, Take the bins out and Order air filters."
    ),
    "is anything overdue": is_said(
        "Eight things. Call the plumber was due yesterday, and two things are for today."
    ),
    "add clean the gutters to my to-do list": is_said(
        "Which list: Bills, Family or House?"
    ),
    "don't let me forget to call grandma": is_said(
        "Which list: Bills, Family or House?"
    ),
    "what's on the shopping list": is_said(
        "Shopping: Milk, Eggs, Coffee beans, Olive oil and Dishwasher tablets."
    ),
    "what do we need from the store": is_said(
        "Shopping: Milk, Eggs, Coffee beans, Olive oil and Dishwasher tablets."
    ),
    "add bread, butter and milk to the shopping list": has_changed(
        "Added bread and butter. Milk was already on it.", 7
    ),
    # Home Assistant knows these two sentences, but would add milk once more.
    "add milk to my shopping list": is_said("Milk is already on Shopping."),
    "add bread to my shopping list": has_changed("Added bread.", 6),
    "we're out of milk": is_said("Milk is already on Shopping."),
    "I got the milk and the eggs": has_changed("Checked off Milk and Eggs. 3 left.", 3),
    "I got some eggs": has_changed("Checked off Eggs. 4 left.", 4),
    "we ran out of milk": is_said("Milk is already on Shopping."),
    "the library books are back": has_changed(
        "Checked off Return the library books. 1 left.", 1
    ),
    "we have milk now": has_changed("Checked off Milk. 4 left.", 4),
    "I bought coffee and bananas": has_changed(
        "Checked off Coffee beans. 4 left. I didn't find bananas.", 4
    ),
    "I already watered the plants": has_changed(
        "Checked off Water the plants. 3 left.", 3
    ),
    "I called the plumber": has_changed("Checked off Call the plumber. 3 left.", 3),
    # They may have done something else with the plumber.
    "I paid the plumber": is_said("Is “Call the plumber” done?"),
    "I talked to the plumber": is_said("Is “Call the plumber” done?"),
    # What was eaten isn't something to buy, unless it's all gone.
    "we had pizza tonight": is_said(NOTHING),
    "we watched a movie with popcorn": is_said(NOTHING),
    "we ate all the eggs": is_said("Eggs are already on Shopping."),
    "we finished the milk": is_said("Milk is already on Shopping."),
    "we ran out of butter": has_changed("Added butter.", 6),
    "I took the bins out": has_changed("Checked off Take the bins out. 3 left.", 3),
    "I paid the gas bill": has_changed("Checked off Pay the gas bill. 1 left.", 1),
    "I watered the plants and called the plumber": has_changed(
        "Checked off Call the plumber and Water the plants. 2 left.", 2
    ),
    "I haven't watered the plants": lambda c, s: not c,
    "fire up the hot tub so it's ready when we get back": is_said(
        "I can't do that yet."
    ),
    "I fed the dog": is_said("I didn't find that on your lists."),
    "we need to fix the fence": is_said("Which list: Bills, Family or House?"),
    "remind me to get batteries at the store": has_changed("Added batteries.", 6),
    "remind me to buy bread at 5 PM": has_changed(
        "Added bread. I can't send reminders.", 6
    ),
    "remind me to call grandma": is_said(
        "I can't send reminders. Which list: Bills, Family or House?"
    ),
    "is the car home": is_said("Yes, Volvo is home."),
    "is the volvo gone": is_said("No, Volvo is home."),
    "where is my car": is_said("Volvo is home."),
    "where did I park the car": is_said("Volvo is home."),
    "is alex's phone here": is_said("No, Alex's Phone isn't home."),
    "is the car locked": says("^I can't find that"),
    "was the car home yesterday": is_said("Yes, until 8:10 AM and from 5:20 PM."),
    "where was the car last night": is_said("Volvo was home the whole time."),
    "when did the car get home yesterday": is_said("Volvo got home at 5:20 PM."),
    # After midnight, last night isn't over yet.
    "was Alex home last night": says(r"^Yes, (from|since) 8:30 PM\.$"),
    "where was Alex yesterday": is_said(
        "Alex was home until 8:30 AM, from 4:38 to 7:00 PM and from 8:30 PM."
    ),
    "when did Sam leave yesterday": is_said("Sam left at 9:12 AM and 1:02 PM."),
    "how long was Alex out yesterday": is_said(
        "Alex was away for 9 hours 38 minutes in total."
    ),
    "was Alex at work yesterday": is_said("No, Alex wasn't at Work yesterday."),
    "when did Alex get home": is_said("Alex got home yesterday at 8:30 PM."),
    "where was I yesterday at noon": is_said("You were away at 12:00 PM."),
    "were Alex and Sam home last night": says(
        r"^Yes, Sam the whole time, and Alex (from|since) 8:30 PM\.$"
    ),
    "where was everyone yesterday": says("^Alex was home until", "Sam was home until"),
    "where were alex and sam yesterday": is_said(
        "Alex was home until 8:30 AM, from 4:38 to 7:00 PM and from 8:30 PM. Sam was"
        " home until 9:12 AM, from 1:00 to 1:02 PM and from 5:50 PM."
    ),
    "did anyone come to the house yesterday": is_said(
        "Front Doorbell saw someone 4 times."
    ),
    "who was home last night": says(
        r"^Sam the whole time, and Alex (from|since) 8:30 PM\.$"
    ),
    "was anyone home yesterday at 3 PM": is_said("No, nobody was home at 3:00 PM."),
    "was everyone home last night": says(r"^No, Alex only (from|since) 8:30 PM\.$"),
    "who left first yesterday": is_said("Alex left at 8:30 AM."),
    "is anyone home": is_said("Yes, Alex and Sam are home."),
    "who's home right now": is_said("Alex and Sam are home."),
    "where is everyone": is_said("Alex and Sam are home."),
    # Nobody knows where Guest is.
    "is everyone home": is_said("Yes, Alex and Sam are home."),
    "is everyone out": is_said("No, Alex and Sam are home."),
    "where is Sam": is_said("Sam is home."),
    "is Alex home": is_said("Yes, Alex is home."),
    "is Sam away": is_said("No, Sam is home."),
    "where am I": is_said("You are home."),
    "am I home": is_said("Yes, you are home."),
    "did Sam get home": is_said("Yes, Sam is home."),
    "are Alex and Sam home": is_said("Yes, Alex and Sam are home."),
    "is nobody home": is_said("No, Alex and Sam are home."),
    "is the house empty": is_said("No, Alex and Sam are home."),
    "who isn't home right now": is_said("Everyone is home."),
    "is anyone away": is_said("No, nobody is away."),
    "did everyone leave": is_said("No, Alex and Sam are home."),
    "is anybody at work": is_said("No, nobody is at Work."),
    "what happened while we were out": LAST_OUT,
    "did anything happen while we were gone": LAST_OUT,
    "what did we miss while everyone was away": LAST_OUT,
    "catch me up on what happened since we left": LAST_OUT,
    "anything going on while nobody was home": LAST_OUT,
    "how was the house while we were at the beach": LAST_OUT,
    # Sam was home then.
    "what happened while I was out": is_said(
        "You were last out yesterday. Nobody came by, and no door or window opened."
    ),
    # On a day that they name, that is every time they were out.
    "what happened while we were out yesterday": is_said(OUT),
    "What happened yesterday, while we were out?": is_said(OUT),
    # What speech-to-text makes of "we".
    "What happened while you were out yesterday?": is_said(OUT),
    "what happened while I was out yesterday": is_said(OUT.replace("twice", "3 times")),
    "what happened yesterday from when I left until I came back": is_said(
        OUT.replace("twice", "3 times")
    ),
    "what happened while I was out two days ago": says(
        r"^Nobody came by while you were out on \w+, and no door or window opened\.$"
    ),
    "what happened while I was out three days ago": says(
        r"^You weren't out on (\w+)\. Nobody came by, and no door or window opened\.$"
    ),
    "what happened while we were out three days ago": says(
        r"^Someone was home the whole time on \w+\. Nobody came by"
    ),
    "what happened while we were gone six days ago": says(
        r"^The house alarm went off at 1:05 PM, for 4 minutes\.$"
    ),
    "what happened while we were out two weeks ago": says("^I can only see back to"),
    "what happened while we were out the other day": is_said(
        "I'm not sure which day you mean."
    ),
    "what happened last night": LAST_NIGHT,
    "did I miss anything last night": LAST_NIGHT,
    "did anything happen while we were asleep": LAST_NIGHT,
    "was it a quiet night": LAST_NIGHT,
    "give me a rundown of last night": LAST_NIGHT,
    "what happened yesterday": says(
        r"^The water heater leak sensor went off at 9:14 PM, for 6 minutes\."
        r" Someone came to the front door 4 times, and the garage door opened twice\.$"
    ),
    "what happened in the garage yesterday evening": is_said(
        "The camera saw a vehicle at 6:40 PM, and the door was open for 7 minutes."
    ),
    "what happened in the kitchen yesterday": is_said("The back door opened once."),
    "did anything happen in the den yesterday": is_said(
        "No, no door or window opened yesterday."
    ),
    "what happened in the backyard yesterday": is_said("Nobody was there yesterday."),
    "what happened in the backyard on the porch yesterday": says("saw someone 4 times"),
    "did anything happen four days ago": says(
        r"^No, nobody came by on \w+, and no door or window opened\.$"
    ),
    "what happened two days ago": says(r"^Alex was out for 2 hours, and Sam was out"),
    "what happened six days ago": says(
        r"^The house alarm went off at 1:05 PM, for 4 minutes\."
    ),
    "what happened today": says(""),
    "what happened this past week": says(
        r"^The water heater leak sensor went off yesterday at 9:14 PM, for 6 minutes\."
        r" The house alarm went off on \w+ at 1:05 PM, for 4 minutes\."
        r" Someone came to the front door 4 times and was in the backyard on \w+ at"
        r" 11:00 AM\.$"
    ),
    # Other questions about that time.
    "did anyone come by while we were out": says(
        "yesterday. Front Doorbell saw someone twice"
    ),
    "did anyone come by while we were out yesterday": says(
        "^Front Doorbell saw someone twice"
    ),
    "did anyone come by while I was out three days ago": says(
        r"^You weren't out on (\w+)\. No, the cameras didn't see anyone on \1\.$"
    ),
    "was anyone at the front door while we were out": is_said(
        "You were last out yesterday. Yes, twice, last at 3:12 PM."
    ),
    "did the back door open while we were out": is_said(
        "You were last out yesterday. No, the back door stayed closed while you were"
        " out."
    ),
    "did the garage door open while I was out two days ago": says(
        r"^No, the garage door stayed closed while you were out on \w+\.$"
    ),
    "was the kitchen light on while we were at work": says(
        "yesterday. No.* while you were out"
    ),
    # About one thing, or not about the home.
    "did the back door open last night": is_said("Yes, at 10:05 PM, for 1 minute."),
    "was anyone in the backyard yesterday": says("^No"),
    "show me the backyard": is_said("Here's the backyard."),
    "what's going on in the backyard": is_said("Here's the backyard."),
    "turn on the kitchen light": lambda c, s: list(c) == ["light.kitchen"],
    # The time is when they leave, not when to start.
    "warm up the car, we leave in ten minutes": is_said("I can't do that yet."),
    "turn on the kitchen lights, guests arrive in ten minutes": (
        lambda c, s: list(c) == ["light.kitchen"]
    ),
    "turn on the kitchen lights because I have to go in ten minutes": (
        lambda c, s: list(c) == ["light.kitchen"]
    ),
    "turn on the kitchen lights in ten minutes": says("in ten minutes"),
    "turn on the kitchen lights please, in ten minutes": says("in ten minutes"),
    "what happened to the dinosaurs": says("(?i)dinosaur|asteroid|extinct|million"),
}


def is_called(label):
    return lambda extra: bool(re.search(label, extra["activity"]["label"]))


def lists(*wanted, **quiet):
    """Check what is drawn, in order, and what stayed quiet."""

    def test(extra):
        activity = extra.get("activity") or {}
        drawn = [
            (h["entity_id"].split(".")[1], len(h["times"])) for h in activity["history"]
        ]
        return drawn == list(wanted) and quiet.items() <= activity["quiet"].items()

    return test


ACTIVITY = {
    "what happened while we were out": lists(
        ("front_doorbell_person", 2),
        ("garage_door", 1),
        # The last one to leave and the first to come home.
        ("sam", 1),
        ("alex", 1),
        cameras=1,
        # Not the one that was open all along.
        doors=1,
        windows=1,
        locks=1,
        alarms=3,
    ),
    "what happened while I was out": is_called("^While you were out yesterday$"),
    "what happened while I was out two days ago": is_called(
        r"^While you were out on \w+$"
    ),
    "what happened while I was out three days ago": is_called(r"^\w+day$"),
    "what happened last night": lists(
        ("water_heater_leak", 1), ("back_door", 1), ("alex", 1)
    ),
    "did anything happen four days ago": lists(),
    "what happened in the garage yesterday evening": lists(
        ("garage_car", 1), ("garage_door", 1)
    ),
    "did the back door open last night": lambda extra: "activity" not in extra,
}
