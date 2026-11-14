"""Config flow for the trip_count integration."""

from typing import Any, Dict, Optional

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import CONF_CLEANABLE_RESET, DEFAULT_CLEANABLE_RESET, DOMAIN


class TripCountConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for trip_count."""

    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        if user_input is not None:
            # Empty title: the UI shows the integration name for single
            # entries (core-integration pattern), so the entry title is
            # not a hard-coded string in one language.
            return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return TripCountOptionsFlow()


class TripCountOptionsFlow(OptionsFlow):
    """Handle options for trip_count."""

    async def async_step_init(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> ConfigFlowResult:
        """Update the cleanable switch auto-reset option."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_CLEANABLE_RESET,
                        default=bool(
                            self.config_entry.options.get(
                                CONF_CLEANABLE_RESET,
                                self.config_entry.data.get(
                                    CONF_CLEANABLE_RESET, DEFAULT_CLEANABLE_RESET
                                ),
                            )
                        ),
                    ): selector.BooleanSelector(),
                }
            ),
        )
