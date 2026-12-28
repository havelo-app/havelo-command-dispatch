from homeassistant.components.media_player import MediaPlayerEntity
from homeassistant.components.media_player import MediaPlayerEntityFeature as F

from . import Fake, setup


class P(Fake, MediaPlayerEntity):
    _attr_supported_features = (
        F.TURN_ON
        | F.TURN_OFF
        | F.VOLUME_SET
        | F.VOLUME_MUTE
        | F.PAUSE
        | F.PLAY
        | F.NEXT_TRACK
        | F.PREVIOUS_TRACK
    )

    def load(s):
        s._attr_state = s.e["state"]
        s._attr_media_title = s.e["attrs"].get("media_title")
        volume = s.e["attrs"].get("volume_level")
        if volume is None and s._attr_state == "playing":
            volume = 0.4
        s._attr_volume_level = None if volume is None else float(volume)
        s._attr_is_volume_muted = False

    async def async_turn_on(s):
        s._attr_state = "on"
        s.done()

    async def async_turn_off(s):
        s._attr_state = "off"
        s.done()

    async def async_media_pause(s):
        s._attr_state = "paused"
        s.done()

    async def async_media_play(s):
        s._attr_state = "playing"
        s.done()

    async def async_media_next_track(s):
        s._attr_media_title = "Next song"
        s.done()

    async def async_media_previous_track(s):
        s._attr_media_title = "Previous song"
        s.done()

    async def async_set_volume_level(s, volume):
        s._attr_volume_level = volume
        s.done()

    async def async_mute_volume(s, mute):
        s._attr_is_volume_muted = mute
        s.done()


async_setup_platform = setup(P, "media_player")
