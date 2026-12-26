"""Tests for switching video and audio together and separately."""
import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.extron_mav.const import DOMAIN


@pytest.fixture
async def setup(hass, matrix):
    """Return a function that sets up the integration, and unload it afterwards."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="mav",
        data={
            "host": "127.0.0.1",
            "port": matrix.port,
            "num_inputs": 4,
            "num_outputs": 2,
        },
    )
    entry.add_to_hass(hass)

    async def _setup():
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    yield _setup
    await hass.config_entries.async_unload(entry.entry_id)


def entity_id(hass, suffix):
    return er.async_get(hass).async_get_entity_id("select", DOMAIN, f"mav_{suffix}")


def state(hass, suffix):
    return hass.states.get(entity_id(hass, suffix)).state


async def select(hass, suffix, option):
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, suffix), "option": option},
        blocking=True,
    )
    await hass.data[DOMAIN]["mav"].async_refresh()


async def test_existing_entity_is_unchanged(hass, matrix, setup):
    """The original entity keeps its ID and still switches both signals."""
    await setup()
    assert entity_id(hass, "output_1") == "select.output_1"

    await select(hass, "output_1", "Input 3")

    assert "3*1!" in matrix.commands
    assert (matrix.ties[1], matrix.audio_ties[1]) == (3, 3)
    assert state(hass, "output_1") == "Input 3"
    assert state(hass, "output_1_video") == "Input 3"
    assert state(hass, "output_1_audio") == "Input 3"


async def test_video_only(hass, matrix, setup):
    await setup()
    await select(hass, "output_1_video", "Input 2")

    assert "2*1%" in matrix.commands
    assert (matrix.ties[1], matrix.audio_ties[1]) == (2, 1)
    assert state(hass, "output_1_video") == "Input 2"
    assert state(hass, "output_1_audio") == "Input 1"
    assert state(hass, "output_1") == "Input 2"
    assert state(hass, "output_2_video") == "Input 2"


async def test_audio_only(hass, matrix, setup):
    await setup()
    await select(hass, "output_1_audio", "Input 4")

    assert "4*1$" in matrix.commands
    assert (matrix.ties[1], matrix.audio_ties[1]) == (1, 4)
    assert state(hass, "output_1_audio") == "Input 4"
    assert state(hass, "output_1_video") == "Input 1"
    assert state(hass, "output_1") == "Input 1"


@pytest.mark.parametrize(
    ("signal", "expected"), [("video", (0, 1)), ("audio", (1, 0))]
)
async def test_none_unties_one_signal(hass, matrix, setup, signal, expected):
    await setup()
    await select(hass, f"output_1_{signal}", "None")

    assert (matrix.ties[1], matrix.audio_ties[1]) == expected
    assert state(hass, f"output_1_{signal}") == "None"


async def test_change_made_on_the_matrix_is_picked_up(hass, matrix, setup):
    await setup()
    matrix.audio_ties[2] = 3
    await hass.data[DOMAIN]["mav"].async_refresh()

    assert state(hass, "output_2_audio") == "Input 3"
    assert state(hass, "output_2_video") == "Input 2"


async def test_rejected_tie_is_reported(hass, matrix, setup):
    await setup()
    matrix.reject_ties = True

    with pytest.raises(HomeAssistantError, match="E01"):
        await select(hass, "output_1_audio", "Input 4")


async def test_matrix_without_audio(hass, matrix, setup):
    """Audio entities are left out and the matrix is asked only once."""
    matrix.has_audio = False
    await setup()
    await hass.data[DOMAIN]["mav"].async_refresh()

    assert entity_id(hass, "output_1_audio") is None
    assert state(hass, "output_1") == "Input 1"
    assert state(hass, "output_1_video") == "Input 1"
    assert matrix.commands.count("1$") == 1
