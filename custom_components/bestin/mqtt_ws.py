"""MQTT 3.1.1 over WebSocket, receive only / 받기만 하는 MQTT 3.1.1 (웹소켓).

BESTIN 3.0 sends device changes over MQTT on a plain WebSocket (port 9001,
path /mqtt). Only CONNECT, SUBSCRIBE, PUBLISH (in), PUBACK and PINGREQ are
needed, so this small asyncio client runs on the integration's own aiohttp
session and needs no extra package or thread.

베스틴 3.0 은 기기 변화를 MQTT 로 보내요 (웹소켓, 포트 9001, 경로 /mqtt).
받기에 필요한 패킷만 다뤄서 추가 패키지나 스레드가 필요 없어요.
"""

from __future__ import annotations

import asyncio
import struct
from typing import Callable

import aiohttp

from .const import LOGGER

KEEPALIVE = 60
RECONNECT_MIN = 5
RECONNECT_MAX = 300


def _utf8(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("!H", len(b)) + b


def _packet(first: int, body: bytes) -> bytes:
    """Fixed header with the variable-length remaining length."""
    out = bytearray([first])
    n = len(body)
    while True:
        byte = n % 128
        n //= 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            break
    return bytes(out) + body


def connect_packet(client_id: str, username: str, password: str) -> bytes:
    flags = 0x02  # clean session
    payload = _utf8(client_id)
    if username:
        flags |= 0x80
        payload += _utf8(username)
    if password:
        flags |= 0x40
        payload += _utf8(password)
    var = _utf8("MQTT") + bytes([4, flags]) + struct.pack("!H", KEEPALIVE)
    return _packet(0x10, var + payload)


def subscribe_packet(packet_id: int, topic: str, qos: int = 1) -> bytes:
    return _packet(0x82, struct.pack("!H", packet_id) + _utf8(topic) + bytes([qos]))


def split_packets(buf: bytearray) -> list[tuple[int, bytes]]:
    """Take every complete packet off the front of ``buf``."""
    out = []
    while len(buf) >= 2:
        mult, n, i = 1, 0, 1
        while True:
            if i >= len(buf):
                return out
            byte = buf[i]
            n += (byte & 0x7F) * mult
            mult *= 128
            i += 1
            if not byte & 0x80:
                break
            if i > 4:
                raise ValueError("bad MQTT length")
        if len(buf) < i + n:
            return out
        out.append((buf[0], bytes(buf[i:i + n])))
        del buf[:i + n]
    return out


def parse_publish(first: int, body: bytes) -> tuple[str, bytes, int, int | None]:
    """(topic, payload, qos, packet id)."""
    qos = (first >> 1) & 0x03
    tlen = struct.unpack("!H", body[:2])[0]
    topic = body[2:2 + tlen].decode("utf-8", "replace")
    pos = 2 + tlen
    pid = None
    if qos:
        pid = struct.unpack("!H", body[pos:pos + 2])[0]
        pos += 2
    return topic, body[pos:], qos, pid


class MqttWebSocket:
    """구독 하나를 붙잡고 끊기면 다시 붙어요 / Hold one subscription, reconnecting.

    ``get_info`` returns (url, username, password) and is called before every
    connect, so new credentials from the server are picked up after a drop.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        get_info: Callable,
        client_id: str,
        topic: str,
        on_message: Callable[[str], None],
        on_reconnect: Callable[[], None] | None = None,
    ) -> None:
        self._session = session
        self._get_info = get_info
        self._client_id = client_id
        self.topic = topic
        self._on_message = on_message
        # Called after every connect but the first: pushes sent while the
        # link was down are lost, so the states must be read again.
        self._on_reconnect = on_reconnect
        # Set from the first failure after a working link until it works
        # again: one warning per outage, the retries at debug.
        self._failing = False
        self._task: asyncio.Task | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self.connected = False
        self.connects = 0
        self.messages = 0
        self.last_error: str | None = None

    def start(self, create_task: Callable) -> None:
        if self._task is None:
            self._task = create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()

    async def _run(self) -> None:
        wait = RECONNECT_MIN
        while True:
            try:
                await self._session_once()
                wait = RECONNECT_MIN
            except asyncio.CancelledError:
                raise
            except Exception as ex:  # noqa: BLE001
                if self.connected:
                    wait = RECONNECT_MIN  # it was up, so start the backoff over
                self.last_error = f"{type(ex).__name__}: {ex}"
                if self._failing:
                    log = LOGGER.debug
                else:
                    log = LOGGER.warning if self.connects else LOGGER.info
                    self._failing = True
                log("BESTIN 3.0 MQTT: %s, reconnecting in %d s", self.last_error, wait)
            self.connected = False
            await asyncio.sleep(wait)
            wait = min(wait * 2, RECONNECT_MAX)

    async def _session_once(self) -> None:
        url, username, password = await self._get_info()
        async with self._session.ws_connect(
            url, protocols=("mqtt",), heartbeat=None, timeout=aiohttp.ClientWSTimeout(ws_close=10)
        ) as ws:
            self._ws = ws
            await ws.send_bytes(connect_packet(self._client_id, username, password))
            buf = bytearray()
            loop = asyncio.get_running_loop()
            ping = loop.time() + KEEPALIVE / 2
            heard = loop.time()
            while True:
                if loop.time() - heard > KEEPALIVE * 1.5:
                    # No PINGRESP or anything else: the link is dead.
                    raise ConnectionError("no reply from the broker")
                timeout = max(0.1, ping - loop.time())
                try:
                    msg = await ws.receive(timeout=timeout)
                except asyncio.TimeoutError:
                    await ws.send_bytes(b"\xc0\x00")  # PINGREQ
                    ping = loop.time() + KEEPALIVE / 2
                    continue
                if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.ERROR):
                    raise ConnectionError(f"websocket closed ({msg.type.name})")
                if msg.type != aiohttp.WSMsgType.BINARY:
                    continue
                heard = loop.time()
                buf.extend(msg.data)
                for first, body in split_packets(buf):
                    kind = first >> 4
                    if kind == 2:  # CONNACK
                        rc = body[1] if len(body) > 1 else 255
                        if rc:
                            raise ConnectionError(f"broker refused the login (code {rc})")
                        await ws.send_bytes(subscribe_packet(1, self.topic))
                    elif kind == 9:  # SUBACK
                        self.connected = True
                        self.connects += 1
                        self.last_error = None
                        self._failing = False
                        LOGGER.info("BESTIN 3.0 MQTT connected")
                        if self.connects > 1 and self._on_reconnect:
                            self._on_reconnect()
                    elif kind == 3:  # PUBLISH
                        _topic, payload, qos, pid = parse_publish(first, body)
                        if qos == 1 and pid is not None:
                            await ws.send_bytes(_packet(0x40, struct.pack("!H", pid)))
                        self.messages += 1
                        try:
                            self._on_message(payload.decode("utf-8", "replace"))
                        except Exception:  # noqa: BLE001
                            LOGGER.exception("BESTIN 3.0 MQTT message failed: %r", payload[:100])
