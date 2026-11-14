"""Config flow for the trip_count integration."""

from typing import Any, Dict, List, Optional

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AWAY_STATES,
    CONF_BOUNDARY_HOUR,
    CONF_CLEANABLE_RESET,
    CONF_DAYS,
    CONF_ENTITY_ID,
    CONF_YEAR,
    DEFAULT_AWAY_STATES,
    DEFAULT_BOUNDARY_HOUR,
    DEFAULT_CLEANABLE_RESET,
    DOMAIN,
)


def _split_states(value: str) -> List[str]:
    """Split a comma separated list of away states."""
    return [item.strip() for item in value.split(",") if item.strip()]


def _option(entry: ConfigEntry, key: str, fallback: Any) -> Any:
    """Return an option value or fall back to the entry data."""
    return entry.options.get(key, entry.data.get(key, fallback))


def _entity_selector() -> selector.EntitySelector:
    """Build the selector for the monitored entity."""
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain=["sensor", "binary_sensor"])
    )


def _boundary_selector() -> selector.SelectSelector:
    """Build the selector for the day boundary hour."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[str(hour) for hour in range(24)],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


class TripCountConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for trip_count."""

    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: Dict[str, str] = {}
        if user_input is not None:
            if self._async_current_entries():
                return self.async_abort(reason="already_configured")
            away_states = _split_states(user_input[CONF_AWAY_STATES])
            if not away_states:
                errors[CONF_AWAY_STATES] = "empty_away_states"
            else:
                user_input[CONF_AWAY_STATES] = away_states
                user_input[CONF_BOUNDARY_HOUR] = int(user_input[CONF_BOUNDARY_HOUR])
                return self.async_create_entry(title="出差天数统计", data=user_input)

        schema = vol.Schema(
            {
                vol.Required(CONF_ENTITY_ID): _entity_selector(),
                vol.Required(
                    CONF_AWAY_STATES, default=", ".join(DEFAULT_AWAY_STATES)
                ): selector.TextSelector(),
                vol.Required(
                    CONF_BOUNDARY_HOUR, default=str(DEFAULT_BOUNDARY_HOUR)
                ): _boundary_selector(),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return TripCountOptionsFlow(config_entry)


class TripCountOptionsFlow(OptionsFlow):
    """Handle options for trip_count."""

    async def async_step_init(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> ConfigFlowResult:
        """Show the options menu."""
        return self.async_show_menu(step_id="init", menu_options=["config", "correct"])

    async def async_step_config(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> ConfigFlowResult:
        """Update the monitored entity and the counting rules."""
        entry = self.config_entry
        errors: Dict[str, str] = {}
        if user_input is not None:
            away_states = _split_states(user_input[CONF_AWAY_STATES])
            if not away_states:
                errors[CONF_AWAY_STATES] = "empty_away_states"
            else:
                user_input[CONF_AWAY_STATES] = away_states
                user_input[CONF_BOUNDARY_HOUR] = int(user_input[CONF_BOUNDARY_HOUR])
                return self.async_create_entry(data=user_input)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ENTITY_ID, default=_option(entry, CONF_ENTITY_ID, "")
                ): _entity_selector(),
                vol.Required(
                    CONF_AWAY_STATES,
                    default=", ".join(
                        _option(entry, CONF_AWAY_STATES, DEFAULT_AWAY_STATES)
                    ),
                ): selector.TextSelector(),
                vol.Required(
                    CONF_BOUNDARY_HOUR,
                    default=str(
                        _option(entry, CONF_BOUNDARY_HOUR, DEFAULT_BOUNDARY_HOUR)
                    ),
                ): _boundary_selector(),
                vol.Optional(
                    CONF_CLEANABLE_RESET,
                    default=bool(
                        _option(entry, CONF_CLEANABLE_RESET, DEFAULT_CLEANABLE_RESET)
                    ),
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="config", data_schema=schema, errors=errors)

    async def async_step_correct(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> ConfigFlowResult:
        """Correct the recorded day counts for a year."""
        manager = self.hass.data[DOMAIN][self.config_entry.entry_id]
        if user_input is not None:
            await manager.async_correct_year(
                int(user_input[CONF_YEAR]), int(user_input[CONF_DAYS])
            )
            return self.async_create_entry(data=dict(self.config_entry.options))

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_YEAR, default=manager.current_year
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=2020, max=2100, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(CONF_DAYS, default=0): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=366, mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )
        return self.async_show_form(step_id="correct", data_schema=schema)
