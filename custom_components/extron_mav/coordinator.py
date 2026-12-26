"""Data update coordinator for Extron MAV."""
import asyncio
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, CONF_NUM_INPUTS, CONF_NUM_OUTPUTS, UPDATE_INTERVAL
from .extron_client import ExtronAuthError, ExtronClient, ExtronError

_LOGGER = logging.getLogger(__name__)


class ExtronDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching Extron MAV data."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize."""
        self.entry = entry
        self.client = ExtronClient(
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            entry.data.get(CONF_PASSWORD),
        )
        self.num_inputs = entry.data[CONF_NUM_INPUTS]
        self.num_outputs = entry.data[CONF_NUM_OUTPUTS]
        
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=UPDATE_INTERVAL),
        )

    async def async_disconnect(self):
        """Disconnect from the Extron device."""
        await self.client.disconnect()

    async def _async_update_data(self):
        """Fetch data from Extron MAV."""
        try:
            # Get all output ties
            ties = await self.client.get_all_ties(self.num_outputs)
            return {"ties": ties}
        except ExtronAuthError as err:
            # Retrying the setup won't help until the password is corrected
            raise ConfigEntryError(str(err)) from err
        except ExtronError as err:
            raise UpdateFailed(str(err)) from err

    async def async_set_output_tie(self, output: int, input_num: int):
        """Set an output to a specific input."""
        try:
            await self.client.set_output_tie(input_num, output)
            # Give the matrix a moment to process before refreshing
            await asyncio.sleep(0.2)
            # Update the data immediately
            await self.async_request_refresh()
        except ExtronError as err:
            raise HomeAssistantError(f"Could not switch output {output}: {err}") from err
