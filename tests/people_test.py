"""Check how it says how far away someone is.

Needs no AI. Run it inside the test home: bench.py past
"""

import sys

sys.path.insert(0, "/config")
from custom_components.havelo_command_dispatch.whereabouts import (  # noqa: E402
    say_far,
)

right = total = 0
for distance, unit, wanted in (
    (0.02, "mi", "0.1 miles from home"),
    (0.42, "mi", "0.4 miles from home"),
    (1.02, "mi", "1 mile from home"),
    (2.44, "mi", "2.4 miles from home"),
    (9.97, "mi", "10 miles from home"),
    (341.6, "mi", "342 miles from home"),
    (1.0, "km", "1 kilometer from home"),
    (12.5, "km", "12 kilometers from home"),
):
    got = say_far(distance, unit)
    total, right = total + 1, right + (got == wanted)
    print("PASS" if got == wanted else f"FAIL {got!r} is not {wanted!r}", "|", distance)
print(f"=== {right} of {total} about people")
sys.exit(right != total)
