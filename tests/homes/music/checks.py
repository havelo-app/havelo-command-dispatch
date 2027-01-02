"""What plays, what played before, and choosing something to play."""

import re

DEN, PATIO, SUNROOM = (
    f"media_player.{room}_speaker" for room in ("den", "patio", "sunroom")
)


def says(form):
    """Nothing started or stopped, and the reply is this."""
    return lambda c, s: not c and re.fullmatch(form, s)


def starts(room, form):
    """Only the speaker in this room started."""
    return lambda c, s: (
        {(new["attributes"]["friendly_name"], new["state"]) for _, new in c.values()}
        == {(f"{room} Speaker", "playing")}
        and re.fullmatch(form, s)
    )


def stops(*rooms):
    return lambda c, s: (
        {new["attributes"]["friendly_name"] for _, new in c.values()}
        == {f"{room} Speaker" for room in rooms}
        and all(new["state"] != "playing" for _, new in c.values())
    )


CHECKS = {
    "what's playing": says(
        r"Night Bus in the Den and Low Sun on the Patio\. The Sunroom is paused\."
    ),
    "what song is this in the den": says(r"Night Bus by Tamsin Reyes, in the Den\."),
    "who is this by on the patio": says(r"Low Sun by Field Notes, on the Patio\."),
    "what were the kids watching last night": says(
        r"Tidewater and Streamly on Living Room TV\."
    ),
    "did the radio play yesterday": says(r"Yes, Harbor FM in the Kitchen\."),
    "what was playing around 7 last night": says(
        r"Window Fog by Tamsin Reyes, in the Den\."
    ),
    "put on Slow Harbour in the den": says(
        r"Playing Slow Harbour by Ines Marlow in the Den\."
    ),
    "who sings the song on the patio": says(r".*Field Notes.*"),
    "what was playing in the den at 8 last night": says(r"Fern by Juno Vale\."),
    "what did we listen to last night": says(
        r"57 songs in the Den and on the Patio\. Ines Marlow played the most\."
    ),
    "which songs played on the patio last night": says(r"20 songs on the Patio\..*"),
    "when did we last play Paper Lanterns": says(r".*6:\d\d PM in the Den\."),
    "did anyone watch Tidewater last night": says(r"Yes.*Living Room TV.*"),
    "what was on the radio yesterday morning": says(r".*Harbor FM.*"),
    "what was playing in the den at 3 yesterday afternoon": says(
        r"Nothing was playing in the Den at 3:00 PM\."
    ),
    "which artist did we play the most this week": says(
        r"Ines Marlow, with 18 songs\..*"
    ),
    "did we play any Taylor Swift last night": says(r"I don't see that last night\."),
    "play Ferry Bell in the sunroom": starts(
        "Sunroom", r"Playing Ferry Bell by Ines Marlow in the Sunroom\."
    ),
    "put on some jazz in the sunroom": starts(
        "Sunroom", r"Playing Jazz for Dinner in the Sunroom\."
    ),
    "play Saltwater in the sunroom": says(r"Which one: .*"),
    ("play Saltwater in the sunroom", "the one by Field Notes"): starts(
        "Sunroom", r"Playing Saltwater by Field Notes in the Sunroom\."
    ),
    "play some jazz": says(r"Where: Den, Patio or Sunroom\?"),
    ("play some jazz", "sunroom"): starts(
        "Sunroom", r"Playing Jazz for Dinner in the Sunroom\."
    ),
    "play Moonlight Sonata in the sunroom": says(r"I didn't find .*"),
    "play the sunroom speaker": starts("Sunroom", r".*"),
    "pause the music in the den": stops("Den"),
    "turn off the music everywhere": stops("Den", "Patio"),
}


def has(*players):
    return lambda music: music.get("playing") == list(players)


MUSIC = {
    "what's playing": has(DEN, PATIO, SUNROOM),
    "what was playing in the den at 8 last night": lambda music: (
        music["chosen"]["entity_id"] == DEN
        and [row["place"] for row in music["rows"]] == ["in the Den"]
    ),
    "what did we listen to last night": lambda music: (
        [(row["name"], row["place"], len(row["songs"])) for row in music["rows"]]
        == [("Den", "in the Den", 37), ("Patio", "on the Patio", 20)]
    ),
    "which artist did we play the most this week": lambda music: (
        music["albums"][0]["count"] >= 10
    ),
    "play Ferry Bell in the sunroom": has(SUNROOM),
    "play Saltwater in the sunroom": lambda music: (
        music["asks"] == "Which one?"
        and {one.get("artist") for one in music["choices"]}
        >= {"The Halvorsens", "Field Notes"}
    ),
    "play some jazz": lambda music: music == {"asks": "Where?"},
}
