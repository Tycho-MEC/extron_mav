"""Select platform for Extron MAV Matrix Switcher."""
import logging

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ExtronDataUpdateCoordinator
from .extron_client import SIS_AUDIO, SIS_VIDEO

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Extron MAV select entities."""
    coordinator: ExtronDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    
    entities = []
    
    # Create a select entity for each output
    for output in range(1, coordinator.num_outputs + 1):
        entities.append(ExtronOutputSelect(coordinator, output))
        entities.append(ExtronVideoSelect(coordinator, output))
        if output in coordinator.audio_outputs:
            entities.append(ExtronAudioSelect(coordinator, output))
    
    async_add_entities(entities)


class ExtronOutputSelect(CoordinatorEntity, SelectEntity):
    """Selects the input for both the video and audio of an output.

    When video and audio are tied to different inputs, this shows the video input.
    """

    def __init__(self, coordinator: ExtronDataUpdateCoordinator, output: int) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator)
        self._output = output
        self._attr_name = f"Output {output}"
        self._attr_unique_id = f"{coordinator.entry.entry_id}_output_{output}"
        
        # Create options list: "None" (untied) plus all inputs
        self._attr_options = ["None"] + [
            f"Input {i}" for i in range(1, coordinator.num_inputs + 1)
        ]

    @property
    def device_info(self):
        """Return device information."""
        return {
            "identifiers": {(DOMAIN, self.coordinator.entry.entry_id)},
            "name": f"Extron MAV ({self.coordinator.client.host})",
            "manufacturer": "Extron",
            "model": "MAV Plus",
        }

    @property
    def current_option(self) -> str:
        """Return the current selected input."""
        if self.coordinator.data and "ties" in self.coordinator.data:
            tied_input = self.coordinator.data["ties"].get(self._output, 0)
            if tied_input == 0:
                return "None"
            return f"Input {tied_input}"
        return "None"

    async def async_select_option(self, option: str) -> None:
        """Change the selected input."""
        if option == "None":
            input_num = 0
        else:
            # Extract input number from "Input X"
            input_num = int(option.split()[-1])
        
        await self.coordinator.async_set_output_tie(self._output, input_num)


class ExtronBreakawaySelect(ExtronOutputSelect):
    """Selects the input for one signal of an output, leaving the other alone."""

    _signal: str
    _signal_name: str
    _ties_key: str

    def __init__(self, coordinator: ExtronDataUpdateCoordinator, output: int) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, output)
        self._attr_name = f"Output {output} {self._signal_name}"
        self._attr_unique_id = f"{self._attr_unique_id}_{self._signal_name.lower()}"

    @property
    def _tied_input(self) -> int | None:
        """Return the tied input, 0 if untied, or None if unknown."""
        return (self.coordinator.data or {}).get(self._ties_key, {}).get(self._output)

    @property
    def available(self) -> bool:
        """Return whether the matrix reported this tie."""
        return super().available and self._tied_input is not None

    @property
    def current_option(self) -> str | None:
        """Return the current selected input."""
        tied_input = self._tied_input
        if tied_input is None:
            return None
        return f"Input {tied_input}" if tied_input else "None"

    async def async_select_option(self, option: str) -> None:
        """Change the selected input for this signal only."""
        input_num = 0 if option == "None" else int(option.split()[-1])
        await self.coordinator.async_set_breakaway_tie(
            self._output, input_num, self._signal
        )


class ExtronVideoSelect(ExtronBreakawaySelect):
    """Selects the video input of an output."""

    _signal = SIS_VIDEO
    _signal_name = "Video"
    _ties_key = "ties"


class ExtronAudioSelect(ExtronBreakawaySelect):
    """Selects the audio input of an output."""

    _signal = SIS_AUDIO
    _signal_name = "Audio"
    _ties_key = "audio_ties"
