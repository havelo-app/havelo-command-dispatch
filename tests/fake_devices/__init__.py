"""Pretend devices, read from the test home's devices.json.

Named mqtt so the rules for sections of light strips see that platform. A light or
cover whose name starts with "All" is a group of its room's.
"""

import json
import pathlib
import re
import time
from datetime import timedelta

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.discovery import async_load_platform
from homeassistant.helpers.entity import Entity
from homeassistant.util import dt as dt_util

from .library import played

DOMS = [
    "lock",
    "light",
    "cover",
    "fan",
    "switch",
    "climate",
    "media_player",
    "sensor",
    "binary_sensor",
    "humidifier",
    "vacuum",
    "scene",
    "todo",
    "weather",
    "calendar",
    "camera",
]


def past(e):
    """Return each earlier state, when it began, its attributes and lost connections.

    That is the hours since then, or the days and the time of day: "1 07:42".
    """
    for state, when, *more in e.get("history", ()):
        if (then := moment(when)) < time.time() - 60:
            yield (
                state,
                then,
                next((m for m in more if isinstance(m, dict)), {}),
                sum(m for m in more if isinstance(m, int)),
                next((m for m in more if isinstance(m, str)), None),
            )


def moment(when):
    if not isinstance(when, str):
        return time.time() - when * 3600
    ago, clock = when.split()
    date = dt_util.now().date() - timedelta(days=int(ago))
    hour, minute = map(int, clock.split(":"))
    at = dt_util.start_of_local_day(date) + timedelta(hours=hour, minutes=minute)
    return at.timestamp()


def cause(hass, name):
    """Return the context with this name: {"id": name, "after": another, "user": ...}."""
    fake = hass.data["fake"]
    if not name or name in fake["contexts"]:
        return fake["contexts"].get(name)
    about = fake["causes"].get(name, {})
    after = cause(hass, about.get("after"))
    fake["contexts"][name] = Context(about.get("user"), after and after.id)
    return fake["contexts"][name]


def import_totals(hass, e):
    """Store the total of each hour, as Home Assistant does for the Energy dashboard."""
    from homeassistant.components.recorder.models import StatisticMeanType
    from homeassistant.components.recorder.statistics import async_import_statistics

    rows = [(then, float(state)) for state, then, *_ in past(e)]
    hour = int(rows[0][0] // 3600)
    stats, last = [], int(time.time() // 3600)
    while hour < last:
        value = [value for then, value in rows if then < (hour + 1) * 3600][-1]
        # From zero now, where its own statistics begin.
        stats.append(
            {
                "start": dt_util.utc_from_timestamp(hour * 3600),
                "state": value,
                "sum": value - float(e["state"]),
            }
        )
        hour += 1
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": None,
            "source": "recorder",
            "statistic_id": e["id"],
            "unit_class": "energy",
            "unit_of_measurement": e["attrs"]["unit_of_measurement"],
        },
        stats,
    )


def is_seg(e):
    return e["seg"]


async def async_setup(hass, config):
    d = json.loads(
        await hass.async_add_executor_job(
            pathlib.Path("/config/devices.json").read_text
        )
    )
    looked_at = (
        *("person", "alarm_control_panel", "assist_satellite", "device_tracker"),
    )
    people = [e for e in d if e["domain"] in looked_at]
    causes = {e["id"]: e for e in d if e["domain"] == "context"}
    events = [e for e in d if e["domain"] == "event"]
    d = [e for e in d if e["domain"] in DOMS]
    for e in d:
        if "played" in e:
            e["history"] = [*played(e["played"]), *e.get("history", ())]
    hass.data["fake"] = {"all": d, "ents": {}, "causes": causes, "contexts": {}}
    par = {}
    for e in d:
        e.setdefault("uid", "x-" + e["id"])
    for e in d:
        m = re.match(r"(.*) Segment (\d+)$", e["name"])
        if is_seg(e) and m:
            p = m[1]
            k = "gv2mqtt-" + re.sub(r"\W", "", p)
            par.setdefault(p, k)
            e["uid"] = f"{k}-{int(m[2])}"
    have = set()
    for e in d:
        if e["name"] in par and e["domain"] == "light" and e["name"] not in have:
            e["uid"] = par[e["name"]]
            have.add(e["name"])
    hass.data["fake"]["orphans"] = [p for p in par if p not in have]
    for p in hass.data["fake"]["orphans"]:
        d.append(
            {
                "id": "light." + re.sub(r"\W+", "_", p.lower()) + "_whole",
                "domain": "light",
                "name": p + " (whole, not exposed)",
                "area": None,
                "state": "off",
                "attrs": {},
                "seg": False,
                "uid": par[p],
                "hide": True,
            }
        )
    for dom in DOMS:
        hass.async_create_task(async_load_platform(hass, dom, "mqtt", {}, config))

    async def add_people(people):
        """Store people, trackers, alarm panels and speakers, only ever looked at."""
        users = await hass.auth.async_get_users()
        for e in people:
            about = {"friendly_name": e["name"], **e["attrs"]}
            if e.get("asks"):
                about["user_id"] = next(u.id for u in users if u.is_owner)
            for state, then, *_, by in past(e):
                hass.states.async_set(
                    e["id"], state, about, timestamp=then, context=cause(hass, by)
                )
            hass.states.async_set(e["id"], e["state"], about)
            async_expose_entity(hass, "conversation", e["id"], not e.get("hide"))

    async def finish(call):
        await add_people(people)
        for e in events:
            hass.bus.async_fire(
                e["type"],
                e.get("data", {}),
                context=cause(hass, e.get("by")),
                time_fired=moment(e["when"]) if "when" in e else None,
            )
        A = ar.async_get(hass)
        R = er.async_get(hass)
        for e in d:
            if e["area"]:
                R.async_update_entity(
                    e["id"], area_id=A.async_get_or_create(e["area"]).id
                )
            async_expose_entity(hass, "conversation", e["id"], not e.get("hide"))
        # Home Assistant looks for its oldest state before these were there.
        from homeassistant.helpers.recorder import get_instance

        began = [then for e in (*d, *people) for _, then, *_ in past(e)]
        if began:
            get_instance(hass).states_manager._oldest_ts = min(began)
        for e in d:
            if "state_class" in e["attrs"] and e.get("history"):
                import_totals(hass, e)
        # Sensors that share a name up to "Temperature" or "Humidity" are one device,
        # and so is everything with the same "device".
        from homeassistant.helpers import device_registry as dr

        entry = hass.config_entries.async_entries(call.data["domain"])
        if entry:
            DR = dr.async_get(hass)
            for e in d:
                m = re.match(r"(.*) (Temperature|Humidity)$", e["name"])
                thing = e.get("device") or (m and e["domain"] == "sensor" and m[1])
                if thing:
                    R.async_update_entity(
                        e["id"],
                        device_id=DR.async_get_or_create(
                            config_entry_id=entry[0].entry_id,
                            identifiers={("fake", thing + str(e["area"]))},
                            name=thing,
                        ).id,
                    )

        # Some rules go by the integration, and what it calls its sensors.
        for e in d:
            if "platform" in e:
                R._async_update_entity(
                    e["id"],
                    platform=e["platform"],
                    translation_key=e.get("translation_key"),
                )

    async def reset(call):
        for x in hass.data["fake"]["ents"].values():
            x.load()
            x.async_write_ha_state()

    hass.services.async_register("mqtt", "finish", finish)
    hass.services.async_register("mqtt", "reset", reset)
    return True


class Fake(Entity):
    _attr_should_poll = False

    def __init__(s, hass, e):
        s.e = e
        s._attr_unique_id = e["uid"]
        s._attr_name = e["name"]
        s.entity_id = e["id"]
        s._attr_device_class = e["attrs"].get("device_class")
        hass.data["fake"]["ents"][e["id"]] = s
        s.load()
        s.grp = e["name"].startswith("All ") and e["domain"] in ("light", "cover")
        if s.grp:
            s._attr_extra_state_attributes = {
                "entity_id": [
                    x["id"]
                    for x in hass.data["fake"]["all"]
                    if x["domain"] == e["domain"]
                    and x["area"] == e["area"]
                    and not x["name"].startswith("All ")
                    and not x["seg"]
                ]
            }

    async def async_added_to_hass(s):
        """Store a past."""
        for state, then, about, lost, by in past(s.e):
            for one in (state, *("unavailable", state) * lost):
                s.hass.states.async_set(
                    s.entity_id, one, about, timestamp=then, context=cause(s.hass, by)
                )
                then += 60

    @property
    def available(s):
        return s.e["state"] != "unavailable"

    def load(s):
        pass

    def each(s):
        return (
            [
                s.hass.data["fake"]["ents"][i]
                for i in s._attr_extra_state_attributes["entity_id"]
            ]
            + [s]
            if s.grp
            else [s]
        )

    def done(s):
        s.async_write_ha_state()


def setup(cls, dom):
    async def f(hass, config, add, info=None):
        add([cls(hass, e) for e in hass.data["fake"]["all"] if e["domain"] == dom])

    return f
