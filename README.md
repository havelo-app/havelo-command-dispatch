<h1 align="center">
  Havelo Command Dispatch<br>
  <img src="docs/images/logo.svg" height="120" alt="">
</h1>

<p align="center">Plain-language control for Home Assistant, with an AI on your own network.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/chat-dark.png">
    <img src="docs/images/chat-light.png" width="480" alt="A chat: dimming the living room for a movie, then setting the thermostat after it asks which one">
  </picture>
</p>

## Devices

Lights, shades, fans, switches, thermostats, humidifiers, TVs, speakers, vacuums, scenes and lists.

It also answers questions about them, any sensor you expose, your cameras, your calendars and the weather. It can tell you if a door is open, but never moves doors, gates or locks. It reads calendars, but doesn't add or change events.

## Install

You need Home Assistant 2026.12 or later, and a computer on the same network with Docker, 6.5 GB of free memory and 6 GB of disk space. It understands English only.

1. On that computer, download [`compose.yaml`](server/compose.yaml), which works on any computer, or [`compose.intel.yaml`](server/compose.intel.yaml) for Intel graphics and an Intel NPU. Then start the AI:

   ```sh
   docker compose -f compose.yaml up -d
   docker exec voice-ollama ollama pull ministral-3:8b
   ```

   If you already run [Ollama](https://ollama.com), you only need `ollama pull ministral-3:8b`. For other graphics cards, see [Ollama's Docker guide](https://docs.ollama.com/docker).

2. Install **Havelo Command Dispatch** from the Marketplace, then restart Home Assistant if it asks.

   [![Open this repository in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=havelo-app&repository=havelo-command-dispatch&category=integration)

   Or add `https://github.com/havelo-app/havelo-command-dispatch` in **Settings → Marketplace → Add from link**. Home Assistant may ask you to connect GitHub.

3. In **Settings → Devices & services**, add **Havelo Command Dispatch**. Enter the AI's address, such as `http://192.168.1.10:11434`, and choose the model.
4. In **Settings → Voice assistants**, add an assistant in English. Choose **Havelo Command Dispatch** as its conversation agent and turn off **Prefer handling commands locally**.

Rooms, devices, names and units come from Home Assistant. New devices work once they're exposed to Assist.

## Commands

Say or type it your own way. These are examples, not fixed phrases.

| Request | Result |
| --- | --- |
| **Movie time, take the living room down to about 20 percent** | Dims the living room lights to 20% |
| **It's freezing in the bedroom, bump it up a couple degrees** | Raises the bedroom thermostat by 2° |
| **Turn off the lamp in the bedroom but leave the ceiling light on** | Turns off only the lamp |
| **I'm heading to bed, turn off the living room lights and close the shades** | Does both |
| **We're out of eggs and coffee, put them on the shopping list** | Adds the ones that aren't on it yet |
| **I bought the eggs** | Checks them off, and says how much is left |
| **I called the plumber** | Checks that off, whichever list it's on |
| **What do I need to do this week** | Says what's overdue and what's due, from all your to-do lists |
| **Did I leave the back door open** | Says whether it's open |
| **How much charge does the car have** | Reads the car's battery sensor |
| **Is the car home** | Reads the car's tracker, if it's exposed to Assist |
| **Where is everyone** | Says who is home or at work, and how far away the others are |
| **Who was home last night** | Says who, and from when until when |
| **When did the smoke detector last go off** | Says when, and for how long |
| **How long was the garage open yesterday** | Adds up the times it was open |
| **How often did the front door open this past week** | Counts them, and says which day had the most |
| **How cold did the nursery get last night** | Says the lowest temperature, and when |
| **Was the nursery warmer than the bedroom last night** | Says yes or no, by how much, and how warm each one was |
| **How much energy did the dryer use this week** | Adds it up, and says if one day stands out |
| **Was anyone in the backyard today** | Says how often the camera saw someone, and when |
| **What happened while we were out** | Says who came by, what was open and if an alarm went off |
| **Why is the hallway light on** | Names the automation, scene or person, and what set it off |
| **Why didn't the porch light come on** | Says which automation should have, and what stopped it |
| **Play Saltwater in the den** | Plays it, or asks which one if several songs have that name |
| **What's playing** | Says which song, and where |
| **What did we listen to last night** | Says how many songs, where, and who played the most |
| **Show me the backyard** | Shows the camera, in Havelo |
| **Am I free tomorrow afternoon** | Lists what's on your calendars then |
| **Set the thermostat to 72** | Asks which one, if there are several |

## How it works

It tries Home Assistant's own commands first and skips any that don't fit what you said. That's why **Prefer handling commands locally** should be off. For anything else, the AI works out what you meant, and the integration checks that against your words before doing it.

Nothing leaves your network.

## Voice

The compose files also start speech recognition and a voice. Add each one in **Settings → Devices & services → Add integration → Wyoming Protocol**, then choose them in your assistant.

| Service | Port |
| --- | --- |
| Speech recognition | 10300 |
| Voice | 10200 |

The host is the address of the computer that runs them. If you only type, or already have these, remove them from the compose file.

## Settings

These are in Home Assistant.

| Setting | Effect |
| --- | --- |
| Exposed to Assist | Lets it control a device and answer questions about it |
| Aliases | Other names for a device or room |
| Area temperature sensor | The one it reads when a room has several, chosen in **Settings → Areas** |

Home Assistant doesn't expose calendars, cameras, people, weather services and many sensors by default. Expose the ones you want to ask about.

For a camera, expose its person, vehicle and animal sensors too. Cameras from UniFi Protect, Reolink, Frigate and ONVIF have these if they can tell people, vehicles or animals apart.

To choose music, a speaker needs an integration that can search for it, such as Music Assistant or Sonos.

“What happened” covers the doors, windows, locks, cameras, alarms and people you expose. “While we were out” is the last time nobody was home, or every time on the day you name, as in “while we were out on Sunday”. It goes by the people in Home Assistant, so it doesn't know about guests.

“Why” covers the devices you expose, and names an automation even if you don't expose it. A wall switch or a device's own app leaves no record in Home Assistant, so it says when it can't tell. It knows what stopped an automation for its last 5 runs, which is what Home Assistant keeps.

Questions about the past go back as far as Home Assistant's history, which is 10 days unless you change it. Energy, gas and water go back further, because Home Assistant keeps those totals.

Other assistants can still move a door that's exposed. To prevent that, don't expose it.

## Speed

Most requests take about 4 seconds on a Core Ultra 7 255H with Arc 140T graphics. Several in one sentence take 10 to 25.

A processor alone is slower, and hasn't been timed.

## Accuracy

About 4 in 5 requests were right on everyday phrasing it had never seen. Some misses change the wrong device, so listen to the reply.

When it can't tell which room or device you mean, it asks. Answer with the name.

It can't choose shows, send messages, wait for something to happen, or pick part of a group, such as half of the lights.

## Development

See [tests/README.md](tests/README.md).

## License

Proprietary, free to run and change for your own household or organization. See the [license](LICENSE.md).

The microphone in the logo is from Material Design Icons, under Apache 2.0.
