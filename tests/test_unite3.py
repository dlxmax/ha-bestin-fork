"""Offline test: the BESTIN 3.0 client (unite3_client.py, unite3.py, mqtt_ws.py).

1. Tablet login (unite3_client.py): UNI0001 and UNI1004 carry the Pad headers for each app
   (bhpad with iv, ihpad without), and the authorization <vendor>_<mbrId>_TABLET.
2. Registration: a home login that says "장치" needs registration; UNI9999,
   UNI1002, UNI1003 and UNI0030 follow; "등록되" stops with AlreadyRegistered;
   UNI1112 (the reset) is never sent.
   2b. The phone route: the phone apps' appType/appVendor, pageId headers,
   <vendor>_<mbrId>_PHONE, the phone complex list and device_type "Phone".
3. Reads: UNI2002 and UNI2003 become 2.0-shaped replies, so the 2.0 parsers
   make the entities (smartlight, thermostat rooms from one read, electric,
   ventil, AC, cooktop, away mode).
4. Controls: the UNI2004 bodies (thermostat featureId 1 + roomN, smartlight
   dimming/color, cooktop close-only, AC power and setpoint).
5. An expired token (COM0004) is renewed with UNI1004 and the call resent once.
6. MQTT: packet encode/parse, and a live fake broker over a websocket whose
   PUBLISH updates the entities and gets a PUBACK.

Uses real aiohttp against a local test server, Home Assistant stubbed.
Run with: uv run --with aiohttp python -I tests/test_unite3.py
"""

import asyncio
import importlib.util
import json
import logging
import os
import struct
import sys
import time
import types
from dataclasses import dataclass
from enum import Enum
from typing import Any

from aiohttp import WSMsgType, web

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)


class _Permissive:
    def __getattr__(self, name):
        return _Permissive()

    def __call__(self, *a, **kw):
        return _Permissive()

    def __iter__(self):
        return iter(())


def _fake(name):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    sys.modules[name] = mod
    return mod


for _name in (
    "xmltodict",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.light",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.helpers",
    "homeassistant.helpers.event",
):
    _fake(_name)


class HVACMode(str, Enum):
    HEAT = "heat"
    OFF = "off"


climate_const = sys.modules["homeassistant.components.climate.const"]
climate_const.HVACMode = HVACMode
climate_const.ATTR_HVAC_MODE = "hvac_mode"
climate_const.SERVICE_SET_TEMPERATURE = "set_temperature"
climate_const.ATTR_CURRENT_TEMPERATURE = "current_temperature"
sys.modules["homeassistant.components.light"].ColorMode = types.SimpleNamespace(
    BRIGHTNESS="brightness", COLOR_TEMP="color_temp")

ha_const = sys.modules["homeassistant.const"]
for _key in ("CONF_IP_ADDRESS", "CONF_USERNAME", "CONF_PASSWORD", "CONF_UUID",
             "CONF_SCAN_INTERVAL", "CONF_URL"):
    setattr(ha_const, _key, _key.lower().removeprefix("conf_"))
ha_const.ATTR_STATE = "state"
ha_const.ATTR_UNIT_OF_MEASUREMENT = "unit_of_measurement"
ha_core = sys.modules["homeassistant.core"]
ha_core.callback = lambda func: func
ha_core.CoreState = types.SimpleNamespace(running="running", starting="starting")
sys.modules["homeassistant.helpers.event"].async_track_time_interval = (
    lambda *a, **kw: (lambda: None))
sys.modules["homeassistant.helpers.event"].async_track_time_change = (
    lambda *a, **kw: (lambda: None))

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.const", "bst.controller", "bst.until"):
    _fake(_name)
LOGGER = logging.getLogger("test")
bst_const = sys.modules["bst.const"]
bst_const.LOGGER = LOGGER
bst_const.CONF_SESSION = "session"
bst_const.BRAND_PREFIX = "bestin"
bst_const.FEATURE_STATUS_RETRY_SECONDS = 60
bst_const.READ_BACKOFF_THRESHOLD = 5
bst_const.READ_BACKOFF_SECONDS = 3600
bst_const.DEFAULT_SCAN_INTERVAL = 30
bst_const.V2_USER_AGENT = "test"
bst_const.SMART_HOME_1 = "Smart Home 1.0"
bst_const.UNITE3_VERSION = "BESTIN 3.0"
bst_const.V2_ENERGY_KINDS = ("elec", "water", "gas", "hwater", "heat")
bst_const.V2_ENERGY_COMPLEX_AVG_KINDS = frozenset({"water", "gas", "hwater", "heat"})
for _key, _val in (("SPEED_STR_LOW", "low"), ("SPEED_STR_MEDIUM", "mid"),
                   ("SPEED_STR_HIGH", "high")):
    setattr(bst_const, _key, _val)


@dataclass
class DeviceInfo:
    device_type: str
    name: str
    room: str
    state: Any
    device_id: str


@dataclass
class DeviceProfile:
    enqueue_command: Any
    domain: str
    unique_id: str
    info: DeviceInfo

    def update_callbacks(self):
        pass


bst_const.DeviceInfo = DeviceInfo
bst_const.DeviceProfile = DeviceProfile
bst_const.MAIN_DEVICES = []
bst_const.CENTER_PLATFORM_MAP = {
    "thermostat": "climate", "light": "light", "smartlight": "light", "ventil": "fan",
    "gas": "switch", "electric": "switch", "livinglight": "light",
}
bst_const.CENTER_V2_PLATFORM_MAP = bst_const.CENTER_PLATFORM_MAP
bst_const.UNITE3_PLATFORM_MAP = {
    **bst_const.CENTER_PLATFORM_MAP,
    "mode": "binary_sensor", "sysaircon": "climate", "hybridcooktop": "switch",
    "elevator": "button", "elevator:up": "button",
}
bst_const.PLATFORM_SIGNAL_MAP = {
    p: p for p in ("climate", "light", "fan", "switch", "binary_sensor", "button")}


def _load(modname, filename):
    spec = importlib.util.spec_from_file_location(modname, f"{REPO}/{filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


duty_cycle = _load("bst.duty_cycle", "duty_cycle.py")
center = _load("bst.center", "center.py")
mqtt_ws = _load("bst.mqtt_ws", "mqtt_ws.py")
unite3 = _load("bst.unite3", "unite3.py")
uc = sys.modules["bst.unite3_client"]
center.READ_GAP_SECONDS = 0
center.async_call_later = lambda hass, delay, action: (lambda: None)
renew_timers = []  # [delay, action, cancelled]


def renew_later(hass, delay, action):
    timer = [delay, action, False]
    renew_timers.append(timer)

    def cancel():
        timer[2] = True
    return cancel

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


# ---------------------------------------------------------------- fake server

def ok(body=None):
    return {"header": {"result": True, "error_code": "", "error_text": ""},
            "body": {"isSuccess": True, **(body or {})}}


def err(code, text="", body=None):
    return {"header": {"result": False, "error_code": code, "error_text": text},
            "body": body or {}}


server = {
    "registered": True,
    "already": False,
    "token": "T1",
    "expire_next": set(),  # trcodes that answer COM0004 once
    "thermostat": ["on/23.0/22.5/off/off", "off/20.0/21.0/off/off"],
    "broker": None,
    "publish": None,  # asyncio.Event: the broker publishes once set
}
seen: list[tuple[str, dict, dict]] = []

STATUS = {
    ("smartlight", "1"): [{"unitName": "1", "unitState": "on",
                           "smartlightDimming": "7", "smartlightColor": "3"},
                          {"unitName": "2", "unitState": "off",
                           "smartlightDimming": "", "smartlightColor": ""}],
    ("electric", "1"): [{"unitName": "switch1", "unitState": "unset/on/12/3.4"}],
    ("ventil", "1"): [{"unitName": "ventil", "unitState": "mid"}],
    ("sysaircon", "all"): [{"unitName": "aircon1", "unitState": "on/cool/auto/24/27/x"}],
    ("hybridcooktop", "1"): [{"unitName": "hybrid1", "unitState": "gas/on"}],
    ("mode", "1"): [{"unitName": "mode", "unitState": "normal"}],
}


# Replies from a real 3.0 home (the reporter's probe, iPark, 2026-12-16;
# room names left out). Section 7 runs the 2.0 parsers on them.
REAL_FEATURES = [{'name': 'smartlight', 'quantity': '6', 'option': 'null'}, {'name': 'electric', 'quantity': '6', 'option': 'null'}, {'name': 'hybridcooktop', 'quantity': '1', 'option': 'null'}, {'name': 'ventil', 'quantity': '1', 'option': 'null'}, {'name': 'thermostat', 'quantity': '5', 'option': '0.5'}, {'name': 'sysaircon', 'quantity': '6', 'option': 'null'}, {'name': 'mode', 'quantity': '1', 'option': ''}]
REAL_STATUS = {'smartlight/1': [{'unitList': [{'unitName': '1', 'unitState': 'off', 'smartlightDimming': '10', 'smartlightColor': '1'}, {'unitName': '2', 'unitState': 'off', 'smartlightDimming': 'null', 'smartlightColor': 'null'}]}], 'smartlight/2': [{'unitList': [{'unitName': '1', 'unitState': 'on', 'smartlightDimming': 'null', 'smartlightColor': 'null'}, {'unitName': '2', 'unitState': 'on', 'smartlightDimming': 'null', 'smartlightColor': 'null'}, {'unitName': '3', 'unitState': 'on', 'smartlightDimming': '9', 'smartlightColor': '1'}]}], 'smartlight/3': [{'unitList': [{'unitName': '1', 'unitState': 'off', 'smartlightDimming': '8', 'smartlightColor': '1'}]}], 'smartlight/4': [{'unitList': [{'unitName': '1', 'unitState': 'off', 'smartlightDimming': '9', 'smartlightColor': '7'}]}], 'smartlight/5': [{'unitList': [{'unitName': '1', 'unitState': 'off', 'smartlightDimming': '10', 'smartlightColor': '10'}]}], 'smartlight/6': [{'unitList': [{'unitName': '1', 'unitState': 'off', 'smartlightDimming': '8', 'smartlightColor': '6'}]}], 'electric/1': [{'unitList': [{'unitName': 'switch1', 'unitState': 'unset/on/0.0/0', 'smartlightDimming': '', 'smartlightColor': ''}, {'unitName': 'switch2', 'unitState': 'unset/on/0.0/0', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'electric/2': [{'unitList': [{'unitName': 'switch1', 'unitState': 'unset/on/0.0/4324', 'smartlightDimming': '', 'smartlightColor': ''}, {'unitName': 'switch2', 'unitState': 'unset/off/0.0/0', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'electric/3': [{'unitList': [{'unitName': 'switch1', 'unitState': 'unset/on/3.4/1594', 'smartlightDimming': '', 'smartlightColor': ''}, {'unitName': 'switch2', 'unitState': 'unset/on/4.0/1867', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'electric/4': [{'unitList': [{'unitName': 'switch1', 'unitState': 'unset/on/20.7/6963', 'smartlightDimming': '', 'smartlightColor': ''}, {'unitName': 'switch2', 'unitState': 'unset/on/14.4/5406', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'electric/5': [{'unitList': [{'unitName': 'switch1', 'unitState': 'unset/off/0.0/0', 'smartlightDimming': '', 'smartlightColor': ''}, {'unitName': 'switch2', 'unitState': 'unset/off/0.0/8004', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'electric/6': [{'unitList': [{'unitName': 'switch1', 'unitState': 'unset/on/0.0/0', 'smartlightDimming': '', 'smartlightColor': ''}, {'unitName': 'switch2', 'unitState': 'unset/on/0.0/0', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'hybridcooktop/1': [{'unitList': [{'unitName': 'hybrid1', 'unitState': 'gas/on', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'ventil/1': [{'unitList': [{'unitName': 'ventil', 'unitState': 'off', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'thermostat/1': [{'unitList': [{'unitName': 'room1', 'unitState': 'on/26.0/26.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room2', 'unitState': 'on/25.0/24.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room3', 'unitState': 'off/26.0/27.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room4', 'unitState': 'on/22.0/24.4/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room5', 'unitState': 'on/23.0/24.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'thermostat/2': [{'unitList': [{'unitName': 'room1', 'unitState': 'on/26.0/26.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room2', 'unitState': 'on/25.0/24.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room3', 'unitState': 'off/26.0/27.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room4', 'unitState': 'on/22.0/24.4/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room5', 'unitState': 'on/23.0/24.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'thermostat/3': [{'unitList': [{'unitName': 'room1', 'unitState': 'on/26.0/26.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room2', 'unitState': 'on/25.0/24.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room3', 'unitState': 'off/26.0/27.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room4', 'unitState': 'on/22.0/24.4/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room5', 'unitState': 'on/23.0/24.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'thermostat/4': [{'unitList': [{'unitName': 'room1', 'unitState': 'on/26.0/26.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room2', 'unitState': 'on/25.0/24.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room3', 'unitState': 'off/26.0/27.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room4', 'unitState': 'on/22.0/24.4/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room5', 'unitState': 'on/23.0/24.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'thermostat/5': [{'unitList': [{'unitName': 'room1', 'unitState': 'on/26.0/26.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room2', 'unitState': 'on/25.0/24.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room3', 'unitState': 'off/26.0/27.9/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room4', 'unitState': 'on/22.0/24.4/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}, {'unitList': [{'unitName': 'room5', 'unitState': 'on/23.0/24.2/off/off', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'sysaircon/1': [{'unitList': [{'unitName': '에어컨1', 'unitState': 'off/blow/약/18/24/null', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'sysaircon/2': [{'unitList': [{'unitName': '에어컨2', 'unitState': 'off/dehum/약/24/27/null', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'sysaircon/3': [{'unitList': [{'unitName': '에어컨3', 'unitState': 'off/blow/강/18/26/null', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'sysaircon/4': [{'unitList': [{'unitName': '에어컨4', 'unitState': 'off/blow/강/18/27/null', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'sysaircon/5': [{'unitList': [{'unitName': '에어컨5', 'unitState': 'off/blow/강/18/24/null', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'sysaircon/6': [{'unitList': [{'unitName': '에어컨6', 'unitState': 'off/cool/중/20/23/null', 'smartlightDimming': '', 'smartlightColor': ''}]}], 'mode/1': [{'unitList': [{'unitName': 'null', 'unitState': 'normal', 'smartlightDimming': '', 'smartlightColor': ''}]}]}

async def tr_handler(request):
    trcode = request.match_info["tr"]
    form = await request.post()
    msg = json.loads(form["message"])
    header, body = msg["header"], msg["body"]
    seen.append((trcode, header, body))
    if request.headers.get("User-Agent") != "okhttp/4.12.0":
        return web.json_response(err("UA", "bad agent"))
    if trcode in server["expire_next"]:
        server["expire_next"].discard(trcode)
        return web.json_response(err(f"{trcode}COM0004", "token expired"))
    if trcode == "UNI0001":
        if body["loginPasswd"] == "BUSY":
            return web.json_response(err("UNI0001COM0002", "system error"))
        if body["loginPasswd"] != "ENC":
            return web.json_response(err("UNI0001MES0030", "wrong password"))
        return web.json_response(ok({"mbrBaseInfo": {"mbrId": "M42"},
                                     "tokenInfo": {"tknVal": "a", "refreshTknVal": "b"}}))
    if trcode == "UNI1004":
        if server.get("home_down"):
            return web.json_response(err("UNI1004COM0002", "home server down"))
        if not server["registered"]:
            return web.json_response(ok({"isSuccess": False, "returnMsg": "등록된 장치가 없어요"}))
        server["token"] = "T2" if server["token"] == "T1" else server["token"]
        return web.json_response(ok({"accessToken": server["token"], "siteCode": "S1",
                                     "identifier": "101/202"}))
    if trcode == "UNI9999":
        return web.json_response(ok({"siteInfoList": [
            {"code": "S1", "name": "Test Park", "location": "Seoul",
             "url": "https://s1", "version": "3"}, {"name": "no code"}]}))
    if trcode == "UNI1002":
        if server["already"]:
            return web.json_response(ok({"isSuccess": False, "returnMsg": "이미 등록되어 있어요"}))
        return web.json_response(ok({"transaction": "TX9"}))
    if trcode == "UNI1003":
        if body["password"] != "123456":
            return web.json_response(err("UNI1003E", "wrong code"))
        server["registered"] = True
        return web.json_response(ok())
    if trcode == "UNI0030":
        return web.json_response(ok())
    if trcode == "UNI2002" and server.get("real"):
        return web.json_response(ok({"features": REAL_FEATURES}))
    if trcode == "UNI2003" and server.get("real"):
        rooms = REAL_STATUS.get(f"{body['featureName']}/{body['featureId']}")
        if (body["featureName"], body["featureId"]) == ("sysaircon", "all"):
            # As recorded: one room that lists every AC in order.
            rooms = [{"roomMode": "", "roomName": "", "unitList": [
                REAL_STATUS[f"sysaircon/{i}"][0]["unitList"][0] for i in range(1, 7)]}]
        if rooms is None:
            return web.json_response(ok({"isSuccess": False, "roomList": []}))
        return web.json_response(ok({"isSuccess": True, "returnMsg": "", "roomList": rooms}))
    if trcode == "UNI2002":
        return web.json_response(ok({"features": [
            {"name": "smartlight", "quantity": 1, "option": "null"},
            {"name": "thermostat", "quantity": 2, "option": "1"},
            {"name": "electric", "quantity": 1},
            {"name": "ventil", "quantity": 1},
            {"name": "sysaircon", "quantity": 1},
            {"name": "hybridcooktop", "quantity": 1},
            {"name": "mode", "quantity": 1},
            {"name": "lgthinq", "quantity": 3},
            {"name": "gas", "quantity": 0},
        ]}))
    if trcode == "UNI2003":
        name, fid = body["featureName"], body["featureId"]
        if name == "thermostat":
            units = [{"unitName": f"room{i + 1}", "unitState": s}
                     for i, s in enumerate(server["thermostat"])]
        else:
            units = STATUS.get((name, fid))
        if units is None:
            return web.json_response(err("UNI2003E", "no such device"))
        return web.json_response(ok({"roomList": [{"unitList": units}]}))
    if trcode == "UNI2004":
        if body["featureName"] == "ventil":
            return web.json_response(err("UNI2004E", "deny"))
        return web.json_response(ok())
    if trcode == "UNI2201":
        return web.json_response(ok())
    if trcode == "UNI1208":
        return web.json_response(ok({"ip": "127.0.0.1", "webport": request.url.port,
                                     "userName": "mq", "password": "pw"}))
    return web.json_response(err("UNKNOWN", trcode))


async def broker_handler(request):
    """A fake MQTT broker on a websocket: CONNACK, SUBACK, then one PUBLISH."""
    ws = web.WebSocketResponse(protocols=("mqtt",))
    await ws.prepare(request)
    b = server["broker"] = {"protocol": ws.ws_protocol, "packets": []}
    buf = bytearray()
    async for msg in ws:
        if msg.type != WSMsgType.BINARY:
            continue
        buf.extend(msg.data)
        for first, body in mqtt_ws.split_packets(buf):
            b["packets"].append((first, body))
            kind = first >> 4
            if kind == 1:
                await ws.send_bytes(b"\x20\x02\x00\x00")
            elif kind == 8:
                pid = body[:2]
                topic_len = struct.unpack("!H", body[2:4])[0]
                b["topic"] = body[4:4 + topic_len].decode()
                await ws.send_bytes(b"\x90\x03" + pid + b"\x01")
                await server["publish"].wait()
                topic = mqtt_ws._utf8(b["topic"])
                for i, payload in enumerate((b"thermostat_1_2_on/25.0/21.0/off/off",
                                             b"smartlight_1_2_on/5/2",
                                             b"sysaircon_1_1_off/cool/auto/22/26/x",
                                             b"not a message")):
                    await ws.send_bytes(mqtt_ws._packet(
                        0x32, topic + struct.pack("!H", 10 + i) + payload))
    return ws


async def silent_broker(request):
    """Answers CONNECT and SUBSCRIBE, then never replies again (a dead link)."""
    ws = web.WebSocketResponse(protocols=("mqtt",))
    await ws.prepare(request)
    buf = bytearray()
    async for msg in ws:
        buf.extend(msg.data)
        for first, body in mqtt_ws.split_packets(buf):
            if first >> 4 == 1:
                await ws.send_bytes(b"\x20\x02\x00\x00")
            elif first >> 4 == 8:
                await ws.send_bytes(b"\x90\x03" + body[:2] + b"\x01")
    return ws


class Hass:
    state = "running"
    states = types.SimpleNamespace(get=lambda entity_id: None)
    loop = property(lambda self: asyncio.get_running_loop())

    def create_task(self, coro):
        return asyncio.ensure_future(coro)

    async_create_task = create_task

    def async_create_background_task(self, coro, name):
        return asyncio.ensure_future(coro)


def bodies(trcode):
    return [b for t, _h, b in seen if t == trcode]


def headers(trcode):
    return [h for t, h, _b in seen if t == trcode]


async def main():
    app = web.Application()
    app.router.add_post("/hdc-unite/{tr}.json", tr_handler)
    app.router.add_get("/mqtt", broker_handler)
    app.router.add_get("/silent", silent_broker)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}/hdc-unite"
    server["publish"] = asyncio.Event()

    import aiohttp

    # --- 1. tablet login, both apps ---------------------------------------
    async with aiohttp.ClientSession() as session:
        for vendor, app_type, has_iv, info in (("bestin", "bhpad", True, ""),
                                               ("ipark", "ihpad", False, "undefined/undefined")):
            seen.clear()
            c = uc.Unite3Client(session, vendor, "andbz_x", server=base)
            check(f"{vendor}: header before login", c.header("UNI2002")["info_text"], info)
            await c.account_login("user", "ENC")
            h, b = headers("UNI0001")[0], bodies("UNI0001")[0]
            check(f"{vendor}: UNI0001 appType", (h["appType"], h["appVendor"]), (app_type, app_type))
            check(f"{vendor}: UNI0001 own header has no token", "access_token" in h, False)
            check(f"{vendor}: iv sent", "iv" in b, has_iv)
            check(f"{vendor}: uuid is the device id", b["connInfo"]["uuidVal"], "andbz_x")
            check(f"{vendor}: authorization", c.auth, f"{vendor}_M42_TABLET")
            await c.home_login()
            h, b = headers("UNI1004")[0], bodies("UNI1004")[0]
            check(f"{vendor}: UNI1004 header", (h["authorization"], h["info_text"], h["uniteDiv"]),
                  (f"{vendor}_M42_TABLET", "", ""))
            check(f"{vendor}: UNI1004 body", b, {"pushToken": "", "vendor": vendor, "mbrId": "M42"})
            h = c.header("UNI2003")
            check(f"{vendor}: header after login", (h["info_text"], h["access_token"], "pageId" in h),
                  ("S1/101/202", server["token"], False))
            await c.features()
            h = headers("UNI2002")[0]
            check(f"{vendor}: UNI2002 reduced header has no tknVal", "tknVal" in h, False)
        try:
            await uc.Unite3Client(session, "ipark", "d", server=base).account_login("u", "bad")
            check("wrong password raises", False, True)
        except uc.Unite3AuthError as ex:
            check("wrong password raises Unite3AuthError", "wrong password" in str(ex), True)
        try:
            await uc.Unite3Client(session, "ipark", "d", server=base).account_login("u", "BUSY")
            check("server error raises", False, True)
        except uc.Unite3AuthError:
            check("a server error is not a refused login (it is retried)", False, True)
        except uc.Unite3Error:
            check("a server error is not a refused login (it is retried)", True, True)

        # --- 2. registration ----------------------------------------------
        seen.clear()
        server["registered"] = False
        c = uc.Unite3Client(session, "ipark", "andbz_y", server=base)
        await c.account_login("user", "ENC")
        try:
            await c.home_login()
            check("unregistered home login raises", False, True)
        except uc.Unite3NeedsRegistration:
            check("unregistered home login raises Unite3NeedsRegistration", True, True)
        sites = await c.complexes()
        check("complex list drops rows without a code", [s["code"] for s in sites], ["S1"])
        server["already"] = True
        try:
            await c.request_code(sites[0], "101", "202")
            check("already registered raises", False, True)
        except uc.Unite3AlreadyRegistered:
            check("already registered raises Unite3AlreadyRegistered", True, True)
        server["already"] = False
        tx = await c.request_code(sites[0], "101", "202")
        check("UNI1002 returns the transaction", tx, "TX9")
        check("UNI1002 body", bodies("UNI1002")[-1],
              {"alias": "HA", "identifier": "101/202", "site": "S1"})
        check("UNI1002 uniteDiv is the site version", headers("UNI1002")[-1]["uniteDiv"], "3")
        try:
            await c.verify_code(sites[0], "101", "202", "000000", tx)
            check("wrong code raises", False, True)
        except uc.Unite3Error:
            check("wrong code raises Unite3Error", True, True)
        await c.verify_code(sites[0], "101", "202", "123456", tx)
        b = bodies("UNI1003")[-1]
        check("UNI1003 body", (b["mbrId"], b["vendor"], b["password"], b["transaction"],
                               b["device_type"], b["site_name"]),
              ("M42", "ipark", "123456", "TX9", "Tablet", "Test Park"))
        check("UNI0030 follows", bodies("UNI0030")[-1],
              {"bldgZonNm": "Test Park", "dong": "101", "ho": "202", "mbrId": "M42"})
        check("unite_div taken from the site", c.unite_div, "3")
        await c.home_login()
        check("home login works after registration", c.identifier, "101/202")
        check("UNI1112 (reset) never sent", [t for t, _h, _b in seen if t == "UNI1112"], [])

        # --- 2b. phone route: the phone app's headers, same bodies -----------
        for key, vendor, app_type, app_vendor, ver in (
                ("bestin_phone", "bestin", "bstin", "bestin", "2.0.7_8.45"),
                ("ipark_phone", "ipark", "ipark", "ipark", "2.0.17_15.93")):
            seen.clear()
            server["registered"] = False
            c = uc.Unite3Client(session, key, "andbz_p", server=base)
            check(f"{key}: header before login", c.header("UNI2002")["info_text"],
                  "undefined/undefined")
            await c.account_login("user", "ENC")
            h, b = headers("UNI0001")[0], bodies("UNI0001")[0]
            check(f"{key}: UNI0001 app fields", (h["appType"], h["appVendor"], h["pageId"]),
                  (app_type, app_vendor, "LO0020"))
            check(f"{key}: iv sent", "iv" in b, True)
            check(f"{key}: app version", b["connInfo"]["appVerVal"], ver)
            check(f"{key}: authorization", c.auth, f"{vendor}_M42_PHONE")
            try:
                await c.home_login()
                check(f"{key}: unregistered home login raises", False, True)
            except uc.Unite3NeedsRegistration:
                check(f"{key}: unregistered home login raises", True, True)
            h, b = headers("UNI1004")[0], bodies("UNI1004")[0]
            check(f"{key}: UNI1004", (h["authorization"], h["pageId"], b["vendor"]),
                  (f"{vendor}_M42_PHONE", "LO0021", vendor))
            sites = await c.complexes()
            check(f"{key}: UNI9999 asks for the phone list", bodies("UNI9999")[-1],
                  {"device_type": "phone", "vendor": vendor})
            check(f"{key}: UNI9999 pageId", headers("UNI9999")[-1]["pageId"], "LO0015")
            tx = await c.request_code(sites[0], "101", "202")
            check(f"{key}: UNI1002 body unchanged", bodies("UNI1002")[-1],
                  {"alias": "HA", "identifier": "101/202", "site": "S1"})
            await c.verify_code(sites[0], "101", "202", "123456", tx)
            b, h = bodies("UNI1003")[-1], headers("UNI1003")[-1]
            check(f"{key}: UNI1003", (b["vendor"], b["device_type"], b["app_ver"], h["pageId"]),
                  (vendor, "Phone", ver.split("_")[0], "LO0015"))
            check(f"{key}: UNI0030 pageId", headers("UNI0030")[-1]["pageId"], "LO0015")
            await c.home_login()
            h = c.header("UNI2003")
            check(f"{key}: header after login",
                  (h["info_text"], h["appType"], h["appVendor"], h["pageId"]),
                  ("S1/101/202", app_type, app_vendor, "HM0010"))
            await c.features()
            check(f"{key}: UNI2002 reduced header gets a pageId",
                  (headers("UNI2002")[0]["pageId"], "tknVal" in headers("UNI2002")[0]),
                  ("LO0021", False))
            check(f"{key}: UNI1112 (reset) never sent",
                  [t for t, _h, _b in seen if t == "UNI1112"], [])
        server["registered"] = True
        check("tablet headers keep their key order",
              list(uc.Unite3Client(session, "bestin", "d").header("UNI2003")),
              ["result", "error_code", "error_text", "message_version", "login_session_id",
               "trcode", "info_text", "authorization", "access_token", "appType",
               "refreshTknVal", "tknVal", "appVendor", "uniteDiv"])

    # --- 3. reads through the 2.0 code -------------------------------------
    added = []

    class Entry:
        entry_id = "e1"
        data = {"unite3": {"vendor": "ipark", "login_id": "user", "password_enc": "ENC",
                           "device_id": "andbz_z", "unite_div": "3"}}
        options = {}

    api = unite3.BestinUnite3API(Hass(), Entry(), {}, "hub",
                                 lambda signal, device: added.append(device.unique_id))
    api.client.server = base
    seen.clear()
    server["token"] = "T1"
    await api.start()
    await asyncio.sleep(0.3)

    def state(device_id):
        d = api.devices.get(device_id)
        return d.info.state if d else "missing"

    check("elevator buttons made", sorted(k for k in api.devices if "elevator" in k),
          ["bestin_elevator_1_1", "bestin_elevator_1_up"])
    check("unsupported feature noted", sorted(api.unsupported), ["lgthinq"])
    check("smartlight 1 on, dimming 7, color 3", state("bestin_smartlight_1_1"),
          {"state": True, "brightness": 7, "color_temp": 3})
    check("smartlight 2 off, no dimming", state("bestin_smartlight_1_2"),
          {"state": False, "brightness": None, "color_temp": None})
    check("electric outlet on", state("bestin_electric_1_1"), True)
    check("electric standby cut unset", state("bestin_electric_1_standbycut_1"), False)
    def speed():
        v = state("bestin_ventil_1")
        return [x for x in v.values() if x in ("off", "low", "mid", "high")] if isinstance(v, dict) else v

    check("ventil mid", speed(), ["mid"])
    check("AC parsed", state("bestin_sysaircon_1"),
          {"power": True, "mode": "cool", "fan": "auto", "target": 24.0, "current": 27.0})
    check("cooktop open", state("bestin_hybridcooktop_1"), True)
    check("away mode off as a bool", state("bestin_mode_1"), False)
    therm_reads = [b for b in bodies("UNI2003") if b["featureName"] == "thermostat"]
    check("both rooms from one thermostat read", len(therm_reads), 1)
    check("thermostat read is featureId 1", therm_reads[0]["featureId"], "1")
    check("thermostat rooms made", sorted(k for k in api.devices if "thermostat" in k),
          ["bestin_thermostat_1", "bestin_thermostat_2"])
    check("thermostat step from option", api.thermostat_step, 1.0)
    check("3.0 rooms duty cycle (division set)", api.duty_capable, True)
    check("3.0 duty room type", api._room_type, "thermostat")
    check("UNI2003 body site/identifier", (bodies("UNI2003")[0]["site"],
                                            bodies("UNI2003")[0]["identifier"]), ("S1", "101/202"))
    check("UNI2003 header carries the token", headers("UNI2003")[0]["access_token"], "T2")

    # --- 4. controls --------------------------------------------------------
    seen.clear()
    await api.request_feature_command("thermostat", 2, "room2", "on/23.4")
    check("thermostat control body", bodies("UNI2004")[-1],
          {"featureId": "1", "featureName": "thermostat", "isAll": "N", "mode": "",
           "unitName": "room2", "unitState": "on/23"})
    check("thermostat read again after the control (cache dropped)",
          len([b for b in bodies("UNI2003") if b["featureName"] == "thermostat"]), 1)
    seen.clear()
    await api.request_feature_command("smartlight", 1, "light_1",
                                      {"state": "on", "dimming": "5", "color": "2"})
    check("smartlight control sends dimming and color", bodies("UNI2004")[-1],
          {"featureId": "1", "featureName": "smartlight", "isAll": "N", "mode": "",
           "unitName": "1", "unitState": "on", "dimming": "5", "color": "2"})
    seen.clear()
    known = api.light_levels[(1, "1")]
    await api.request_feature_command("smartlight", 1, "light_1",
                                      {"state": "off", "dimming": "null", "color": "null"})
    check("plain off sends the light's known level, as the Pad does",
          (bodies("UNI2004")[-1]["dimming"], bodies("UNI2004")[-1]["color"]), known)
    check("known level is a real one", known[0] != "null", True)
    await api.request_feature_command("smartlight", 1, "light_2",
                                      {"state": "on", "dimming": "null", "color": "null"})
    check("a light without dimming sends null", (bodies("UNI2004")[-1]["unitName"],
          bodies("UNI2004")[-1]["dimming"], bodies("UNI2004")[-1]["color"]), ("2", "null", "null"))
    await api.request_feature_command("smartlight", 1, "light_1",
                                      {"state": "on", "dimming": "0", "color": "4"})
    check("dimming 0 becomes the lowest level 1", (bodies("UNI2004")[-1]["dimming"],
          bodies("UNI2004")[-1]["color"]), ("1", "4"))
    seen.clear()
    await api.request_feature_command("hybridcooktop", 1, "1", "on")
    check("cooktop cannot be opened", bodies("UNI2004"), [])
    await api.request_feature_command("hybridcooktop", 1, "1", "off")
    check("cooktop close body", (bodies("UNI2004")[-1]["unitName"],
                                 bodies("UNI2004")[-1]["unitState"]), ("hybrid1", "off"))
    seen.clear()
    await api.enqueue_command("bestin_sysaircon_1", None, target=31.6)
    check("AC setpoint clamped, other fields kept", bodies("UNI2004")[-1]["unitState"],
          "on/cool/auto/30/27")
    await api.enqueue_command("bestin_sysaircon_1", None, power=False)
    check("AC power off", (bodies("UNI2004")[-1]["unitName"], bodies("UNI2004")[-1]["unitState"]),
          ("aircon1", "off/cool/auto/24/27"))
    resp = await api._put_feature("ventil", 1, {"unit": "ventil", "state": "high"})
    check("deny reply gets the remote-control hint", "remote control setting" in resp["reason"], True)
    seen.clear()
    await api.elevator_call_request("down")
    check("elevator body", bodies("UNI2201"), [{"dirType": "down"}])

    # --- 5. COM0004 renewal ---------------------------------------------------
    seen.clear()
    server["token"] = "T2"
    server["expire_next"] = {"UNI2003"}
    api.client.token = "OLD"
    api._thermostat_reply = None
    await api.fetch_feature_status("electric", 1)
    check("expired token: UNI1004 then the read again",
          [t for t, _h, _b in seen], ["UNI2003", "UNI1004", "UNI2003"])
    check("resent with the new token", headers("UNI2003")[-1]["access_token"], "T2")
    check("renewal counted", api.renewals, 1)

    # --- 6. MQTT --------------------------------------------------------------
    server["publish"].set()
    await asyncio.sleep(0.3)
    b = server["broker"]
    check("broker saw the mqtt subprotocol", b and b["protocol"], "mqtt")
    if b:
        kinds = [first >> 4 for first, _ in b["packets"]]
        check("CONNECT, SUBSCRIBE, then PUBACKs", kinds[:2], [1, 8])
        check("three PUBACKs (the bad payload too)", sorted(
            struct.unpack("!H", body)[0] for first, body in b["packets"] if first >> 4 == 4),
            [10, 11, 12, 13])
        check("subscribed topic", b.get("topic"), "/hdc/status/S1/101/202")
        connect = b["packets"][0][1]
        check("client id", b"hdcUnite-andbz_z" in connect, True)
        check("broker login sent", b"mq" in connect and b"pw" in connect, True)
    check("MQTT connected", (api.mqtt.connected, api.mqtt.messages), (True, 4))
    check("MQTT thermostat room2 target 25", (state("bestin_thermostat_2") or {}).get(
        "set_temperature") if isinstance(state("bestin_thermostat_2"), dict) else None, 25.0)
    check("MQTT smartlight 2 on at 5/2", state("bestin_smartlight_1_2"),
          {"state": True, "brightness": 5, "color_temp": 2})
    check("MQTT AC off", (state("bestin_sysaircon_1") or {}).get("power"), False)
    api._on_mqtt("electric_1_1_set/off/0/1")
    check("MQTT electric outlet off", state("bestin_electric_1_1"), False)
    api._on_mqtt("hybridcooktop_1_1_gas/off")
    check("MQTT cooktop closed", state("bestin_hybridcooktop_1"), False)
    api._on_mqtt("mode_1_1_unoccupied")
    check("MQTT away mode on", state("bestin_mode_1"), True)
    api._on_mqtt("ventil_1_1_on/high")
    check("MQTT ventil high", speed(), ["high"])
    api._on_mqtt("gas_1_1_open")  # not in this home's list: ignored
    check("MQTT for a feature not in the list is ignored", "bestin_gas_1_1" in api.devices, False)
    snap_mqtt = api.diagnostics_snapshot()["mqtt"]
    check("diagnostics show MQTT", (snap_mqtt["connected"], snap_mqtt["last_by_type"]["mode"]),
          (True, "unoccupied"))

    # packet helpers
    buf = bytearray(mqtt_ws._packet(0x30, b"x" * 200) + b"\x20")
    packets = mqtt_ws.split_packets(buf)
    check("long remaining length parsed", [(f, len(p)) for f, p in packets], [(0x30, 200)])
    check("partial packet left in the buffer", bytes(buf), b"\x20")
    topic, payload, qos, pid = mqtt_ws.parse_publish(
        0x30, mqtt_ws._utf8("t/x") + b"hello")
    check("qos0 publish parsed", (topic, payload, qos, pid), ("t/x", b"hello", 0, None))

    # --- 7. outages (2.0 lessons: no stale states, one log line per outage) ---
    records = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(record)

    grab = Grab(logging.DEBUG)
    LOGGER.addHandler(grab)
    LOGGER.setLevel(logging.DEBUG)

    def logged(level, text):
        return len([r for r in records if r.levelno == level and text in r.getMessage()])

    good = api.client.server
    api.client.server = "http://127.0.0.1:1/hdc-unite"
    try:
        await api.client.tr("UNI2002")
    except uc.Unite3Error:
        pass
    check("no reply starts the outage clock", api.client.down_since is not None, True)
    api.client.server = good
    await api.client.tr("UNI2002")
    check("any reply ends it", api.client.down_since, None)

    api.mqtt.connected = False
    api.client.down_since = time.monotonic() - 10
    api._check_server()
    check("short outage: still available", api.server_available, True)
    api.client.down_since = time.monotonic() - unite3.OUTAGE_GRACE_SECONDS - 1
    api.mqtt.connected = True
    api._check_server()
    check("MQTT up: still available", api.server_available, True)
    api.mqtt.connected = False
    api._check_server()
    api._check_server()
    check("long outage: unavailable, counted once", (api.server_available, api.outages), (False, 1))
    check("one warning for the outage", logged(logging.WARNING, "marking entities unavailable"), 1)
    seen.clear()
    api._last_refresh = 0.0
    api.client.down_since = None
    api._check_server()
    await asyncio.sleep(0.5)
    check("recovered: available again", api.server_available, True)
    check("recovered: states read again", len(bodies("UNI2003")) > 0, True)
    seen.clear()
    api._refresh_soon()
    await asyncio.sleep(0.2)
    check("a second re-read right after is skipped", bodies("UNI2003"), [])

    # A failing renewal: one error, no read or login until the wait is over,
    # and no password login when the registration is gone.
    def sent(trcode):
        return len(bodies(trcode))

    async def fire():
        renew_timers[-1][1](None)
        await asyncio.sleep(0.3)

    async def expired_reads(n):
        for _ in range(n):
            server["expire_next"] = {"UNI2003"}
            await api.fetch_feature_status("electric", 1)

    unite3.async_call_later = renew_later
    records.clear()
    seen.clear()
    server["registered"] = False
    api.client.token = "OLD"
    await expired_reads(3)
    check("failing renewal: one error", logged(logging.ERROR, "could not renew"), 1)
    check("error says the registration is gone", logged(logging.ERROR, "registration is gone"), 1)
    check("registration gone: one try, no password login",
          (sent("UNI2003"), sent("UNI1004"), sent("UNI0001")), (1, 1, 0))
    check("next try in 1 min", [t[0] for t in renew_timers], [60])
    await fire()
    await fire()
    check("then every 5 min", [t[0] for t in renew_timers], [60, 300, 300])
    check("still no password login", (sent("UNI1004"), sent("UNI0001")), (3, 0))
    server["registered"] = True
    server["expire_next"] = set()
    api._last_refresh = 0.0
    seen.clear()
    await fire()
    check("renewal works again: noted once", logged(logging.INFO, "login renewed again"), 1)
    check("states read again after it", sent("UNI2003") > 0, True)

    # Home server down, login server up: the password goes out once.
    renew_timers.clear()
    seen.clear()
    server["home_down"] = True
    api.client.token = "OLD"
    api._password_login_at -= unite3.PASSWORD_LOGIN_GAP_SECONDS  # an hour since the start
    await expired_reads(6)
    for _ in range(5):
        await fire()
    check("home server down: one password login in 6 reads and 5 retries", sent("UNI0001"), 1)
    api._password_login_at -= unite3.PASSWORD_LOGIN_GAP_SECONDS
    await fire()
    await fire()
    check("an hour later: one more", sent("UNI0001"), 2)
    server["home_down"] = False
    server["expire_next"] = set()
    await fire()
    seen.clear()
    await api.fetch_feature_status("electric", 1)
    check("back to normal: reads go straight out", [t for t, _h, _b in seen], ["UNI2003"])

    # HA's setup retries make a new gateway each time: one password login too.
    server["home_down"] = True
    seen.clear()
    for _ in range(4):
        again = unite3.BestinUnite3API(Hass(), Entry(), {}, "hub", lambda signal, device: None)
        again.client.server = base
        try:
            await again._login()
        except uc.Unite3Error:
            pass
    check("setup retries: one password login", (sent("UNI0001"), sent("UNI1004")), (1, 4))
    server["home_down"] = False
    again = unite3.BestinUnite3API(Hass(), Entry(), {}, "hub", lambda signal, device: None)
    again.client.server = base
    await again._login()
    check("setup works after it", (again.client.identifier, sent("UNI0001"), unite3._SIGNED_IN),
          ("101/202", 1, {}))
    api.client.token = "OLD"
    server["home_down"] = True
    await expired_reads(1)
    server["home_down"] = False
    server["expire_next"] = set()
    pending = renew_timers[-1]

    await api.stop()
    check("MQTT stopped", api.mqtt._task, None)
    check("stop cancels the renewal retry", pending[2], True)
    timers = len(renew_timers)

    async def cut_off():
        raise uc.Unite3Error("connection closed")  # stop closes the session mid-call

    api.client.home_login = cut_off
    api._renew_after = 0.0
    try:
        await api._renew(api.client.token)
    except uc.Unite3Error:
        pass
    check("a renewal that fails after stop sets no retry", len(renew_timers), timers)
    unite3._SIGNED_IN.clear()

    # A broker that stops answering pings is dropped, not waited on forever.
    async def silent_info():
        return f"ws://127.0.0.1:{port}/silent", "u", "p"

    keep = mqtt_ws.KEEPALIVE
    mqtt_ws.KEEPALIVE = 1
    try:
        async with aiohttp.ClientSession() as s2:
            m = mqtt_ws.MqttWebSocket(s2, silent_info, "c", "t", lambda p: None)
            try:
                await asyncio.wait_for(m._session_once(), 10)
                check("dead link detected", "returned", "raised")
            except ConnectionError as ex:
                check("dead link detected", str(ex), "no reply from the broker")
            except asyncio.TimeoutError:
                check("dead link detected", "hung", "raised")
    finally:
        mqtt_ws.KEEPALIVE = keep

    # MQTT outage: one warning, retries at debug; a reconnect reads states again.
    async def no_broker():
        raise ConnectionError("broker down")

    keep = (mqtt_ws.RECONNECT_MIN, mqtt_ws.RECONNECT_MAX)
    mqtt_ws.RECONNECT_MIN, mqtt_ws.RECONNECT_MAX = 0.01, 0.02
    records.clear()
    try:
        async with aiohttp.ClientSession() as s3:
            m = mqtt_ws.MqttWebSocket(s3, no_broker, "c", "t", lambda p: None)
            m.connects = 1  # it had been up
            task = asyncio.ensure_future(m._run())
            await asyncio.sleep(0.3)
            task.cancel()
            check("MQTT outage: one warning", logged(logging.WARNING, "broker down"), 1)
            check("MQTT outage: retries at debug", logged(logging.DEBUG, "broker down") > 2, True)

            async def broker_info():
                return f"ws://127.0.0.1:{port}/mqtt", "u", "p"

            again = []
            m2 = mqtt_ws.MqttWebSocket(s3, broker_info, "c", "t", lambda p: None,
                                       lambda: again.append(1))
            m2.connects, m2._failing = 1, True
            task = asyncio.ensure_future(m2._session_once())
            await asyncio.sleep(0.3)
            task.cancel()
            check("reconnect calls back for a re-read", (again, m2._failing), ([1], False))
    finally:
        mqtt_ws.RECONNECT_MIN, mqtt_ws.RECONNECT_MAX = keep
    LOGGER.removeHandler(grab)

    # --- 7. a real 3.0 home's replies ---------------------------------------
    server["real"] = True
    server["token"] = "T1"
    # The probe masked the room names ("가가", "가가9", "9"); these stand in.
    REAL_STATUS["smartlight/1"][0]["roomName"] = "거실"
    REAL_STATUS["electric/2"][0]["roomName"] = "침실1"
    REAL_STATUS["hybridcooktop/1"][0]["roomName"] = "9"
    REAL_STATUS["ventil/1"][0]["roomName"] = ""
    for i, room in enumerate(REAL_STATUS["thermostat/1"]):
        room["roomName"] = ["거실", "침실1", "", "침실3", "침실4"][i]
    real = unite3.BestinUnite3API(Hass(), Entry(), {}, "hub", lambda signal, device: None)
    real.client.server = base
    await real._login()
    await real._v2_device_status()
    await asyncio.sleep(0.3)
    def rstate(device_id):
        d = real.devices.get(device_id)
        return d.info.state if d else "missing"

    def kinds(kind):
        return sorted(k for k in real.devices if k.startswith(f"bestin_{kind}_"))

    check("real: 6 light groups, 9 lights", len(kinds("smartlight")), 9)
    check("real: light with level", rstate("bestin_smartlight_4_1"),
          {"state": False, "brightness": 9, "color_temp": 7})
    check("real: on/off light without level", rstate("bestin_smartlight_2_1"),
          {"state": True, "brightness": None, "color_temp": None})
    check("real: 12 outlets", len([k for k in kinds("electric") if "standbycut" not in k and "powercons" not in k]), 12)
    check("real: outlet 2-2 off", rstate("bestin_electric_2_2"), False)
    check("real: 5 thermostat rooms", kinds("thermostat"),
          [f"bestin_thermostat_{i}" for i in range(1, 6)])
    t3 = rstate("bestin_thermostat_3")
    check("real: room 3 off at 26.0, 27.9 now",
          (getattr(t3["hvac_mode"], "value", t3["hvac_mode"]), t3["set_temperature"], t3["current_temperature"]),
          ("off", 26.0, 27.9))
    check("real: half-degree step from option 0.5", real.thermostat_step, 0.5)
    check("real: rooms duty cycle", real.duty_capable, True)
    check("real: 6 ACs", len(kinds("sysaircon")), 6)
    check("real: ACs keep the app's numbering", [
        (rstate(f"bestin_sysaircon_{i}")["mode"], rstate(f"bestin_sysaircon_{i}")["current"])
        for i in range(1, 7)],
        [("blow", 24.0), ("dehum", 27.0), ("blow", 26.0), ("blow", 27.0), ("blow", 24.0), ("cool", 23.0)])

    def ac_reads():
        return [b["featureId"] for b in bodies("UNI2003") if b["featureName"] == "sysaircon"]

    real._grouped.clear()
    seen.clear()
    await real._v2_device_status()
    check("real: one read for all 6 ACs", ac_reads(), ["all"])
    await real.fetch_feature_status("sysaircon", 2, None)
    check("real: a read right after shares it", ac_reads(), ["all"])
    real._on_mqtt("sysaircon_2_1_on/cool/강/22/26/null")
    await real.fetch_feature_status("sysaircon", 2, None)
    check("real: read again after an MQTT change", ac_reads(), ["all", "all"])
    await real.request_feature_command("sysaircon", 2, "에어컨2", "on/cool/강/22/26")
    check("real: read again after a command", ac_reads(), ["all", "all", "all"])
    check("real: AC 6 (Korean fan speed kept)", rstate("bestin_sysaircon_6"),
          {"power": False, "mode": "cool", "fan": "중", "target": 20.0, "current": 23.0})
    check("real: away mode normal", rstate("bestin_mode_1"), False)
    check("real: cooktop", rstate("bestin_hybridcooktop_1"), True)

    def rname(device_id):
        d = real.devices.get(device_id)
        return d.info.name if d else "missing"

    check("real names: light units take the room name",
          (rname("bestin_smartlight_1_1"), rname("bestin_smartlight_1_2")), ("거실 1", "거실 2"))
    check("real names: unnamed room keeps its number", rname("bestin_smartlight_2_1"), "2 1")
    check("real names: outlet and its standby cut",
          (rname("bestin_electric_2_1"), rname("bestin_electric_2_standbycut_1")),
          ("침실1 1", "침실1 standbycut 1"))
    check("real names: thermostat rooms",
          [rname(f"bestin_thermostat_{i}") for i in range(1, 6)],
          ["거실", "침실1", "3", "침실3", "침실4"])
    check("real names: a bare number is not a name", rname("bestin_hybridcooktop_1"), "1")
    check("real names: not renamed twice", (real.set_device("thermostat", 1, None, rstate("bestin_thermostat_1")),
                                            rname("bestin_thermostat_1"))[1], "거실")

    # The probe's MQTT messages, as they arrived.
    for payload in ("smartlight_4_1_on/9/7", "thermostat_1_3_on/26.5/27.8/off/off",
                    "ventil_1_null_on/mid/normal", "electric_6_1_unset/off",
                    "sensor_1_null_detect/normal/detect/not_use/not_use/normal/normal/normal"):
        real._on_mqtt(payload)
    check("real MQTT: light 4 on at 9", rstate("bestin_smartlight_4_1"),
          {"state": True, "brightness": 9, "color_temp": 7})
    t3 = rstate("bestin_thermostat_3")
    check("real MQTT: room 3 on at 26.5",
          (getattr(t3["hvac_mode"], "value", t3["hvac_mode"]), t3["set_temperature"]), ("heat", 26.5))
    check("real MQTT: other rooms untouched", rstate("bestin_thermostat_1")["set_temperature"], 26.0)
    v = rstate("bestin_ventil_1")
    check("real MQTT: fan mid", [x for x in v.values() if x in ("off", "low", "mid", "high")], ["mid"])
    check("real MQTT: outlet 6-1 off", rstate("bestin_electric_6_1"), False)
    real._on_mqtt("ventil_1_null_off/unknown/unknown")
    v = rstate("bestin_ventil_1")
    check("real MQTT: fan off", [x for x in v.values() if x in ("off", "low", "mid", "high")], ["off"])

    # Controls in the probe's own UNI2004 shapes.
    seen.clear()
    await real.request_feature_command("thermostat", 3, "room3", "on/26.4")
    check("real: half degrees sent", bodies("UNI2004")[-1]["unitState"], "on/26.5")
    await real.enqueue_command("bestin_sysaircon_6", None, power=True)
    check("real: AC power keeps the 5 fields the app sends", bodies("UNI2004")[-1],
          {"featureId": "6", "featureName": "sysaircon", "isAll": "N", "mode": "",
           "unitName": "에어컨6", "unitState": "on/cool/중/20/23"})
    # The probe's light, outlet and fan bodies, sent the way the entities send them.
    real._on_mqtt("smartlight_1_1_off/10/1")
    seen.clear()
    await real.enqueue_command("bestin_smartlight_1_1", None, switch={"state": "on", "dimming": "null", "color": "null"})
    check("real: light on, as the probe sent it", bodies("UNI2004")[-1],
          {"featureId": "1", "featureName": "smartlight", "isAll": "N", "mode": "",
           "unitName": "1", "unitState": "on", "dimming": "10", "color": "1"})
    seen.clear()
    await real.enqueue_command("bestin_electric_6_1", None, switch="off")
    check("real: outlet off, as the probe sent it", bodies("UNI2004")[-1],
          {"featureId": "6", "featureName": "electric", "isAll": "N", "mode": "",
           "unitName": "switch1", "unitState": "off"})
    seen.clear()
    await real.enqueue_command("bestin_ventil_1", None, set_percentage="low")
    check("real: fan low, as the probe sent it", bodies("UNI2004")[-1],
          {"featureId": "1", "featureName": "ventil", "isAll": "N", "mode": "",
           "unitName": "ventil", "unitState": "low"})
    server["real"] = False

    # --- 8. a refused password at runtime starts reauth once, then stops ----
    reauths = []

    class BadEntry(Entry):
        data = {"unite3": {**Entry.data["unite3"], "password_enc": "bad"}}

        def async_start_reauth(self, hass):
            reauths.append(1)

    bad = unite3.BestinUnite3API(Hass(), BadEntry(), {}, "hub", lambda signal, device: None)
    bad.client.server = base
    seen.clear()
    for _ in range(3):
        try:
            await bad._login()
        except uc.Unite3AuthError:
            pass
    check("refused password sent once (no account lock)",
          len([t for t, _h, _b in seen if t == "UNI0001"]), 1)
    check("reauth started once", len(reauths), 1)

    try:
        import cryptography  # noqa: F401
        check("AES password matches the app's", uc.aes_password("abc12345"),
              "tgh88VrEXTVAqOWUFUZiAQ==")
    except ImportError:
        print("skip AES check (cryptography not installed)")

    await runner.cleanup()


asyncio.run(main())
if failures:
    print(f"\n{len(failures)} FAILED: {failures}")
    sys.exit(1)
print("\nall passed")
