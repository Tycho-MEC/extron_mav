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
        self.ties = {1: 1, 2: 2}  # Video
        self.audio_ties = {1: 1, 2: 2}
        self.has_audio = True
        self.reject_ties = False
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
        if command.endswith("$") and not self.has_audio:
            return "E10"
        if match := re.fullmatch(r"(\d+)\*(\d+)([!%$])", command):
            if self.reject_ties:
                return "E01"
            input_num, output = int(match[1]), int(match[2])
            if match[3] in "!%":
                self.ties[output] = input_num
            if match[3] in "!$":
                self.audio_ties[output] = input_num
            signal = {"!": "All", "%": "Vid", "$": "Aud"}[match[3]]
            return f"Out{output:02d} In{input_num:02d} {signal}"
        if match := re.fullmatch(r"(\d+)([%$])", command):
            ties = self.ties if match[2] == "%" else self.audio_ties
            return f"{ties[int(match[1])]:02d}"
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
