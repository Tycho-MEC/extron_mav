"""Tests for the SIS client against a simulated matrix."""

import asyncio
import time

import pytest

from custom_components.extron_mav import extron_client
from custom_components.extron_mav.extron_client import (
    ExtronAuthError,
    ExtronClient,
    ExtronConnectionError,
)

from simulated_matrix import enable_integration, locked_matrix, matrix  # noqa: F401


@pytest.fixture
async def connect():
    """Make clients that are disconnected after the test."""
    clients = []

    def make(matrix, password=None) -> ExtronClient:
        client = ExtronClient("127.0.0.1", matrix.port, password)
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.disconnect()


async def test_connects_quickly_without_password(matrix, connect) -> None:
    client = connect(matrix)
    started = time.monotonic()
    await client.connect()
    assert time.monotonic() - started < 2
    assert client.is_connected
    assert await client.get_all_ties(4) == {1: 1, 2: 2, 3: 3, 4: 4}


async def test_logs_in_with_password(locked_matrix, connect) -> None:
    client = connect(locked_matrix, "secret")
    await client.connect()
    assert await client.get_all_ties(4) == {1: 1, 2: 2, 3: 3, 4: 4}


@pytest.mark.parametrize("password", [None, "wrong"])
async def test_refuses_connection_without_login(
    locked_matrix, connect, password
) -> None:
    client = connect(locked_matrix, password)
    with pytest.raises(ExtronAuthError):
        await client.connect()
    assert not client.is_connected


async def test_password_prompt_after_greeting_wait(
    locked_matrix, connect, monkeypatch
) -> None:
    """A prompt slower than the greeting wait must still lead to a login."""
    monkeypatch.setattr(extron_client, "GREETING_QUIET_TIME", 0.1)
    locked_matrix.prompt_delay = 0.4
    client = connect(locked_matrix, "secret")
    await client.connect()
    assert await client.get_output_tie(2) == 2

    with pytest.raises(ExtronAuthError):
        await connect(locked_matrix).connect()


async def test_password_configured_but_not_needed(matrix, connect) -> None:
    client = connect(matrix, "secret")
    await client.connect()
    assert await client.get_output_tie(3) == 3
    assert "secret" not in matrix.commands


async def test_lost_connection_raises_then_recovers(matrix, connect) -> None:
    client = connect(matrix)
    await client.connect()
    await matrix.stop()
    with pytest.raises(ExtronConnectionError):
        await client.get_all_ties(4)
    assert not client.is_connected

    await matrix.start()
    assert await client.get_all_ties(4) == {1: 1, 2: 2, 3: 3, 4: 4}


async def test_dropped_idle_connection_is_reopened(matrix, connect) -> None:
    """The matrix closes idle connections; the next command must still work."""
    client = connect(matrix)
    await client.connect()
    matrix.drop_connections()
    await asyncio.sleep(0.05)
    assert await client.set_output_tie(3, 1)
    assert matrix.ties[1] == 3
    assert matrix.connections == 2


async def test_silent_matrix_times_out(matrix, connect, monkeypatch) -> None:
    client = connect(matrix)
    await client.connect()
    monkeypatch.setattr(extron_client, "DEFAULT_TIMEOUT", 0.2)
    matrix.silent = True
    with pytest.raises(ExtronConnectionError):
        await client.get_all_ties(4)
    # It gives up at the first unanswered command and drops the connection, so
    # a late answer can't be taken for the answer to a later command.
    assert matrix.commands[-1] == "1%"
    assert not client.is_connected


async def test_unsolicited_line_is_not_taken_as_answer(matrix, connect) -> None:
    client = connect(matrix)
    await client.connect()
    matrix.send_unsolicited("Out04 In09 All")
    await asyncio.sleep(0.05)
    assert await client.get_output_tie(1) == 1
