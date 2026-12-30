from . import Fake, setup


class V(Fake):
    def load(s):
        s._attr_unit_of_measurement = s.e["attrs"].get("unit_of_measurement")
        if "state_class" in s.e["attrs"]:
            s._attr_capability_attributes = {"state_class": s.e["attrs"]["state_class"]}

    @property
    def state(s):
        return s.e["state"]


async_setup_platform = setup(V, "sensor")
