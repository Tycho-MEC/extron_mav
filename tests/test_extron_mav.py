"""Tests for untying outputs and for the setup form."""
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.extron_mav.const import DOMAIN


def config(matrix):
    return {
        "host": "127.0.0.1",
        "port": matrix.port,
        "num_inputs": 2,
        "num_outputs": 2,
    }


async def submit_form(hass, data):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_none_unties_only_the_selected_output(hass, matrix):
    entry = MockConfigEntry(domain=DOMAIN, data=config(matrix), unique_id="127.0.0.1")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("select.output_2").state == "Input 2"

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.output_2", "option": "None"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert "0*2!" in matrix.commands
    assert matrix.ties == {1: 1, 2: 0}
    assert hass.states.get("select.output_2").state == "None"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_new_matrix_is_added(hass, matrix):
    result = await submit_form(hass, config(matrix))
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "127.0.0.1"
    assert await hass.config_entries.async_unload(result["result"].entry_id)


async def test_duplicate_matrix_is_already_configured(hass, matrix):
    MockConfigEntry(
        domain=DOMAIN, data=config(matrix), unique_id="127.0.0.1"
    ).add_to_hass(hass)

    result = await submit_form(hass, config(matrix))

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert matrix.connections == 0


async def test_setup_form_has_english_labels(hass):
    labels = await async_get_translations(hass, "en", "config", {DOMAIN})
    prefix = f"component.{DOMAIN}.config"

    for field in ("host", "port", "password", "num_inputs", "num_outputs"):
        assert labels[f"{prefix}.step.user.data.{field}"]
    assert labels[f"{prefix}.error.cannot_connect"]
    assert labels[f"{prefix}.abort.already_configured"]
