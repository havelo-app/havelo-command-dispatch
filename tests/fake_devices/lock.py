from homeassistant.components.lock import LockEntity

from . import Fake, setup


class L(Fake, LockEntity):
    def load(s):
        s._attr_is_locked = s.e["state"] == "locked"
        s._attr_changed_by = s.e["attrs"].get("changed_by")


async_setup_platform = setup(L, "lock")
