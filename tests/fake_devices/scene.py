from homeassistant.components.scene import Scene

from . import Fake, setup


class S(Fake, Scene):
    async def async_activate(s, **k):
        pass


async_setup_platform = setup(S, "scene")
