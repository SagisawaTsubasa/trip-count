"""Config flow for the trip_count integration."""

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from . import _read_cleanable_reset, _read_judge_hour
from .const import CONF_CLEANABLE_RESET, CONF_TRIP_JUDGE_HOUR, DOMAIN


class TripCountConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for trip_count."""

    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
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
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update options (cleanable auto-reset + trip decision point)."""
        if user_input is not None:
            # Both schema fields travel in user_input and land as a whole,
            # so the GET defaults and the POST write-back always mirror
            # (no dead keys, no partial overwrite — ledger rule R3).
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_CLEANABLE_RESET,
                        # Same reader as the runtime: a bad stored value
                        # warns and falls back instead of throwing, so the
                        # options form is always openable to fix it (F-586).
                        default=_read_cleanable_reset(self.config_entry),
                    ): selector.BooleanSelector(),
                    vol.Required(
                        CONF_TRIP_JUDGE_HOUR,
                        default=_read_judge_hour(self.config_entry),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=23,
                            step=1,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
        )
