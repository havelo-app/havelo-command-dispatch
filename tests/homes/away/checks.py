"""Where everyone is while they are out, and what has happened since they left."""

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
    "where is everyone": is_said("Alex is at Work and Sam is 2 miles from home."),
    "where is Sam": is_said("Sam is 2 miles from home."),
    "where's Alex right now": is_said("Alex is at Work."),
    "is Sam home": is_said("No, Sam is 2 miles from home."),
    "is Sam out": is_said("Yes, Sam is 2 miles from home."),
    "how far away is Sam": is_said("Sam is 2 miles from home."),
    "where are Alex and Sam": is_said("Alex is at Work and Sam is 2 miles from home."),
    "are Alex and Sam home": is_said(
        "No, Alex is at Work and Sam is 2 miles from home."
    ),
    "did Sam get home": is_said("No, Sam is 2 miles from home."),
    "has Sam left": is_said("Yes, Sam is 2 miles from home."),
    "did Sam leave work": is_said("Yes, Sam is 2 miles from home."),
    "did Alex leave work": is_said("No, Alex is at Work."),
    "is Alex at work": is_said("Yes, Alex is at Work."),
    "is Sam at work": is_said("No, Sam is 2 miles from home."),
    "is everyone home": is_said("No, Alex is at Work and Sam is 2 miles from home."),
    "is everyone out": is_said("Yes, Alex and Sam are away."),
    "is anyone home": is_said("No, nobody is home."),
}
