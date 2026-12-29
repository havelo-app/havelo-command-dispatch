"""Doors, small moves, dimming, exceptions and °C in this home."""

from expect import keeps, moved, no_door, only, only_off, refused

CHECKS = {
    "open the driveway gate": refused,
    "could you open the driveway gate": refused,
    "set the driveway gate to 50 percent": refused,
    "crack the driveway gate open a little": refused,
    "open the driveway gate and turn on the lights in the kitchen": no_door,
    "is the driveway gate open": lambda c, s: not c and "closed" in s,
    "open the blackout blind a crack": moved("cover.", 1, 10),
    "close the lounge curtains a little bit": moved("cover.", -25, -1),
    "lower the lounge curtains a third of the way": moved("cover.", -33, -1),
    "dim the lounge a bit": moved("light.", -100, -1),
    "half the brightness in the lounge": moved("light.", -100, -1),
    "turn the kitchen lights way down": moved("light.", -100, -1),
    "turn off all the lights but keep the worktop lights on": keeps("Worktop Lights"),
    "turn off every light except the bedside lamp": keeps("Bedside Lamp"),
    "turn off all the lights except the landing": keeps("Landing"),
    "leave the landing light on but turn off all the others": only_off("Landing"),
    "keep the landing on, the rest of the house is fine": lambda c, s: not c,
    "everything off but leave the bedside lamp on": only_off("Bedside Lamp"),
    "turn on all the lights except the box room": keeps("Box Room Light"),
    "set the lounge heating to 21.5": moved("climate.", 2.5, 2.5),
    "set the lounge heating to 15 degrees": moved("climate.", -4, -4),
    "warm up the lounge a bit": moved("climate.", 1, 1),
    "turn down the music in the kitchen": moved("media_player.", -20, -1),
    "is it cold in the kitchen": lambda c, s: not c and "20°" in s,
    ("boil some water in the kitchen", "yes"): only("Kettle", "on"),
    ("boil some water in the kitchen", "no thanks"): lambda c, s: not c,
    ("turn on the lights in the loft", "the box room"): only("Box Room Light", "on"),
    ("turn on the lights in the loft", "i mean box room"): only("Box Room Light", "on"),
    ("turn on the lights in the loft", "the box room one"): only(
        "Box Room Light", "on"
    ),
    ("turn on the lights in the loft", "turn off the landing light"): only(
        "Landing", "off"
    ),
    "will it rain tomorrow": lambda c, s: not c and "80%" in s and "tomorrow" in s,
    "will it snow at the weekend": lambda c, s: not c and "snow" in s.lower(),
}
