# Tests

`bench.py` starts a throwaway Home Assistant in Docker with pretend devices and sends it requests. It never touches a real Home Assistant. Your AI server does the understanding, so tell it where that is:

```
python3 -m venv .venv && .venv/bin/pip install websockets
export OLLAMA_URL=http://192.168.1.10:11434

.venv/bin/python bench.py start
.venv/bin/python bench.py check
.venv/bin/python bench.py ask
.venv/bin/python bench.py stop
```

- `check` runs the home's own checks: doors, small moves, dimming, exceptions, short conversations. It takes about a minute.
- `ask` sends all of the home's requests and compares them with `expected.tsv`. `DIFF` means a device did something else or the reply says something else. `word` means only the wording changed, which is fine.
- `save` stores the replies as expected, once they have been read.
- `run` does all of these for every home, one after another, and fails if anything is wrong. Set `HOME_ASSISTANT` to `beta` or a version number to test another Home Assistant than the current one.
- `past` checks what counts as a change in a device's history, which isn't a restart or a lost connection, and which dates a question means. It needs no AI and takes seconds.
- `weather` checks weather answers against services that offer different forecasts, in °F and °C. It needs no AI and takes seconds.

An AI server usually answers one request at a time, so don't run two of these at once.

## Homes

| Home | What it is |
|---|---|
| `homes/celsius` | Small, in °C, with a gate, a lock, a car, two calendars, a day-and-night forecast and British words |
| `homes/many-sensors` | A car, phones and a watch with every sensor their integrations report, in °F and miles |
| `homes/cameras` | Cameras as UniFi Protect, Reolink, Frigate, ONVIF and Scrypted report them, one without a person sensor, in °F |
| `homes/family` | Two people and a car that come and go, to-do lists, a doorbell, doors, locks and alarms, to ask what happened |
| `homes/away` | The same questions while everyone is still out, and where they are |
| `homes/history` | A week of doors, lights, temperatures and energy to ask about, in °F |
| `homes/reasons` | Automations, a script, a scene, people and a speaker that changed things, to ask why |
| `homes/music` | Speakers that can look up music, one of them listed twice, a radio, a TV and a week of what they played |
| `homes/big-house` | Two bedrooms, rooms without a thermostat, and a TV that is listed twice, in °F |
| `homes/no-rooms` | A home where nobody has made a room yet |

A home is a folder with:

- `configuration.yaml`: the time zone and units
- `devices.json`: the devices, their rooms and their states. `platform`, `uid` and `translation_key` say which integration one is from, for rules that depend on it. A `history` lists earlier states with the hours since each began, or a day and time such as `1 07:42` for yesterday, and how often the connection was lost after that. `played` does the same with albums from `fake_devices/library.py`, and a speaker with `searches` can look them up
- `.txt` files with requests, one on each line, unless `checks.py` has them all
- `chat.txt`, if it has any: general questions, where any answer will do
- `expected.tsv` and `checks.py`, both optional. `DRAWN`, `ACTIVITY` and `MUSIC` in `checks.py` check what an app gets to draw

`bench.py start FOLDER` starts any of them, so you can keep a copy of your own home anywhere.
