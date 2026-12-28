from homeassistant.components.light import ColorMode, LightEntity

from . import Fake, setup


class L(Fake, LightEntity):
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_color_mode = ColorMode.BRIGHTNESS

    def load(s):
        s._attr_is_on = s.e["state"] == "on"
        s._attr_brightness = (
            int(s.e["attrs"].get("brightness") or 255) if s._attr_is_on else None
        )

    async def async_turn_on(s, **k):
        for x in s.each():
            x._attr_is_on = True
            x._attr_brightness = k.get("brightness") or x._attr_brightness or 255
            x.done()

    async def async_turn_off(s, **k):
        for x in s.each():
            x._attr_is_on = False
            x._attr_brightness = None
            x.done()


async_setup_platform = setup(L, "light")
