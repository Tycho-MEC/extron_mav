"""Tests for setup, polling and recovery inside Home Assistant."""

from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.extron_mav.const import DOMAIN

from simulated_matrix import enable_integration, locked_matrix, matrix  # noqa: F401


@pytest.fixture
async def add_entry(hass):
    """Add a config entry for a simulated matrix, and unload it afterwards."""
    entries = []

    async def add(matrix, password=None) -> MockConfigEntry:
        data = {
            "host": "127.0.0.1",
            "port": matrix.port,
            "num_inputs": 4,
            "num_outputs": 4,
        }
        if password:
            data["password"] = password
        entry = MockConfigEntry(domain=DOMAIN, data=data)
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entries.append(entry)
        return entry

    yield add
    for entry in entries:
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entry.entry_id)


def output_states(hass, entry) -> list[str]:
    """Return the state of each output, in order."""
    registry = er.async_get(hass)
    return [
        hass.states.get(
            registry.async_get_entity_id(
                "select", DOMAIN, f"{entry.entry_id}_output_{output}"
            )
        ).state
        for output in range(1, 5)
    ]


async def poll(hass, entry) -> None:
    """Run the regular poll now."""
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
    await hass.async_block_till_done()


INPUTS = ["Input 1", "Input 2", "Input 3", "Input 4"]


async def test_outputs_unavailable_while_disconnected(hass, matrix, add_entry) -> None:
    entry = await add_entry(matrix)
    assert output_states(hass, entry) == INPUTS

    await matrix.stop()
    await poll(hass, entry)
    assert output_states(hass, entry) == [STATE_UNAVAILABLE] * 4

    await matrix.start()
    await poll(hass, entry)
    assert output_states(hass, entry) == INPUTS


async def test_setup_retried_when_matrix_off_at_startup(
    hass, matrix, add_entry
) -> None:
    await matrix.stop()
    entry = await add_entry(matrix)
    assert entry.state is ConfigEntryState.SETUP_RETRY

    await matrix.start()
    # Don't freeze the clock here: the client's own timeouts need it to run
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=1))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert output_states(hass, entry) == INPUTS


async def test_setup_logs_in(hass, locked_matrix, add_entry) -> None:
    entry = await add_entry(locked_matrix, "secret")
    assert entry.state is ConfigEntryState.LOADED
    assert output_states(hass, entry) == INPUTS


@pytest.mark.parametrize("password", [None, "wrong"])
async def test_setup_stops_on_bad_password(
    hass, locked_matrix, add_entry, password
) -> None:
    entry = await add_entry(locked_matrix, password)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "password" in entry.reason.lower()


async def test_select_input(hass, matrix, add_entry) -> None:
    entry = await add_entry(matrix)
    entity_id = er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, f"{entry.entry_id}_output_1"
    )

    async def select(option: str) -> None:
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": option},
            blocking=True,
        )

    await select("Input 3")
    assert matrix.ties[1] == 3

    await matrix.stop()
    with pytest.raises(HomeAssistantError):
        await select("Input 2")
