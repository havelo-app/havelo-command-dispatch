"""A pretend AI server for bench.py nonsense: it writes nonsense until its model is loaded again.

GET /break/gaps or /break/stuck breaks it, and /break/once only for one answer.
GET /break/lines spreads its answers over lines, which is fine. GET /unloads says how
often it was unloaded.
"""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer

# What a working AI fills in for the one request the test makes.
WANTED = {"device": "Bedside Lamp", "do": "off", "said": "the bedside lamp"}
broken, unloads = "", 0


def filled_in(form, wanted):
    """Fill in a form, with the first choice for whatever isn't wanted."""
    if "anyOf" in form:
        fits = [
            one
            for one in form["anyOf"]
            if all(
                wanted.get(name) in box.get("enum", [wanted.get(name)])
                for name, box in one["properties"].items()
            )
        ]
        form = (fits or form["anyOf"])[0]
    if form["type"] == "object":
        return {
            name: wanted[name]
            if wanted.get(name) in box.get("enum", [wanted.get(name)])
            and name in wanted
            else filled_in(box, wanted)
            for name, box in form["properties"].items()
        }
    if form["type"] == "array":
        return [filled_in(form["items"], wanted)]
    return form.get("enum", [7 if form["type"] == "integer" else "the"])[0]


class Server(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def answer(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        global broken
        if self.path.startswith("/break/"):
            broken = self.path.rsplit("/", 1)[1]
        tags = {"models": [{"name": "pretend"}]}
        self.answer(tags if self.path == "/api/tags" else {"unloads": unloads})

    def do_POST(self):
        global broken, unloads
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/generate":
            broken, unloads = "", unloads + (asked.get("keep_alive") == 0)
            return self.answer({"done_reason": "unload"})
        form = asked.get("format")
        if form and broken == "lines":
            said = json.dumps(filled_in(form, WANTED), indent=4)
            return self.answer({"message": {"content": said}})
        if not form or broken in ("stuck", "once"):
            said = "|" * 400 if broken else "Hello!"
        elif broken:
            said = json.dumps(filled_in(form, {}), separators=(",", ":" + " " * 30))
        else:
            said = json.dumps(filled_in(form, WANTED))
        if broken == "once":
            broken = ""
        self.answer({"message": {"content": said}})


HTTPServer(("127.0.0.1", 8198), Server).serve_forever()
