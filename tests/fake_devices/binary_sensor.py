from . import Fake, setup


class V(Fake):
    @property
    def state(s):
        return s.e["state"]


async_setup_platform = setup(V, "binary_sensor")
