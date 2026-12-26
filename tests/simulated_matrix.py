"""A simulated Extron matrix that speaks enough SIS over TCP for the tests.

The greeting and login follow the MAV Plus programmer's guide: a copyright
line and a date line, then, only if a password is set, a "Password:" prompt
with no line ending. Any entry other than the password repeats the prompt.
"""

import asyncio
import re

import pytest

BANNER = (
    b"\r\n(c) Copyright 2009, Extron Electronics, MAV Plus 1616, V1.00, 60-000-01\r\n"
    b"Tue, 10 Mar 2009 18:12:12\r\n"
)
PROMPT = b"\r\nPassword:"


class SimulatedMatrix:
    """A matrix that can be stopped, restarted, silenced and locked."""

    def __init__(self, password: str | None = None, outputs: int = 4) -> None:
        self.password = password
        self.ties = {output: output for output in range(1, outputs + 1)}
        self.prompt_delay = 0.0
        self.silent = False
        self.connections = 0
        self.commands: list[str] = []
        self.port = 0
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        """Listen, on the same port as before if restarted."""
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        """Drop every connection and stop listening."""
        if self._server is None:
            return
        self._server.close()
        self.drop_connections()
        await self._server.wait_closed()
        self._server = None

    def drop_connections(self) -> None:
        """Close the open connections but keep listening."""
        for writer in self._writers:
            writer.close()

    def send_unsolicited(self, line: str) -> None:
        """Send a line that no command asked for."""
        for writer in self._writers:
            writer.write(f"{line}\r\n".encode())

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.connections += 1
        self._writers.add(writer)
        logged_in = self.password is None
        try:
            writer.write(BANNER)
            if not logged_in:
                await asyncio.sleep(self.prompt_delay)
                writer.write(PROMPT)
            while line := await reader.readline():
                command = line.decode().strip()
                if not logged_in:
                    logged_in = command == self.password
                    writer.write(b"\r\nLogin Administrator\r\n" if logged_in else PROMPT)
                    continue
                self.commands.append(command)
                if not self.silent:
                    writer.write(f"{self._reply(command)}\r\n".encode())
        except ConnectionError:
            pass
        finally:
            self._writers.discard(writer)
            writer.close()

    def _reply(self, command: str) -> str:
        if command == "Q":
            return "1.00"
        if command == "I":
            return "V16X16 A16X16"
        if match := re.fullmatch(r"(\d+)%", command):
            output = int(match[1])
            return f"{self.ties[output]:02}" if output in self.ties else "E12"
        if match := re.fullmatch(r"(\d+)\*(\d+)!", command):
            input_num, output = int(match[1]), int(match[2])
            self.ties[output] = input_num
            return f"Out{output:02} In{input_num:02} All"
        return "E10"


@pytest.fixture(autouse=True)
def enable_integration(enable_custom_integrations, socket_enabled):
    """Load custom_components and allow connections to the simulated matrix."""


@pytest.fixture
async def matrix():
    """A running matrix with no password."""
    fake = SimulatedMatrix()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def locked_matrix():
    """A running matrix whose password is "secret"."""
    fake = SimulatedMatrix(password="secret")
    await fake.start()
    yield fake
    await fake.stop()
