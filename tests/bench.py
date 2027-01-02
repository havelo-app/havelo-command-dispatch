"""Test the add-on in a throwaway Home Assistant with pretend devices.

  start [HOME]     build a test home: a folder with configuration.yaml and
                   devices.json. The default is homes/celsius.
  ask [FILE|TEXT]  send requests and compare the replies with the home's
                   expected.tsv. Without any, every .txt file of the home.
  save [FILE|TEXT] send requests and store the replies in expected.tsv
  check            the home's checks.py, with pass or fail
  weather          weather answers for services with different forecasts, no AI
  past             what counts as a change in a device's history, and why, no AI
  nonsense         a pretend AI that writes nonsense, in a test home of its own
  stop             remove the test home
  run [HOME...]    all of the above for each home, or every one in homes/

ask, check, weather, past, nonsense and run fail if anything is wrong. A reply that only words
the same thing differently isn't.

OLLAMA_URL is the address of the AI server, http://localhost:11434 if it's not
set. It answers one request at a time, so never run two of these at once.
HOME_ASSISTANT is the version to test: stable, beta or a number.
"""

import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import websockets
from expect import level

HERE = Path(__file__).parent
ADDON = next(p.parent for p in HERE.parent.glob("custom_components/*/manifest.json"))
DOMAIN = ADDON.name
NAME = "havelo-dispatch-test"
URL = "http://127.0.0.1:8199"
OLLAMA = os.environ.get("OLLAMA_URL", "http://localhost:11434")
IMAGE = "ghcr.io/home-assistant/home-assistant:" + os.environ.get(
    "HOME_ASSISTANT", "stable"
)
MODEL = os.environ.get("OLLAMA_MODEL", "ministral-3:8b")
# The pretend AI in nonsense_ai.py, which runs inside the test home.
NONSENSE = "http://127.0.0.1:8198"
LOGIN = {"username": "t", "password": "voice-test-1"}
CHANGES = (
    *("cover", "light", "fan", "switch", "media_player", "lock", "climate"),
    *("humidifier", "vacuum", "todo"),
)
# `docker logs havelo-dispatch-test` shows what the AI answered to each request.
LOGGING = f"""
logger:
  default: warning
  logs:
    custom_components.{DOMAIN}: debug
"""
NO_AI = "The AI server isn't answering."
# Replies about the time or the weather change from day to day.
PASSING = re.compile(
    r"\d:\d\d|\b(today|tonight|tomorrow|this (morning|afternoon|evening)"
    r"|(mon|tues|wednes|thurs|fri|satur|sun)day)\b",
    re.I,
)


def post(path, body, token=None, form=False):
    data = urllib.parse.urlencode(body) if form else json.dumps(body)
    kind = "x-www-form-urlencoded" if form else "json"
    headers = {"Content-Type": f"application/{kind}"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(URL + path, data.encode(), headers)
    return json.load(urllib.request.urlopen(request, timeout=120))


def docker(*args, check=True):
    subprocess.run(["docker", *args], check=check, capture_output=not check)


def token_for(code):
    body = {"grant_type": "authorization_code", "code": code, "client_id": URL + "/"}
    return post("/auth/token", body, form=True)["access_token"]


def log_in():
    client = {"client_id": URL + "/"}
    flow = post(
        "/auth/login_flow",
        {**client, "handler": ["homeassistant", None], "redirect_uri": URL + "/"},
    )
    done = post(f"/auth/login_flow/{flow['flow_id']}", {**client, **LOGIN})
    return token_for(done["result"])


class Socket:
    def __init__(self, token):
        self.token, self.last = token, 0

    async def __aenter__(self):
        self.ws = await websockets.connect(
            URL.replace("http", "ws") + "/api/websocket", max_size=None
        )
        await self.ws.recv()
        await self.ws.send(json.dumps({"type": "auth", "access_token": self.token}))
        assert "auth_ok" in await self.ws.recv()
        return self

    async def __aexit__(self, *_):
        await self.ws.close()

    async def send(self, **message):
        self.last += 1
        mine = self.last
        await self.ws.send(json.dumps({"id": mine, **message}))
        while True:
            reply = json.loads(await asyncio.wait_for(self.ws.recv(), 150))
            if reply.get("id") == mine and reply["type"] == "result":
                assert reply["success"], reply
                return reply["result"]

    async def service(self, service, **data):
        await self.send(
            type="call_service", domain="mqtt", service=service, service_data=data
        )

    async def states(self):
        return {s["entity_id"]: s for s in await self.send(type="get_states")}

    async def ask(self, text, *replies):
        """Reset the home, send one request and return what it said and changed.

        Replies continue the same conversation.
        """
        await self.service("reset")
        before = await self.states()
        agent = next(
            i
            for i in before
            if i.startswith("conversation.") and i != "conversation.home_assistant"
        )
        began = time.time()
        answer = await self.send(
            type="conversation/process", text=text, language="en", agent_id=agent
        )
        answers = [answer]
        for reply in replies:
            answer = await self.send(
                type="conversation/process",
                text=reply,
                language="en",
                agent_id=agent,
                conversation_id=answer["conversation_id"],
            )
            answers.append(answer)
        took = time.time() - began
        await asyncio.sleep(0.4)
        after = await self.states()
        changed = {
            i: (old, after[i])
            for i, old in before.items()
            if i.split(".")[0] in CHANGES
            and level(old) != level(after[i])
            and not old["attributes"]["friendly_name"].startswith("All ")
        }
        # Apps show the devices that an answer lists, so it has to list them all.
        listed = {
            target["id"]
            for one in answers
            for found in ("success", "failed")
            for target in one["response"]["data"].get(found, ())
        }
        self.unlisted = [
            old["attributes"]["friendly_name"]
            for i, (old, _) in changed.items()
            if i not in listed
        ]
        speech = answer["response"]["speech"].get("plain") or {}
        self.extra = speech.get("extra_data") or {}
        return speech.get("speech") or "", changed, took


def home_folder():
    """Return the folder the running test home was built from."""
    ask = ("docker", "inspect", "-f", '{{index .Config.Labels "home"}}', NAME)
    return Path(
        subprocess.run(ask, check=True, capture_output=True, text=True).stdout.strip()
    )


async def start(which=HERE / "homes" / "celsius", ollama=OLLAMA, model=MODEL):
    folder = Path(which).resolve()
    docker("rm", "-f", NAME, check=False)
    label = f"home={folder}"
    docker(
        "create", "--name", NAME, "--label", label, "-p", "127.0.0.1:8199:8123", IMAGE
    )
    with tempfile.TemporaryDirectory() as made:
        added = Path(made, "custom_components")
        shutil.copytree(HERE / "fake_devices", added / "mqtt")
        shutil.copytree(ADDON, added / DOMAIN)
        for file in ("configuration.yaml", "devices.json"):
            shutil.copy(folder / file, made)
        with Path(made, "configuration.yaml").open("a") as config:
            config.write(LOGGING)
        docker("cp", "-q", f"{made}/.", f"{NAME}:/config")
    docker("start", NAME)
    if ollama == NONSENSE:
        docker("cp", "-q", str(HERE / "nonsense_ai.py"), f"{NAME}:/tmp/ai.py")
        docker("exec", "-d", NAME, "python3", "/tmp/ai.py")
    for _ in range(90):
        try:
            urllib.request.urlopen(URL + "/api/onboarding", timeout=2)
            break
        except OSError:
            time.sleep(1)
    time.sleep(2)
    client = {"client_id": URL + "/"}
    user = post(
        "/api/onboarding/users", {**client, **LOGIN, "name": "T", "language": "en"}
    )
    token = token_for(user["auth_code"])
    for step in ("core_config", "analytics"):
        post(f"/api/onboarding/{step}", {}, token)
    flows = "/api/config/config_entries/flow"
    flow = post(flows, {"handler": DOMAIN, "show_advanced_options": False}, token)
    step = post(f"{flows}/{flow['flow_id']}", {"url": ollama}, token)
    if step.get("errors"):
        sys.exit(f"The test home can't use the AI at {ollama}: {step['errors']}")
    post(f"{flows}/{flow['flow_id']}", {"model": model}, token)
    async with Socket(token) as home:
        # Home Assistant adds its own list, with the name of one of the pretend lists.
        for own in await home.send(type="config_entries/get", domain="shopping_list"):
            await home.send(
                type="config_entries/disable",
                entry_id=own["entry_id"],
                disabled_by="user",
            )
        await home.service("finish", domain=DOMAIN)
        await asyncio.sleep(3)
        exposed = await home.send(type="homeassistant/expose_entity/list")
        count = sum(
            bool(e.get("conversation")) for e in exposed["exposed_entities"].values()
        )
        # The first request also loads the model.
        await home.ask("how many fans are on")
        version = (await home.send(type="get_config"))["version"]
    print(f"Home Assistant {version}, {model}, {count} exposed devices", flush=True)


def expected(file):
    if not file.exists():
        return {}
    rows = [line.split("\t") for line in file.read_text().splitlines()]
    return {row[0]: tuple(row[1:]) for row in rows}


def facts(said, names):
    """Return what a reply says, however it words it."""
    said = said.lower().replace("\u2019", "'")
    return (
        re.findall(r"\d+(?:\.\d+)?", said),
        re.findall(r"^(?:yes|no)\b", said),
        bool(re.search(r"n't\b|\b(?:not|no|none|nothing)\b", said)),
        {name for name in names if name in said},
    )


def as_good(known, now, names):
    """Whether the same devices did the same and the reply says the same."""
    if sorted(known[1].split(", ")) != sorted(now[1].split(", ")):
        return False
    old, new = facts(known[0], names), facts(now[0], names)
    if PASSING.search(known[0]):
        return bool(now[0]) and old[1:] == new[1:]
    return old == new


async def ask(what, save):
    folder, texts = home_folder(), []
    for item in what or sorted(map(str, folder.glob("*.txt"))):
        path = Path(item)
        texts += path.read_text().splitlines() if path.is_file() else [item]
    file = folder / "expected.tsv"
    known, differ, times = expected(file), 0, []
    chat = folder / "chat.txt"
    free = chat.read_text().splitlines() if chat.exists() else []
    async with Socket(log_in()) as home:
        areas = await home.send(type="config/area_registry/list")
        names = {area["name"].lower() for area in areas} | {
            state["attributes"].get("friendly_name", "").lower()
            for state in (await home.states()).values()
        }
        names.discard("")
        for text in filter(None, texts):
            for _ in range(2):
                try:
                    said, changed, took = await home.ask(text)
                except TimeoutError:
                    said, changed, took = "(no answer)", {}, 150
                # A busy or restarting AI server says nothing about accuracy.
                if said not in ("(no answer)", NO_AI):
                    break
                print(f"     {took:4.1f}s {text} | no answer from the AI", flush=True)
            did = ", ".join(
                f"{old['attributes']['friendly_name']} {level(old)}->{level(new)}"
                for old, new in changed.values()
            )
            now = (" ".join(said.split()), did)
            times.append(took)
            mark = (
                "new "
                if text not in known
                else "same"
                if known[text] == now
                else "word"
                if (now[0] and now[0] != NO_AI and now[1] == known[text][1])
                and (text in free or as_good(known[text], now, names))
                else "DIFF"
            )
            if home.unlisted:
                mark = "DIFF"
                print(f"          changed but not listed: {home.unlisted[:4]}")
            differ += mark == "DIFF"
            print(f"{mark} {took:4.1f}s {text} | {now[0]} | {did[:200]}", flush=True)
            if mark in ("DIFF", "word"):
                print(f"          was: {known[text][0]} | {known[text][1][:200]}")
            if save:
                known[text] = now
    if save:
        rows = ["\t".join((text, *row)) for text, row in known.items()]
        file.write_text("\n".join(rows) + "\n")
    middle = sorted(times)[len(times) // 2]
    print(
        f"=== {len(times) - differ} of {len(times)} requests as expected,"
        f" typical {middle:.1f}s, {sum(times) / 60:.0f} min",
        flush=True,
    )
    return not differ


async def check():
    file = home_folder() / "checks.py"
    if not file.exists():
        sys.exit(f"{file} doesn't exist")
    spec = importlib.util.spec_from_file_location("checks", file)
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    right = 0
    async with Socket(log_in()) as home:
        for text, test in checks.CHECKS.items():
            turns = (text,) if isinstance(text, str) else text
            said, changed, _ = await home.ask(*turns)
            good = bool(test(changed, said)) and not home.unlisted
            if drawn := getattr(checks, "DRAWN", {}).get(text):
                good = good and drawn(home.extra.get("history") or [])
            if drawn := getattr(checks, "ACTIVITY", {}).get(text):
                good = good and drawn(home.extra)
            if drawn := getattr(checks, "MUSIC", {}).get(text):
                good = good and drawn(home.extra.get("music") or {})
            right += good
            print("PASS" if good else "FAIL", " / ".join(turns), "|", said, flush=True)
    print(f"=== {right} of {len(checks.CHECKS)} checks", flush=True)
    return right == len(checks.CHECKS)


def weather():
    for file in (ADDON / "weather.py", HERE / "weather_test.py"):
        docker("cp", "-q", str(file), f"{NAME}:/tmp/{file.name}")
    test = ("python3", "/tmp/weather_test.py", "/tmp/weather.py")
    return subprocess.run(["docker", "exec", NAME, *test]).returncode == 0


def past():
    good = True
    tests = ("past", "why", "to_do", "people", "music")
    for name in (f"{test}_test.py" for test in tests):
        docker("cp", "-q", str(HERE / name), f"{NAME}:/tmp/{name}")
        test = ("python3", f"/tmp/{name}")
        good &= subprocess.run(["docker", "exec", NAME, *test]).returncode == 0
    return good


async def nonsense():
    """Break a pretend AI in every way it can, and see that nothing happens."""

    def ai(path):
        code = f"import urllib.request as u; print(u.urlopen('{NONSENSE}{path}').read().decode())"
        done = ("docker", "exec", NAME, "python3", "-c", code)
        return subprocess.run(done, check=True, capture_output=True, text=True).stdout

    await start(ollama=NONSENSE, model="pretend")
    text, right = "it's too bright, kill the bedside lamp", 0
    async with Socket(log_in()) as home:
        for how in ("", "lines", "gaps", "stuck", "once", ""):
            count = json.loads(ai(f"/break/{how}"))["unloads"]
            said, changed, _ = await home.ask(text)
            await asyncio.sleep(1)
            again = json.loads(ai("/unloads"))["unloads"] - count
            names = [new["attributes"]["friendly_name"] for _, new in changed.values()]
            if how not in ("", "lines"):
                good = not names and "stopped making sense" in said and again == 1
            else:
                good = names == ["Bedside Lamp"] and not (again or home.unlisted)
            right += good
            print("PASS" if good else "FAIL", how or "working", "|", said, names, again)
    docker("rm", "-f", NAME, check=False)
    print(f"=== {right} of 6 with an AI that breaks", flush=True)
    return right == 6


async def run(homes):
    good = await nonsense()
    for number, home in enumerate(homes or sorted((HERE / "homes").iterdir())):
        print(f"\n## {Path(home).name}", flush=True)
        await start(home)
        if not number:
            good &= weather()
            good &= past()
        if Path(home, "checks.py").exists():
            good &= await check()
        if any(Path(home).glob("*.txt")):
            good &= await ask([], save=False)
    docker("rm", "-f", NAME, check=False)
    return good


if __name__ == "__main__":
    command, *rest = sys.argv[1:] or [""]
    if command == "start":
        asyncio.run(start(*rest))
    elif command in ("ask", "save"):
        sys.exit(not asyncio.run(ask(rest, command == "save")) and command == "ask")
    elif command == "check":
        sys.exit(not asyncio.run(check()))
    elif command == "weather":
        sys.exit(not weather())
    elif command == "past":
        sys.exit(not past())
    elif command == "nonsense":
        sys.exit(not asyncio.run(nonsense()))
    elif command == "run":
        sys.exit(not asyncio.run(run(rest)))
    elif command == "stop":
        docker("rm", "-f", NAME)
    else:
        sys.exit(__doc__)
