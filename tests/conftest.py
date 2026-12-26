"""Fixtures for the Extron MAV tests."""
import asyncio
import re

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load the integration from this repository."""


class FakeMatrix:
    """A minimal SIS matrix that answers tie, view tie and info commands."""

    def __init__(self):
        self.ties = {1: 1, 2: 2}
        self.commands = []
        self.connections = 0
        self.port = None

    async def handle(self, reader, writer):
        self.connections += 1
        writer.write(b"(c) Copyright Extron Electronics, MAV Plus\r\n")
        writer.write(b"Ready\r\n")
        while line := await reader.readline():
            command = line.decode("ascii").strip()
            self.commands.append(command)
            writer.write(f"{self.reply(command)}\r\n".encode("ascii"))
        writer.close()

    def reply(self, command):
        if match := re.fullmatch(r"(\d+)\*(\d+)!", command):
            input_num, output = map(int, match.groups())
            self.ties[output] = input_num
            return f"Out{output:02d} In{input_num:02d} All"
        if match := re.fullmatch(r"(\d+)%", command):
            return f"{self.ties[int(match.group(1))]:02d}"
        if command == "I":
            return "V2X2 A2X2"
        return "E10"


@pytest.fixture
async def matrix(socket_enabled):
    """Run a fake matrix on a local port."""
    fake = FakeMatrix()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    fake.port = server.sockets[0].getsockname()[1]
    yield fake
    server.close()
