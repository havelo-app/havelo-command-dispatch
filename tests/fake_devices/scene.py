from homeassistant.components.scene import Scene

from . import Fake, setup


class S(Fake, Scene):
    def load(s):
        if s.e["state"] != "unknown":
            s._BaseScene__last_activated = s.e["state"]

    async def async_activate(s, **k):
        pass


async_setup_platform = setup(S, "scene")
