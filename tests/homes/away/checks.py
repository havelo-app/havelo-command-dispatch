"""What has happened since everyone left, while they are still out."""

SO_FAR = (
    "The back door is still open. Someone came to the front door 3 times, and the garage"
    " door opened twice."
)


def is_said(speech):
    return lambda c, s: not c and s == speech


CHECKS = {
    "what happened while we were out": is_said(SO_FAR),
    "what's happened since we left": is_said(SO_FAR),
    # Nobody here is linked to who asks, so it's the time that nobody was home.
    "did I miss anything while I was at work": is_said(SO_FAR),
}
