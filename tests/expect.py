"""How to read a device's level, and what a check can expect."""


def level(state):
    kind, now, extra = (
        state["entity_id"].split(".")[0],
        state["state"],
        state["attributes"],
    )
    if kind == "light" and now == "on":
        return f"{round((extra.get('brightness') or 0) / 2.55)}%"
    if kind == "cover":
        return f"{extra.get('current_position')}%"
    if kind == "climate":
        return f"{now} {extra.get('temperature')}"
    if kind == "humidifier":
        return f"{now} {extra.get('humidity')}"
    if kind == "fan":
        return f"{now} {extra.get('percentage')}"
    if kind == "media_player":
        muted = " muted" if extra.get("is_volume_muted") else ""
        return f"{now} {round((extra.get('volume_level') or 0) * 100)}%{muted}"
    return now


def number(state):
    last = level(state).rstrip("%").split()[-1]
    return float({"off": 0, "on": 1}.get(last, last))


def moved(kind, low, high):
    """Everything that changed is of one kind and moved by this many points."""
    return lambda changed, said: (
        bool(changed)
        and all(
            i.startswith(kind) and low <= number(new) - number(old) <= high
            for i, (old, new) in changed.items()
        )
    )


def refused(changed, said):
    return not changed and "can't" in said


def no_door(changed, said):
    return bool(changed) and not any(i.startswith("cover.") for i in changed)


def keeps(name):
    """Something changed, but not this device."""
    return lambda changed, said: (
        bool(changed)
        and not any(
            old["attributes"]["friendly_name"] == name for old, _ in changed.values()
        )
    )


def only_off(name):
    """Everything that changed went off or closed, and this device didn't change."""
    return lambda changed, said: (
        keeps(name)(changed, said)
        and all(number(new) <= number(old) for old, new in changed.values())
    )


def only(name, word):
    """Just this device changed, and it is on or off now."""
    return lambda changed, said: (
        [old["attributes"]["friendly_name"] for old, _ in changed.values()] == [name]
        and all((number(new) > 0) == (word == "on") for _, new in changed.values())
    )
