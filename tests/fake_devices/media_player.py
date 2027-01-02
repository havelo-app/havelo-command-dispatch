from homeassistant.components.media_player import (
    BrowseMedia,
    MediaPlayerEntity,
    SearchMedia,
)
from homeassistant.components.media_player import MediaPlayerEntityFeature as F

from . import Fake, setup
from .library import search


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
        for name in (
            *("media_title", "media_artist", "media_album_name", "media_series_title"),
            *("media_content_type", "media_channel", "app_name", "group_members"),
        ):
            setattr(s, f"_attr_{name}", s.e["attrs"].get(name))
        if s.e.get("searches"):
            s._attr_supported_features |= F.SEARCH_MEDIA | F.PLAY_MEDIA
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

    async def async_search_media(s, query):
        return SearchMedia(
            result=[
                BrowseMedia(
                    media_class=kind,
                    media_content_id="|".join((kind, title, artist, album)),
                    media_content_type="music",
                    title=f"{artist} - {title}" if artist else title,
                    can_play=True,
                    can_expand=False,
                )
                for kind, title, artist, album in search(query.search_query)
            ]
        )

    async def async_play_media(s, media_type, media_id, **more):
        kind, title, artist, album = media_id.split("|")
        s._attr_state, s._attr_media_title = "playing", title
        s._attr_media_artist, s._attr_media_album_name = artist, album
        s._attr_media_content_type = "music"
        s.done()


async_setup_platform = setup(P, "media_player")
