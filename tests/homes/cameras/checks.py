"""Questions about what cameras see, for the ways that integrations report it.

DRAWN checks what an app gets to draw. It has to say the same as the sentence.
"""

import re


def says(*parts):
    return lambda c, s: not c and all(re.search(part, s) for part in parts)


def is_said(speech):
    return lambda c, s: not c and s == speech


def draws(camera, sees, count):
    def test(history):
        return len(history) == 1 and (
            (history[0].get("camera"), history[0].get("sees"))
            == (f"camera.{camera}", sees)
            and len(history[0]["times"]) == count
        )

    return test


CHECKS = {
    # Any car could be there.
    "is the car home": is_said("The Garage Camera sees a vehicle now."),
    "is my car in the garage": is_said("Yes, there's a vehicle there now."),
    "show me the backyard": is_said("Here's the backyard."),
    "show me the front door and the backyard": is_said(
        "Here are the front door and the backyard."
    ),
    "pull up the garage camera": is_said("Here's the garage camera."),
    "can I see the back yard please": is_said("Here's the back yard."),
    "show me the cameras": is_said("Here are your cameras."),
    "I want to keep an eye on the side yard for a bit": says("^Here's the side yard"),
    "what's going on out in the driveway": is_said("Here's the driveway."),
    "is anyone at the front door": is_said(
        "No, the front door camera doesn't see anyone now."
    ),
    "is anyone in the side yard": is_said("Yes, someone's there now."),
    "is there a car in the garage": is_said("Yes, there's a vehicle there now."),
    "is anyone outside": is_said("Yes, Side Yard sees someone now."),
    "is anyone in the backyard": is_said(
        "No, the backyard camera doesn't see anyone now."
    ),
    "was anyone at the front door yesterday": is_said("Yes, 3 times, last at 4:12 PM."),
    "who was at the front door yesterday": is_said(
        "Someone, 3 times, last at 4:12 PM."
    ),
    "how many people came to the front door yesterday": says("3 times, last at"),
    "when was someone at the front door yesterday": is_said(
        "At 8:15 AM, 12:40 PM and 4:12 PM."
    ),
    "when did a car last pull into the garage": is_said("Yesterday at 6:40 PM."),
    "was anyone in the backyard yesterday": is_said(
        "No, nobody was in the backyard yesterday."
    ),
    "was there an animal in the backyard yesterday": is_said(
        "Yes, twice, last at 3:30 AM."
    ),
    "was anyone on the patio yesterday": is_said("Yes, at 8:05 PM."),
    "did anyone come by yesterday": says("Front Doorbell saw someone 3 times", "Patio"),
    "is anyone in the driveway": is_said(
        "The driveway camera's person sensor isn't exposed to Assist in Home Assistant."
    ),
    "is anyone in the nursery": is_said("The nursery camera doesn't report people."),
    "is anyone in the den": says("Den Motion is seeing motion"),
    "is anyone in the kitchen": says("[Mm]otion"),
    "has the mailman been here": says("^Side Yard saw someone"),
    "did the plumber show up yesterday": says("^Front Doorbell saw someone"),
    "check whether somebody is hanging around by the garage": says(
        "doesn't report people"
    ),
    "anything going on in the backyard": says("backyard"),
    "did the front door open yesterday": is_said("Yes, at 8:15 AM, for 2 minutes."),
    "when was the garage last opened": says("^Yesterday at 6:38 PM"),
    "show me a camera in the attic": says("can't find|don't"),
    "turn on the backyard lights": lambda c, s: list(c) == ["light.backyard_lights"],
    "is the porch light on": says("[Yy]es|is on"),
}

DRAWN = {
    "was anyone at the front door yesterday": draws("front_doorbell_high", "person", 3),
    "when did a car last pull into the garage": draws("garage", "vehicle", 2),
    "was anyone in the backyard yesterday": draws("backyard", "person", 0),
    "was there an animal in the backyard yesterday": draws("backyard", "animal", 2),
    "was anyone on the patio yesterday": draws("patio", "person", 1),
    "did the front door open yesterday": lambda h: "camera" not in h[0],
    "show me the backyard": lambda h: not h,
}
