from homeassistant.components.humidifier import HumidifierEntity

from . import Fake, setup


class H(Fake, HumidifierEntity):
    def load(s):
        s._attr_is_on = s.e["state"] == "on"
        s._attr_target_humidity = int(s.e["attrs"].get("humidity") or 0)

    async def async_turn_on(s, **k):
        s._attr_is_on = True
        s.done()

    async def async_turn_off(s, **k):
        s._attr_is_on = False
        s.done()

    async def async_set_humidity(s, humidity):
        s._attr_target_humidity = humidity
        s.done()


async_setup_platform = setup(H, "humidifier")
