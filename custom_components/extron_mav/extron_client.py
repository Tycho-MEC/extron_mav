"""Extron MAV client for SIS communication."""
import asyncio
import logging
import re

from .const import (
    DEFAULT_TIMEOUT,
    GREETING_QUIET_TIME,
    PASSWORD_PROMPT,
    RESPONSE_TERMINATOR,
)

_LOGGER = logging.getLogger(__name__)

# Lines of the greeting: "(c) Copyright 2009, Extron Electronics, ..." and
# "Tue, 10 Mar 2009 18:12:12". They are never the answer to a command.
GREETING_LINE = re.compile(r"\(c\)|copyright|[a-z]{3}, +\d", re.IGNORECASE)


class ExtronError(Exception):
    """Base error for the Extron client."""


class ExtronConnectionError(ExtronError):
    """The matrix can't be reached or stopped answering."""


class ExtronAuthError(ExtronError):
    """The matrix needs a password that was missing or not accepted."""


class ExtronClient:
    """Client to communicate with Extron MAV via Telnet."""

    def __init__(self, host: str, port: int = 23, password: str | None = None):
        """Initialize the Extron client."""
        self.host = host
        self.port = port
        self.password = password
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._buffer = b""
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        """Return connection status."""
        return self._writer is not None

    async def connect(self):
        """Connect to the Extron device and log in if it asks for a password."""
        async with self._lock:
            if not self.is_connected:
                await self._connect()

    async def disconnect(self):
        """Disconnect from the Extron device."""
        async with self._lock:
            writer = self._writer
            self._drop_connection()
            if writer:
                try:
                    async with asyncio.timeout(DEFAULT_TIMEOUT):
                        await writer.wait_closed()
                except OSError as err:
                    _LOGGER.debug("Error during disconnect: %s", err)

    def _drop_connection(self):
        """Close the connection without waiting, so the next command reopens it."""
        if self._writer:
            self._writer.close()
        self._reader = None
        self._writer = None
        self._buffer = b""

    async def _connect(self):
        """Open the connection and log in. The caller holds the lock."""
        _LOGGER.debug("Connecting to Extron MAV at %s:%s", self.host, self.port)
        try:
            async with asyncio.timeout(DEFAULT_TIMEOUT):
                self._reader, self._writer = await asyncio.open_connection(
                    self.host, self.port
                )
            await self._log_in()
        except OSError as err:  # Includes TimeoutError
            self._drop_connection()
            raise ExtronConnectionError(
                f"Can't connect to {self.host}:{self.port}: {err or 'timed out'}"
            ) from err
        except BaseException:
            self._drop_connection()
            raise
        _LOGGER.debug("Connected to Extron MAV at %s:%s", self.host, self.port)

    async def _log_in(self):
        """Read the greeting and answer the password prompt, if there is one.

        Nothing marks the end of the greeting when no password is set. So wait
        only until the matrix goes quiet, then send a harmless query. A matrix
        that wants a password answers any other entry by repeating the prompt,
        which means a prompt that came late is still noticed.
        """
        try:
            async with asyncio.timeout(DEFAULT_TIMEOUT):
                await self._receive()
        except TimeoutError:
            _LOGGER.debug("No greeting from %s:%s", self.host, self.port)
        await self._read_until_quiet()

        if PASSWORD_PROMPT not in self._buffer:
            self._buffer = b""
            await self._write("Q")
            async with asyncio.timeout(DEFAULT_TIMEOUT):
                if await self._read_line_or_prompt() is not None:
                    return
            # Let the prompt for the query arrive too, so that it isn't taken
            # as a rejection of the password.
            await self._read_until_quiet()

        if not self.password:
            raise ExtronAuthError("The matrix requires a password")

        self._buffer = b""
        await self._write(self.password)
        async with asyncio.timeout(DEFAULT_TIMEOUT):
            while (line := await self._read_line_or_prompt()) is not None:
                if line.startswith("Login"):
                    return
        raise ExtronAuthError("The matrix did not accept the password")

    async def _receive(self):
        """Add the next data from the matrix to the buffer."""
        data = await self._reader.read(1024)
        if not data:
            raise ConnectionResetError("the matrix closed the connection")
        self._buffer += data

    async def _read_until_quiet(self):
        """Read until a password prompt, or until nothing more arrives."""
        try:
            while PASSWORD_PROMPT not in self._buffer:
                async with asyncio.timeout(GREETING_QUIET_TIME):
                    await self._receive()
        except TimeoutError:
            pass

    async def _read_line_or_prompt(self) -> str | None:
        """Return the next line that isn't greeting, or None at a password prompt."""
        while True:
            while RESPONSE_TERMINATOR in self._buffer:
                raw, self._buffer = self._buffer.split(RESPONSE_TERMINATOR, 1)
                if PASSWORD_PROMPT in raw:
                    return None
                line = raw.decode("ascii", errors="ignore").strip()
                if line and not GREETING_LINE.match(line):
                    return line
            # The prompt has no line ending
            if PASSWORD_PROMPT in self._buffer:
                return None
            await self._receive()

    async def _write(self, command: str):
        """Send one line to the matrix."""
        self._writer.write(f"{command}\r\n".encode("ascii"))
        await self._writer.drain()

    async def _discard_pending(self):
        """Discard lines that no command asked for, such as change notices.

        Raises ConnectionResetError if the matrix has closed the connection.
        """
        try:
            while True:
                async with asyncio.timeout(0.01):
                    await self._receive()
        except TimeoutError:
            self._buffer = b""

    async def _send_command(self, command: str) -> str:
        """Send a command and return the response, reconnecting if needed."""
        async with self._lock:
            if self.is_connected:
                try:
                    await self._discard_pending()
                except OSError as err:
                    _LOGGER.debug("Connection lost, reconnecting: %s", err)
                    self._drop_connection()
            if not self.is_connected:
                await self._connect()

            try:
                async with asyncio.timeout(DEFAULT_TIMEOUT):
                    await self._write(command)
                    response = await self._read_line_or_prompt()
                if response is None:
                    raise ConnectionResetError("the matrix asked for a password")
            except OSError as err:  # Includes TimeoutError
                self._drop_connection()
                raise ExtronConnectionError(
                    f"Lost connection to {self.host}:{self.port}: "
                    f"{err or 'no response'}"
                ) from err
            except BaseException:
                # A late response must not be read as the answer to the next command
                self._drop_connection()
                raise

            _LOGGER.debug("Sent %s, received %s", command, response)
            if response.startswith("E"):
                _LOGGER.warning("Extron MAV returned error: %s", response)
            return response

    async def get_info(self):
        """Get device information."""
        response = await self._send_command("I")
        # Response format: V32X16•A32X16 (example for 32x16 matrix)
        return response

    async def get_output_tie(self, output: int):
        """Get the current input tied to an output (video and audio)."""
        # Command: output# followed by % for video status
        # Response can be either:
        #   - Just a number: "05" (input 5)
        #   - Full format: "Out01 In05 Vid" or "Out01 In05 All"
        response = await self._send_command(f"{output}%")
        
        _LOGGER.debug("Raw tie response for output %s: '%s'", output, response)
        
        # First try to parse full format with "In##"
        match = re.search(r'In(\d+)', response, re.IGNORECASE)
        if match:
            input_num = int(match.group(1))
            _LOGGER.debug("Output %s is tied to input %s", output, input_num)
            return input_num
        
        # If that didn't work, try parsing as just a number
        response = response.strip()
        try:
            input_num = int(response)
            _LOGGER.debug("Output %s is tied to input %s", output, input_num)
            return input_num
        except ValueError:
            _LOGGER.warning("Could not parse tie response for output %s: '%s'", output, response)
            return 0  # Untied

    async def set_output_tie(self, input_num: int, output: int):
        """Tie an input to an output (video and audio)."""
        # Command: input*output!
        # Response: Out##•In##•All
        if input_num == 0:
            # For untie, we would need a different command
            # For now, log a warning - Extron doesn't have a direct "untie" command
            _LOGGER.warning("Cannot untie output %s - Extron MAV requires an input to be tied", output)
            return False
        
        response = await self._send_command(f"{input_num}*{output}!")
        success = "Out" in response and not response.startswith("E")
        
        if success:
            _LOGGER.info("Successfully tied Input %s to Output %s", input_num, output)
        else:
            _LOGGER.error("Failed to tie Input %s to Output %s - response: %s", input_num, output, response)
        
        return success

    async def get_all_ties(self, num_outputs: int):
        """Get all output ties."""
        return {
            output: await self.get_output_tie(output)
            for output in range(1, num_outputs + 1)
        }
