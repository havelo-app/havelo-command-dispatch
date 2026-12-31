from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate import ClimateEntityFeature as F
from homeassistant.components.climate import HVACMode as M

from . import Fake, setup


class T(Fake, ClimateEntity):
    _attr_hvac_modes = [M.HEAT, M.COOL, M.OFF]
    _attr_supported_features = F.TARGET_TEMPERATURE | F.TURN_ON | F.TURN_OFF

    @property
    def temperature_unit(s):
        return s.hass.config.units.temperature_unit

    def load(s):
        s._attr_hvac_mode = M(s.e["state"])
        s._attr_target_temperature = int(s.e["attrs"]["temperature"])
        s._attr_current_temperature = int(s.e["attrs"]["current_temperature"])
        s._attr_hvac_action = s.e["attrs"].get("hvac_action")

    async def async_set_temperature(s, **k):
        s._attr_target_temperature = k.get("temperature")
        s._attr_hvac_mode = k.get("hvac_mode") or s._attr_hvac_mode
        s.done()

    async def async_set_hvac_mode(s, hvac_mode):
        s._attr_hvac_mode = hvac_mode
        s.done()


async_setup_platform = setup(T, "climate")
