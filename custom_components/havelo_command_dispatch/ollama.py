"""The Ollama calls Havelo Command Dispatch needs."""

import logging
import re
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

# A model that works may spread a form over lines, but leaves no other gaps in it, and
# doesn't get stuck on a word.
INDENT = re.compile(r"\n {0,16}(?=\S)")
GAP = re.compile(r"\s{4,}")
STUCK = re.compile(r"([^\s\"]{1,20}?)(?:\s*\1){11,}")


class NonsenseError(Exception):
    """The model writes nonsense until it's loaded again.

    It happens when a graphics driver cancels some of its work, for one.
    """


async def async_models(hass: HomeAssistant, url: str) -> list[str]:
    """List the models the server has."""
    async with async_get_clientsession(hass).get(
        f"{url}/api/tags", timeout=aiohttp.ClientTimeout(total=10)
    ) as response:
        response.raise_for_status()
        return sorted(model["name"] for model in (await response.json())["models"])


async def async_chat(
    hass: HomeAssistant,
    url: str,
    model: str,
    messages: list[dict[str, str]],
    *,
    schema: dict[str, Any] | None = None,
    max_tokens: int = 260,
) -> str:
    """Send a chat and return the reply."""
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": -1,
        # One context size for every call: Ollama reloads the model when it changes.
        "options": {"num_ctx": 8192, "num_predict": max_tokens, "temperature": 0},
    }
    if schema:
        body["format"] = schema
    async with async_get_clientsession(hass).post(
        f"{url}/api/chat", json=body, timeout=aiohttp.ClientTimeout(total=90)
    ) as response:
        response.raise_for_status()
        answer = await response.json()
    _LOGGER.debug(
        "read %s tokens in %.1fs, wrote %s in %.1fs, total %.1fs",
        answer.get("prompt_eval_count"),
        answer.get("prompt_eval_duration", 0) / 1e9,
        answer.get("eval_count"),
        answer.get("eval_duration", 0) / 1e9,
        answer.get("total_duration", 0) / 1e9,
    )
    content = answer["message"]["content"]
    if STUCK.search(content) or (schema and GAP.search(INDENT.sub("", content))):
        raise NonsenseError(content[:80])
    return content


async def async_unload(hass: HomeAssistant, url: str, model: str) -> None:
    """Take the model out of memory. The next chat loads it again."""
    async with async_get_clientsession(hass).post(
        f"{url}/api/generate",
        json={"model": model, "keep_alive": 0},
        timeout=aiohttp.ClientTimeout(total=30),
    ) as response:
        response.raise_for_status()
