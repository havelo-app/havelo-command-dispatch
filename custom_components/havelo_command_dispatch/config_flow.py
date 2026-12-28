"""Config flow for Havelo Command Dispatch."""

from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import CONF_MODEL, CONF_URL, DOMAIN
from .ollama import async_models


class CommandDispatchConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the Ollama address, then the model."""

    VERSION = 1

    def __init__(self) -> None:
        """Start empty."""
        self._url = ""
        self._models: list[str] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._url = user_input[CONF_URL].strip().rstrip("/")
            try:
                self._models = await async_models(self.hass, self._url)
            except aiohttp.ClientError, TimeoutError, KeyError, ValueError:
                errors["base"] = "cannot_connect"
            else:
                if self._models:
                    return await self.async_step_model()
                errors["base"] = "no_models"
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_URL): TextSelector(
                            TextSelectorConfig(type=TextSelectorType.URL)
                        )
                    }
                ),
                user_input,
            ),
            errors=errors,
        )

    async def async_step_model(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the model."""
        if user_input is not None:
            return self.async_create_entry(
                title="Havelo Command Dispatch",
                data={CONF_URL: self._url, **user_input},
            )
        return self.async_show_form(
            step_id="model",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_MODEL): SelectSelector(
                        SelectSelectorConfig(
                            options=self._models, mode=SelectSelectorMode.DROPDOWN
                        )
                    )
                }
            ),
        )
