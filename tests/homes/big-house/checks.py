"""Two bedrooms, rooms without a thermostat, and a TV that is listed twice."""


def did(speech="", **wanted):
    """Exactly these devices changed, to these states, and nothing else was said."""

    def test(changed, said):
        now = {i.split(".")[1]: new["state"] for i, (_, new) in changed.items()}
        return now == wanted and (not speech or said == speech)

    return test


def is_said(speech):
    return lambda c, s: not c and s == speech


def set_to(degrees, entity_id):
    return lambda c, s: (
        [(i, new["attributes"].get("temperature")) for i, (_, new) in c.items()]
        == [(entity_id, degrees)]
    )


def only_paused(changed, said):
    """The speakers and the TV stopped, and every light is as it was."""
    return len(changed) >= 3 and all(
        i.startswith("media_player.") and new["state"] in ("paused", "off")
        for i, (_, new) in changed.items()
    )


def leaves_tv(changed, said):
    names = {i for i in changed if i.startswith("media_player.")}
    return names == {"media_player.family_room_speaker"} and "?" not in said


def for_a_call(changed, said):
    """The study's light, back blinds and fan, and nothing in the back porch."""
    now = {i: new["state"] for i, (_, new) in changed.items()}
    return now == {
        "light.study": "on",
        "cover.study_back": "closed",
        "fan.study": "on",
    }


CHECKS = {
    "the laundry is too damp, get the dehumidifier going": did(
        "Turned on Laundry Dehumidifier.", laundry="on"
    ),
    "that dehumidifier in the workshop has been running all day, give it a rest": did(
        "Turned off Workshop Dehumidifier.", workshop="off"
    ),
    "how come the study is so warm": is_said("It's 74° in the Study."),
    "how's the air in the playroom and how warm is it in there": is_said(
        "Playroom PM2.5 is 1μg/m³. It's 65° in the Playroom."
    ),
    "close the kitchen blinds and tell me the temperature": did(
        "Closed Kitchen Blinds. It's 66° in the Kitchen.", kitchen="closed"
    ),
    "close the kitchen blinds to 0 percent": did(kitchen="closed"),
    "stop everything that's playing": only_paused,
    "pause whatever is still making noise": only_paused,
    "set the bedroom to 66 tonight, no wait, make it 64": set_to(
        64, "climate.main_bedroom"
    ),
    "who left the TV on in the family room": is_said(
        "Home Assistant doesn't keep a history of that. Family Room TV is on."
    ),
    "I've got a call in the study in two minutes, light on, back blinds closed and"
    " the fan on low": for_a_call,
    "lights off in the kitchen and stop the music in the family room but leave the TV"
    " on": leaves_tv,
}
