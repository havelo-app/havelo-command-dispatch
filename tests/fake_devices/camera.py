from homeassistant.components.camera import Camera

from . import Fake, setup


class V(Fake, Camera):
    def __init__(s, hass, e):
        Camera.__init__(s)
        Fake.__init__(s, hass, e)

    async def async_camera_image(s, width=None, height=None):
        return b""


async_setup_platform = setup(V, "camera")
