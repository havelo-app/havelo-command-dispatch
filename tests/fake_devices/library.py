"""Made-up music for speakers that can look it up, and for what played before."""

ALBUMS = {
    "Paper Lanterns": (
        "The Halvorsens",
        "Paper Lanterns|Saltwater|Porch Steps|Kettle On|Two Left Gloves"
        "|Small Hours Radio|Borrowed Coat|Tin Roof|Salt Jar|Leave the Light",
    ),
    "Night Bus": (
        "Tamsin Reyes",
        "Night Bus|Last Stop Market|Window Fog|Exact Change|Route Nine|Yellow Pole"
        "|Almost Home|Standing Room|Terminal",
    ),
    "Glasshouse": (
        "Juno Vale",
        "Glasshouse|Watering Day|Fern|Soft Rain Indoors|North Light|Repotted|Moss"
        "|Long Stems|Trellis|Late Frost",
    ),
    "Slow Harbour": (
        "Ines Marlow",
        "Slow Harbour|Ferry Bell|Low Tide Letters|Rope and Tar|Grey Gulls"
        "|The Other Pier|Anchor Light|Fog Signal",
    ),
    "Low Sun": (
        "Field Notes",
        "Low Sun|Dry Grass|Fence Line|Barn Swallows|Dust Road|Hay|Long Shadows"
        "|Cicadas|Gate Left Open|Saltwater",
    ),
    "Neon Orchard": (
        "Ines Marlow",
        "Neon Orchard|Plastic Peaches|Vending Light|Sugar Static|Pink Ladder|Afterglow"
        "|Battery Moon|Fruit Machine|Stand by Me (Remastered)|Juice",
    ),
}
LISTS = {
    "Saltwater Radio": "playlist",
    "Jazz for Dinner": "playlist",
    "Sunday Cleaning": "playlist",
    "Harbor FM": "radio",
}
# What a real server finds for a kind of music.
LIKE = {"jazz": "Jazz for Dinner", "cooking": "Jazz for Dinner"}


def everything():
    """Return what is there: its kind, title, artist and album."""
    for album, (artist, songs) in ALBUMS.items():
        yield "artist", artist, "", ""
        yield "album", album, artist, album
        for song in songs.split("|"):
            yield "track", song, artist, album
    for name, kind in LISTS.items():
        yield kind, name, "", ""


def search(query):
    """Find what has every word, as "Artist - Title" or in any order."""
    said = set(query.lower().replace(" - ", " ").split())
    if more := LIKE.get(query.lower()):
        said = set(more.lower().split())
    found = []
    for kind, title, artist, album in everything():
        if said <= set(f"{title} {artist}".lower().split()) and (
            kind,
            title,
            artist,
        ) not in [one[:3] for one in found]:
            found.append((kind, title, artist, album))
    return found


def played(runs):
    """Turn [["1 18:10", "Night Bus", 9]] into each song, and the pause after them."""
    for when, album, count, *more in runs:
        artist, songs = ALBUMS[album]
        day, clock = when.split()
        hour, minute = map(int, clock.split(":"))
        at = (hour * 60 + minute) * 60
        about = more[0] if more else {}
        for number, song in enumerate(songs.split("|")[:count]):
            yield [
                "playing",
                f"{day} {at // 3600:02}:{at % 3600 // 60:02}",
                {
                    "media_content_type": "music",
                    "media_title": song,
                    "media_artist": artist,
                    "media_album_name": album,
                    **about,
                },
            ]
            at += 180 + 60 * (number % 3)
        yield ["paused", f"{day} {at // 3600:02}:{at % 3600 // 60:02}", dict(about)]
