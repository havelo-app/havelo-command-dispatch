from homeassistant.components.switch import SwitchEntity

from . import Fake, setup


class S(Fake, SwitchEntity):
    def load(s):
        s._attr_is_on = None if s.e["state"] == "unknown" else s.e["state"] == "on"

    async def async_turn_on(s, **k):
        s._attr_is_on = True
        s.done()

    async def async_turn_off(s, **k):
        s._attr_is_on = False
        s.done()


async_setup_platform = setup(S, "switch")
