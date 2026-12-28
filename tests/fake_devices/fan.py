from homeassistant.components.fan import FanEntity
from homeassistant.components.fan import FanEntityFeature as F

from . import Fake, setup


class X(Fake, FanEntity):
    _attr_supported_features = F.SET_SPEED | F.TURN_ON | F.TURN_OFF

    def load(s):
        s._attr_percentage = (
            int(s.e["attrs"].get("percentage") or 0) if s.e["state"] == "on" else 0
        )

    async def async_set_percentage(s, percentage):
        s._attr_percentage = percentage
        s.done()

    async def async_turn_on(s, percentage=None, preset_mode=None, **k):
        s._attr_percentage = percentage or 100
        s.done()

    async def async_turn_off(s, **k):
        s._attr_percentage = 0
        s.done()


async_setup_platform = setup(X, "fan")
