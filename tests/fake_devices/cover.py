from homeassistant.components.cover import CoverEntity
from homeassistant.components.cover import CoverEntityFeature as F

from . import Fake, setup


class C(Fake, CoverEntity):
    _attr_supported_features = F.OPEN | F.CLOSE | F.SET_POSITION

    def load(s):
        s.pos(
            int(
                s.e["attrs"].get("current_position")
                or (100 if s.e["state"] == "open" else 0)
            )
        )

    def pos(s, p):
        s._attr_current_cover_position = p
        s._attr_is_closed = p == 0

    async def go(s, p):
        for x in s.each():
            x.pos(p)
            x.done()

    async def async_open_cover(s, **k):
        await s.go(100)

    async def async_close_cover(s, **k):
        await s.go(0)

    async def async_set_cover_position(s, **k):
        await s.go(k["position"])


async_setup_platform = setup(C, "cover")
