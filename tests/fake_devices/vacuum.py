from homeassistant.components.vacuum import StateVacuumEntity
from homeassistant.components.vacuum import VacuumActivity as A
from homeassistant.components.vacuum import VacuumEntityFeature as F

from . import Fake, setup


class V(Fake, StateVacuumEntity):
    def load(s):
        simple = "start_only" in s.e["attrs"]
        s._attr_supported_features = (
            F.START | F.STATE | (F(0) if simple else F.STOP | F.PAUSE | F.RETURN_HOME)
        )
        s._attr_activity = A(s.e["state"])

    @property
    def available(s):
        return True

    async def async_start(s):
        s._attr_activity = A.CLEANING
        s.done()

    async def async_stop(s, **k):
        s._attr_activity = A.IDLE
        s.done()

    async def async_return_to_base(s, **k):
        s._attr_activity = A.RETURNING
        s.done()


async_setup_platform = setup(V, "vacuum")
