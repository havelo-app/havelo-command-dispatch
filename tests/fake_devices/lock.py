from homeassistant.components.lock import LockEntity

from . import Fake, setup


class L(Fake, LockEntity):
    def load(s):
        s._attr_is_locked = s.e["state"] == "locked"


async_setup_platform = setup(L, "lock")
