"""The two Ollama calls Havelo Command Dispatch needs."""

import logging
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)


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
    return answer["message"]["content"]
