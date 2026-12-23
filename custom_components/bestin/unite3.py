"""BESTIN 3.0 / 아이파크홈 gateway: 3.0 calls and MQTT behind the 2.0 code.

The device states are the same strings the 2.0 server uses
("on/26.0/26.2/off/off", "unset/on", ...), so this reuses the 2.0 code in
center.py and only swaps its transport (_get_feature_list,
_get_feature_reply, _put_feature). The calls themselves are in
unite3_client.py.

기기 상태 문자열은 2.0 과 같아서 center.py 의 2.0 코드를 그대로 쓰고 전송만
바꿔요. 호출은 unite3_client.py 에 있어요.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_time_change,
    async_track_time_interval,
)

from .center import THERMOSTAT_TICK_SECONDS, BestinCenterAPI
from .const import (
    BRAND_PREFIX, DEFAULT_SCAN_INTERVAL, LOGGER, SPEED_STR_HIGH, SPEED_STR_LOW, SPEED_STR_MEDIUM,
    UNITE3_PLATFORM_MAP, UNITE3_VERSION, V2_ENERGY_KINDS,
)
from .daily_stats import daily_electricity
from .iparkapp_const import (
    ENERGY_POLL_MINUTE,
    THERMOSTAT_IDLE_POLL_SECONDS,
    THERMOSTAT_POLL_SECONDS,
)
from .mqtt_ws import MqttWebSocket
from .unite3_client import (
    CONF_UNITE3,
    K_DEVICE_ID,
    K_LOGIN_ID,
    K_PASSWORD,
    K_UNITE_DIV,
    K_VENDOR,
    Unite3AuthError,
    Unite3Client,
    Unite3Error,
    Unite3NeedsRegistration,
    reply_ok,
    reply_text,
)

# Features this integration shows. Others (LG/Samsung appliances, sensors)
# are left out.
SUPPORTED_FEATURES = {
    "smartlight", "light", "livinglight", "electric", "thermostat", "ventil",
    "gas", "hybridcooktop", "sysaircon", "mode", "curtain2", "louver", "multivent",
}
# Features read with one "all" call of their own instead of UNI2003.
GROUPED_FEATURES = ("curtain2", "louver", "multivent")
# How long one thermostat reply (it holds every room) answers room reads.
# The grouped replies are shared the same way.
THERMOSTAT_REPLY_SECONDS = 20
# Multi-room ventilation speed field (HC0054: 1 low, 2 mid, 3 high, 0 stopped).
MULTIVENT_SPEEDS = {"1": SPEED_STR_LOW, "2": SPEED_STR_MEDIUM, "3": SPEED_STR_HIGH}
# Entities turn unavailable once the 3.0 server has given no usable reply
# for this long and MQTT is down too, instead of showing stale states.
OUTAGE_GRACE_SECONDS = 300
OUTAGE_CHECK_SECONDS = 60
# A full re-read (after MQTT reconnects or the server comes back) is skipped
# if one ran this recently.
REFRESH_MIN_GAP_SECONDS = 60
# After a failed login renewal, the wait before the next try: first, then the
# rest. Without it every read tried again (as in center.py's token refresh).
RENEW_RETRY_SECONDS = (60, 300)
# While the home login fails, an accepted password login is not sent again for
# this long.
PASSWORD_LOGIN_GAP_SECONDS = 3600

# entry_id -> ((login ID, password), UNI0001 body, authorization, monotonic
# time), kept while the account login worked but the home login didn't. HA
# retries a failed setup about every 80 s with a new gateway object; this spares
# it the password login.
_SIGNED_IN: dict[str, tuple[tuple[str, str], dict, str, float]] = {}


def _num(parts: list[str], i: int) -> str:
    v = parts[i] if len(parts) > i else ""
    return v if v.isdigit() else "null"


def _float(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _energy_row(row: dict) -> dict:
    """A UNI3301 row in the 2.0 shape: energyUse01 -> ENERGY_USE01, numbers as floats."""
    out = {}
    for k, v in row.items():
        key = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", str(k)).upper()
        if key.startswith(("ENERGY_USE", "PYE_AVG", "ALL_AVG")):
            v = _float(v)
        out[key] = v
    return out


class BestinUnite3API(BestinCenterAPI):
    """베스틴 3.0 게이트웨이 / The BESTIN 3.0 gateway."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        entity_groups: dict[str, set[str]],
        hub_id: str,
        add_device_callback: Callable,
    ) -> None:
        super().__init__(hass, entry, entity_groups, hub_id, UNITE3_VERSION, add_device_callback)
        self.platform_map = UNITE3_PLATFORM_MAP
        conf = entry.data[CONF_UNITE3]
        self.conf = conf
        self.client = Unite3Client(
            self.session, conf[K_VENDOR], conf[K_DEVICE_ID], conf.get(K_UNITE_DIV, "")
        )
        self._renew_lock = asyncio.Lock()
        self.renewals = 0
        self.renew_failures = 0
        self._renew_failing = False
        self._renew_after = 0.0  # monotonic; no renewal or read before this
        self._renew_unsub: Callable | None = None
        self._password_login_at: float | None = None  # monotonic, last accepted
        self._stopped = False
        self.auth_refused = False
        self.server_available = True
        self.outages = 0
        self._last_refresh = 0.0
        # (featureName, featureId) -> unitName, for controls that send it back.
        self.unit_names: dict[tuple[str, int], str] = {}
        # featureId -> the AC's last state fields (on|off/mode/fan/set/current/...).
        self.aircon_fields: dict[int, list[str]] = {}
        # (featureId, unit) -> the light's last (dimming, color), sent back
        # with a plain on/off as the Pad does (PHC0010_2).
        self.light_levels: dict[tuple[int, str], tuple[str, str]] = {}
        self._thermostat_reply: tuple[float, dict] | None = None
        self.unsupported: set[str] = set()
        self.mqtt_last: dict[str, str] = {}
        self.mqtt = MqttWebSocket(
            self.session, self._mqtt_login, f"hdcUnite-{conf[K_DEVICE_ID]}",
            "", self._on_mqtt, self._refresh_soon,
        )
        # Cars come from a 2.0 REST page; not on 3.0 yet. Lobby doors: UNI3601.
        self.site_categories = set()
        self.lobby_ips: dict[str, str] = {}
        # featureName -> (time, reply) for the grouped "all" reads.
        self._grouped: dict[str, tuple[float, dict]] = {}
        # Multi-room ventilation: the last state fields and the room names.
        self.multivent_fields: list[str] = []
        self.multivent_names: dict[str, str] = {}
        # (featureName, room) -> the room name the server gives (UNI2003
        # roomList[].roomName), shown by the app unless the phone renamed it.
        self.room_names: dict[tuple[str, str], str] = {}

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        await self._login()
        self.mqtt.topic = f"/hdc/status/{self.client.site}/{self.client.identifier}"
        self.mqtt.start(
            lambda coro: self.hass.async_create_background_task(coro, "bestin_unite3_mqtt")
        )
        self.hass.async_create_task(self._v2_device_status())
        # How many energy kinds the complex has, as the app reads it
        # (AD0010_common.setEnergyType: 3, 5 or 6; the 6th, carbon, is not used).
        try:
            count = int(self.client.login.get("siteEnergyCnt"))
        except (TypeError, ValueError):
            count = len(V2_ENERGY_KINDS)
        self.site_energy = max(0, min(count, len(V2_ENERGY_KINDS)))
        if self.site_energy:
            self.hass.async_create_task(self.fetch_v2_energy())
        scan = timedelta(minutes=self.entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        self.tasks = [
            async_track_time_interval(self.hass, self._v2_device_status, scan),
            async_track_time_interval(
                self.hass, self.read_due_thermostats, timedelta(seconds=THERMOSTAT_TICK_SECONDS)
            ),
            async_track_time_interval(
                self.hass, self._check_server, timedelta(seconds=OUTAGE_CHECK_SECONDS)
            ),
            async_track_time_change(
                self.hass, self.read_energy_on_the_hour, minute=ENERGY_POLL_MINUTE, second=0
            ),
        ]
        self._track_room_sensors()
        self.duty_cycle.start(self.hass)

    async def stop(self) -> None:
        self._stopped = True
        self._cancel_renew_retry()
        await self.mqtt.stop()
        await super().stop()

    def _thermostat_interval(self, key: str) -> float:
        """3.0 은 예전 간격 그대로예요: 난방 중 5분, 꺼지면 30분. 묶음 읽기라
        방마다 요청이 따로 나가지 않아요.
        3.0 keeps the old spacing, 5 min while heating and 30 min while off;
        its grouped read doesn't send one request per room."""
        room = key.rsplit("/", 1)[-1]
        heating = key not in self.read_ever_ok or self._thermostat_heating(
            room if room.startswith("room") else None
        )
        return THERMOSTAT_POLL_SECONDS if heating else THERMOSTAT_IDLE_POLL_SECONDS

    async def _login(self) -> None:
        """UNI0001 then UNI1004, as the Pad app does at start.

        비밀번호가 거절되면 다시 보내지 않고 HA 가 새 비밀번호를 물어요.
        틀린 비밀번호를 계속 보내면 계정이 잠겨요 (MES0047).
        Once the password is refused it is not sent again and HA asks for a
        new one: repeating a wrong password locks the account (MES0047).
        """
        if self.auth_refused:
            raise Unite3AuthError("the login was refused; enter the new password")
        entry_id = self.entry.entry_id
        login = (self.conf[K_LOGIN_ID], self.conf[K_PASSWORD])
        saved = _SIGNED_IN.get(entry_id)
        if (saved and saved[0] == login and not self.client.account
                and time.monotonic() - saved[3] < PASSWORD_LOGIN_GAP_SECONDS):
            _, self.client.account, self.client.auth, self._password_login_at = saved
        else:
            try:
                await self.client.account_login(*login)
            except Unite3AuthError:
                self.auth_refused = True
                self.entry.async_start_reauth(self.hass)
                raise
            self._password_login_at = time.monotonic()
            _SIGNED_IN[entry_id] = (
                login, self.client.account, self.client.auth, self._password_login_at)
        await self.client.home_login()
        _SIGNED_IN.pop(entry_id, None)

    async def _renew(self, token_before: str) -> None:
        """uniteUtil.tokenUpdate: UNI1004 again; if that fails, log in again.

        실패하면 1분 뒤, 그다음은 5분마다 다시 해요. 비밀번호 로그인은 한
        시간에 한 번까지만 하고, 기기 등록이 없어졌으면 하지 않아요.
        After a failure it is tried again in 1 min, then every 5 min. An
        accepted password login is repeated at most once an hour, and none is
        sent when the registration is gone, since it can't bring that back.
        """
        async with self._renew_lock:
            if self.client.token != token_before:
                return  # another call renewed it meanwhile
            self._check_renew_wait()
            try:
                try:
                    await self.client.home_login()
                except Unite3NeedsRegistration:
                    raise
                except Unite3Error:
                    at = self._password_login_at
                    if at is not None and time.monotonic() - at < PASSWORD_LOGIN_GAP_SECONDS:
                        raise
                    await self._login()
            except Unite3Error as ex:
                # Once until it works again.
                self.renew_failures += 1
                hint = (" (the HA registration is gone; remove this entry and add it again)"
                        if isinstance(ex, Unite3NeedsRegistration) else "")
                (LOGGER.debug if self._renew_failing else LOGGER.error)(
                    "BESTIN 3.0: could not renew the login: %s%s", ex, hint)
                wait = RENEW_RETRY_SECONDS[1 if self._renew_failing else 0]
                self._renew_failing = True
                self._renew_after = time.monotonic() + wait
                self._cancel_renew_retry()
                if not self._stopped:
                    self._renew_unsub = async_call_later(self.hass, wait, self._retry_renew)
                raise
            self.renewals += 1
            self._renew_after = 0.0
            self._cancel_renew_retry()
            _SIGNED_IN.pop(self.entry.entry_id, None)
            if self._renew_failing:
                self._renew_failing = False
                LOGGER.info("BESTIN 3.0: login renewed again")
                if not self._stopped:
                    self._refresh_soon()
            else:
                LOGGER.debug("BESTIN 3.0: login renewed")

    def _check_renew_wait(self) -> None:
        """Raise while waiting to try the renewal again: the token is known to be dead."""
        wait = self._renew_after - time.monotonic()
        if wait > 0:
            raise Unite3Error(f"the login could not be renewed; next try in {wait:.0f} s")

    @callback
    def _cancel_renew_retry(self) -> None:
        if self._renew_unsub is not None:
            self._renew_unsub()
            self._renew_unsub = None

    @callback
    def _retry_renew(self, _now=None) -> None:
        self._renew_unsub = None
        self._renew_after = 0.0

        async def _again() -> None:
            try:
                await self._renew(self.client.token)
            except Unite3Error:
                pass  # logged, and the next try is set

        self.hass.async_create_task(_again())

    async def _call(self, fn: Callable, *args) -> dict:
        """Run one call; on an expired token renew once and send it again."""
        self._check_renew_wait()
        token = self.client.token
        r = await fn(*args)
        if self.client.expired(r):
            await self._renew(token)
            r = await fn(*args)
        return r

    # ------------------------------------------------------------ outages

    # 3.0 은 아래 _check_server 로 따로 봐요 / 3.0 tracks outages itself below.
    @callback
    def _server_failed(self, reason: str) -> None:
        pass

    @callback
    def _server_answered(self) -> None:
        pass

    @callback
    def _check_server(self, _now=None) -> None:
        """Unavailable after a long outage, like the RS-485 watchdog; undo on recovery."""
        since = self.client.down_since
        down = (since is not None and not self.mqtt.connected
                and time.monotonic() - since >= OUTAGE_GRACE_SECONDS)
        if down == (not self.server_available):
            return
        self.server_available = not down
        if down:
            self.outages += 1
            LOGGER.warning(
                "BESTIN 3.0: no reply from the server for %d min, marking entities unavailable",
                int((time.monotonic() - since) // 60))
        else:
            LOGGER.info("BESTIN 3.0: the server answers again")
            self._refresh_soon()
        for device in list(self.devices.values()):
            device.update_callbacks()

    @callback
    def _refresh_soon(self) -> None:
        """Read every state again (pushes sent while MQTT was down are lost)."""
        now = time.monotonic()
        if now - self._last_refresh < REFRESH_MIN_GAP_SECONDS:
            return
        self._last_refresh = now
        self.hass.async_create_task(self._v2_device_status())

    async def _mqtt_login(self) -> tuple[str, str, str]:
        r = await self._call(self.client.mqtt_info)
        b = r.get("body") or {}
        if not (b.get("ip") and b.get("webport")):
            raise Unite3Error(f"no MQTT login: {reply_text(r)}")
        return f"ws://{b['ip']}:{b['webport']}/mqtt", str(b.get("userName") or ""), str(
            b.get("password") or "")

    # ------------------------------------------------------------ 2.0 transport, replaced

    async def _get_feature_list(self) -> Any:
        r = await self._call(self.client.features)
        if not reply_ok(r):
            return {"result": "fail", "reason": reply_text(r)}
        features = []
        for f in (r.get("body") or {}).get("features") or []:
            try:
                name, qty = str(f["name"]), int(f.get("quantity") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            if qty <= 0:
                continue
            if name not in SUPPORTED_FEATURES:
                if name not in self.unsupported:
                    self.unsupported.add(name)
                    LOGGER.info("BESTIN 3.0: %s (%d) is not supported yet", name, qty)
                continue
            option = f.get("option")
            item = {"name": name, "quantity": qty,
                    "option": None if option in (None, "", "null") else option}
            if name == "thermostat":
                # One read (featureId 1) returns every room as room1..roomN;
                # controls go to featureId 1 with unitName roomN (PHC0020).
                item["division"] = qty
            features.append(item)
        return {"result": "ok", "features": features}

    async def _get_feature_reply(self, feature_name: str, room_id: int, unit: str | None) -> Any:
        if feature_name in GROUPED_FEATURES:
            return await self._grouped_reply(feature_name, room_id)
        if feature_name == "thermostat":
            r = await self._thermostat_status()
        elif feature_name == "sysaircon":
            r = await self._aircon_status(room_id)
        else:
            r = await self._call(self.client.status, feature_name, str(room_id))
        b = r.get("body") or {}
        if not reply_ok(r):
            return {"result": "fail", "reason": reply_text(r)}
        units = []
        for room in b.get("roomList") or []:
            room_name = str(room.get("roomName") or "").strip()
            for u in room.get("unitList") or []:
                if not isinstance(u, dict) or not u.get("unitName"):
                    continue
                name, state = str(u["unitName"]), str(u.get("unitState") or "")
                if room_name and not room_name.isdigit():
                    # Thermostat rooms are units room1..roomN of one reply.
                    key = name[4:] if feature_name == "thermostat" else str(room_id)
                    self.room_names[(feature_name, key)] = room_name
                if feature_name == "ventil" and state == "on":
                    state = "mid"  # the Pad shows a bare "on" as mid (PHC0050)
                if feature_name == "thermostat" and unit and name != unit:
                    continue
                self.unit_names[(feature_name, room_id)] = name
                watts = None
                if feature_name == "electric":
                    # "unset/on/<watts>/<4th>": HC0030 shows the watts; the 4th
                    # field it never shows. The 2.0 parser takes the first two.
                    p = state.split("/")
                    state = "/".join(p[:2])
                    watts = _float(p[2]) if len(p) > 2 else None
                units.append({
                    "unit": name, "state": state,
                    "dimming": _num([str(u.get("smartlightDimming") or "")], 0),
                    "color": _num([str(u.get("smartlightColor") or "")], 0),
                    "watts": watts,
                })
        if feature_name == "smartlight":
            return {"result": "ok", "map": [{"units": units}]}
        return {"result": "ok", "units": units}

    async def _grouped_reply(self, feature_name: str, room_id: int) -> dict:
        """Curtains, louver, multi-room ventilation: one "all" read, shaped as UNI2003 units."""
        now = time.monotonic()
        cached = self._grouped.get(feature_name)
        if cached and now - cached[0] < THERMOSTAT_REPLY_SECONDS:
            r = cached[1]
        else:
            fn = {"curtain2": self.client.curtains, "louver": self.client.louvers,
                  "multivent": self.client.multivent}[feature_name]
            r = await self._call(fn)
            if not reply_ok(r) or (r.get("body") or {}).get("result") not in (None, "ok"):
                return {"result": "fail", "reason": reply_text(r)}
            self._grouped[feature_name] = (now, r)
        b = r.get("body") or {}
        units: list[dict] = []
        if feature_name == "curtain2":
            # One group per room (dev_num), up to six curtains each (HC0080).
            for group in b.get("map") or []:
                if isinstance(group, dict) and str(group.get("dev_num")) == str(room_id):
                    units = [{"unit": f"curtain{u['unit']}", "state": str(u.get("state") or "")}
                             for u in group.get("units") or []
                             if isinstance(u, dict) and str(u.get("unit", "")).isdigit()]
        elif room_id == 1 and feature_name == "louver":
            units = [{"unit": f"louver{i}", "state": str(u.get("state") or "")}
                     for i, u in enumerate(b.get("units") or [], 1) if isinstance(u, dict)]
        elif room_id == 1:
            # map[0].state "on/1/normal/manual/0/off"; units are the rooms (HC0054).
            vent = ((b.get("map") or [None])[0]) or {}
            units = [{"unit": "multivent0", "state": str(vent.get("state") or "")}]
            for i, u in enumerate(vent.get("units") or [], 1):
                if isinstance(u, dict):
                    if u.get("name"):
                        self.multivent_names[str(i)] = str(u["name"])
                    units.append({"unit": f"room{i}", "state": str(u.get("state") or "")})
        return {"result": "ok", "units": units}

    async def _thermostat_status(self) -> dict:
        """One thermostat reply holds every room, so room reads share it briefly."""
        now = time.monotonic()
        if self._thermostat_reply and now - self._thermostat_reply[0] < THERMOSTAT_REPLY_SECONDS:
            return self._thermostat_reply[1]
        r = await self._call(self.client.status, "thermostat", "1")
        if reply_ok(r):
            self._thermostat_reply = (now, r)
        return r

    async def _aircon_status(self, room_id: int) -> dict:
        """One "all" reply lists every AC; the apps number them by position (PHC0060, HC0060)."""
        now = time.monotonic()
        cached = self._grouped.get("sysaircon")
        if cached and now - cached[0] < THERMOSTAT_REPLY_SECONDS:
            r = cached[1]
        else:
            r = await self._call(self.client.status, "sysaircon", "all")
            if not reply_ok(r):
                return r
            self._grouped["sysaircon"] = (now, r)
        units = [u for room in (r.get("body") or {}).get("roomList") or []
                 for u in room.get("unitList") or []]
        return {**r, "body": {**r["body"], "roomList": [{"unitList": units[room_id - 1:room_id]}]}}

    async def _put_feature(self, device_type: str, room_id: int, data: dict) -> Any:
        unit, state = str(data["unit"]), str(data["state"])
        if device_type == "hybridcooktop":
            # PHC0041 can only close it: featureId 1, unitState "off".
            if state not in ("off", "close"):
                return {"result": "fail", "reason": "the cooktop can only be closed remotely"}
            unit = self.unit_names.get((device_type, room_id), "hybrid1")
            state = "off"
        if device_type == "ventil" and state == "on":
            # Both apps switch the fan on at mid (getVentilStateOnValue), never "on".
            state = "mid"
        body = {"featureId": str(room_id), "featureName": device_type, "isAll": "N",
                "mode": "", "unitName": unit, "unitState": state}
        if device_type == "smartlight":
            # PHC0010_2 sends dimming and color with every switch: the
            # current level when only on/off changes, "null" when the light
            # has none. Levels run 1-10, so a very low brightness is 1.
            known = self.light_levels.get((room_id, unit), ("null", "null"))
            dimming = str(data.get("dimming") or "null")
            color = str(data.get("color") or "null")
            if dimming == "null":
                dimming = known[0]
            elif dimming == "0":
                dimming = "1"
            if color in ("null", "0"):
                color = known[1]
            body["dimming"], body["color"] = dimming, color
        if device_type == "thermostat":
            self._thermostat_reply = None
        self._grouped.pop(device_type, None)
        r = await self._call(self.client.control, body)
        if reply_ok(r):
            return {"result": "ok"}
        reason = reply_text(r)
        if "deny" in reason:
            reason += " (the wallpad refuses remote control; check its remote control setting)"
        return {"result": "fail", "reason": reason}

    def _apply_feature_units(self, feature_name: str, room_id: int, units: list[dict]) -> None:
        if feature_name == "smartlight":
            for u in units:
                self.light_levels[(room_id, str(u["unit"]))] = (
                    str(u.get("dimming") or "null"), str(u.get("color") or "null"))
        super()._apply_feature_units(feature_name, room_id, units)
        if feature_name == "electric":
            for u in units:
                if u.get("watts") is not None:
                    self.set_device("electric", room_id, f"powercons_{str(u['unit'])[-1]}", u["watts"])

    # ------------------------------------------------------------ 3.0-only devices

    def _parse_sysaircon_status(self, room_id: int, unit_last: str, unit_status: str) -> None:
        """System AC (PHC0060): on|off/mode/fan/set/current."""
        p = str(unit_status).split("/")
        if len(p) < 5:
            return
        self.aircon_fields[room_id] = p
        self.set_device("sysaircon", room_id, None, {
            "power": p[0] == "on", "mode": p[1], "fan": p[2],
            "target": _float(p[3]), "current": _float(p[4]),
        })

    def _parse_curtain2_status(self, room_id: int, unit_last: str, unit_status: str) -> None:
        """open, close, partially_open; MQTT sends "<x>/open" and "partially" (HC0080)."""
        state = str(unit_status).split("/")[-1]
        state = "partially_open" if state == "partially" else state
        self.set_device("curtain2", room_id, unit_last, state)

    def _parse_louver_status(self, room_id: int, unit_last: str, unit_status: str) -> None:
        """open, close, ing (moving), none (not connected), unkwon (HC0090)."""
        self.set_device("louver", int(unit_last), None, str(unit_status).split("/")[-1])

    def _parse_multivent_status(self, room_id: int, unit_last: str, unit_status: str) -> None:
        """Unit 0 is the whole system: on|off/speed/mode/drive/timer/uv. Others are rooms."""
        if unit_last != "0":
            self.set_device("multivent", 1, f"room{unit_last}", unit_status == "on")
            return
        p = str(unit_status).split("/")
        if len(p) < 2:
            return
        self.multivent_fields = p
        on = p[0] == "on" and p[1] in MULTIVENT_SPEEDS
        self.set_device("multivent", 1, None, {
            "state": on,
            "wind_speed": MULTIVENT_SPEEDS[p[1]] if on else "off",
            "speed_list": [SPEED_STR_LOW, SPEED_STR_MEDIUM, SPEED_STR_HIGH],
            "preset_mode": None,
        })

    def initial_device(self, device_id: str, sub_id: str | None, state: Any):
        is_new = f"{BRAND_PREFIX}_{device_id}{f'_{sub_id}' if sub_id else ''}" not in self.devices
        device = super().initial_device(device_id, sub_id, state)
        kind, room = device_id.split("_", 1)
        room_name = self.room_names.get((kind, room))
        if is_new and room_name and str(device.info.name).split(" ")[0] == room:
            # "1 2" becomes "거실 2", the way the app names it.
            device.info.name = room_name + str(device.info.name)[len(room):]
        if device_id.startswith("multivent_") and sub_id and sub_id.startswith("room"):
            # The room names the app shows (UNI2020 units[].name).
            name = self.multivent_names.get(sub_id[4:])
            if name:
                device.info.name = name
        return device

    def set_device(self, device_type: str, device_number: int, unit_id: str | None, status: Any):
        if device_type == "mode" and isinstance(status, str):
            # A status sensor here: on while away or at-home security is set.
            status = status not in ("normal", "null", "")
        return super().set_device(device_type, device_number, unit_id, status)

    def _parse_hybridcooktop_status(self, room_id: int, unit_last: str, unit_status: str) -> None:
        """Cooktop gas valve: "<gas|...>/<on|off>". On means open."""
        last = str(unit_status).split("/")[-1]
        self.set_device("hybridcooktop", room_id, None, last in ("on", "open"))

    async def enqueue_command(self, device_id: str, value: Any, **kwargs) -> None:
        parts = device_id.split("_")
        if len(parts) >= 3 and parts[1] == "sysaircon":
            await self._aircon_command(int(parts[2]), kwargs)
            return
        if len(parts) >= 4 and parts[1] == "curtain2":
            await self._grouped_command("curtain2", self.client.curtain, parts[2], parts[3], value)
            return
        if len(parts) >= 3 and parts[1] == "multivent":
            await self._multivent_command(parts[3] if len(parts) > 3 else None, value, kwargs)
            return
        await super().enqueue_command(device_id, value, **kwargs)

    async def _grouped_command(self, feature_name: str, fn: Callable, *args) -> None:
        """Send a curtain or ventilation command, then read the feature again."""
        try:
            r = await self._call(fn, *args)
        except Unite3Error as ex:
            LOGGER.error("BESTIN 3.0: %s command failed: %s", feature_name, ex)
            return
        b = r.get("body") or {}
        if not reply_ok(r) or b.get("result") not in (None, "ok", True):
            LOGGER.warning("BESTIN 3.0: %s command refused: %s", feature_name, reply_text(r))
            return
        self._grouped.pop(feature_name, None)
        if feature_name == "multivent":
            # _multivent_command reads it back.
            return
        self.hass.async_create_task(self.fetch_feature_status(feature_name, int(args[0]), None))

    async def _multivent_command(self, sub: str | None, value: Any, kwargs: dict) -> None:
        """HC0054: the whole state string for power and speed, a units list for a room."""
        if sub and sub.startswith("room"):
            state = "on" if kwargs.get("switch", value) in ("on", True) else "off"
            await self._grouped_command("multivent", self.client.multivent_set, None,
                                        [{"unit": sub[4:], "state": state}])
            await self.fetch_feature_status("multivent", 1, None)
            return
        speed = kwargs.get("set_percentage")
        on = bool(speed) or value in ("on", True)
        if not on or not self._multivent_running():
            # Power: "on" or "off" with every other field "null", as the app's switch.
            nulls = len(self.multivent_fields) - 1 if len(self.multivent_fields) > 1 else 5
            await self._grouped_command("multivent", self.client.multivent_set,
                                        "/".join(["on" if on else "off"] + ["null"] * nulls))
            # The app's dial only works once the fan runs, so read it back first.
            await self.fetch_feature_status("multivent", 1, None)
            if not speed:
                return
            if not self._multivent_running():
                LOGGER.warning("BESTIN 3.0: ventilation did not start, speed not set")
                return
        if speed:
            p = list(self.multivent_fields)
            p[1] = {v: k for k, v in MULTIVENT_SPEEDS.items()}.get(speed, "1")
            await self._grouped_command("multivent", self.client.multivent_set, "/".join(p))
            await self.fetch_feature_status("multivent", 1, None)

    def _multivent_running(self) -> bool:
        p = self.multivent_fields
        return len(p) >= 2 and p[0] == "on" and p[1] in MULTIVENT_SPEEDS

    async def _aircon_command(self, room: int, kwargs: dict) -> None:
        """PHC0060 changes only power and setpoint; mode and fan stay."""
        p = list(self.aircon_fields.get(room) or [])
        unit = self.unit_names.get(("sysaircon", room))
        if len(p) < 5 or not unit:
            LOGGER.warning("BESTIN 3.0: AC %s not read yet, command skipped", room)
            return
        if "power" in kwargs:
            p[0] = "on" if kwargs["power"] else "off"
        if "target" in kwargs:
            p[3] = f"{max(16, min(30, round(float(kwargs['target'])))):d}"
        await self.request_feature_command("sysaircon", room, unit, "/".join(p[:5]))

    async def elevator_call_request(self, direction: str = "down"):
        try:
            r = await self._call(self.client.elevator, direction)
        except Unite3Error as ex:
            LOGGER.error("BESTIN 3.0: elevator call failed: %s", ex)
            return
        if reply_ok(r):
            LOGGER.info("BESTIN 3.0: elevator called (%s)", direction)
        else:
            LOGGER.warning("BESTIN 3.0: elevator call refused: %s", reply_text(r))

    @property
    def elevator_supported(self) -> bool:
        return True

    async def lock_doorlock(self, room_id: int) -> None:
        LOGGER.warning("BESTIN 3.0: locking the door is not available yet")

    async def set_away_mode(self, room_id: int) -> None:
        # Neither 3.0 app has a call that sets away mode.
        LOGGER.warning("BESTIN 3.0: away mode can only be set at the wallpad")

    # ------------------------------------------------------------ energy (UNI3301)
    # The same sensors as 2.0: this month's rows, then daily electricity.

    async def _energy_rows(self, energy_type: str, year: int, month: int | None = None):
        r = await self._call(self.client.energy, energy_type, year, month)
        rows = (r.get("body") or {}).get("energyList")
        if not reply_ok(r) or not isinstance(rows, list):
            raise Unite3Error(reply_text(r))
        return [_energy_row(x) for x in rows if isinstance(x, dict)]

    async def _fetch_v2_energy(self) -> bool:
        now = datetime.now()
        try:
            rows = await self._energy_rows("monthly", now.year)
        except Unite3Error as ex:
            self._note_failure_once("energy", f"Could not read energy usage: {ex}")
            return False
        this = [x for x in rows if _float(x.get("ENERGY_MONTH")) == now.month]
        # No row yet (start of the month): an empty row shows 0, as on 2.0.
        return self._apply_energy_row(this[0] if this else {})

    async def _fetch_v2_daily_energy(self) -> None:
        now = datetime.now()
        months = [(now.year, now.month)]
        if not self.daily_energy_filled:
            # The first read also fills last month, as 2.0's 62-day backfill.
            months.append((now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12))
        rows: list[dict] = []
        try:
            for year, month in months:
                rows += await self._energy_rows("daily", year, month)
        except Unite3Error as ex:
            LOGGER.debug("Could not read daily energy: %s", ex)
            return
        await self._apply_daily_energy(daily_electricity(rows))

    # 2.0 REST pages (complex features, cars): not on 3.0 yet.
    def _site_read_pending(self) -> bool:
        return False

    async def fetch_site_features(self) -> None:
        return

    # ------------------------------------------------------------ lobby doors (UNI3601/3602)

    def _lobby_read_pending(self) -> bool:
        return not self.lobby_doors_read and self.read_due("lobby_doors")

    async def fetch_lobby_doors(self) -> None:
        """The lobbies the phone app offers for 원패스 (ST0060, AC0040)."""
        try:
            r = await self._call(self.client.lobbies)
        except Unite3Error as ex:
            self._note_site_read("lobby_doors", "Could not read the lobby doors", ex)
            return
        self._note_site_read("lobby_doors", "Lobby doors")
        self.lobby_doors_read = True
        lobbies = (r.get("body") or {}).get("lobbyList")
        if not reply_ok(r) or not isinstance(lobbies, list):
            # A complex without 원패스 answers like this too.
            LOGGER.info("BESTIN 3.0: no lobby doors (%s)", reply_text(r))
            return
        for i, lobby in enumerate(lobbies, 1):
            if not isinstance(lobby, dict) or not lobby.get("lobbyIpaddr"):
                continue
            lobby_id = str(lobby.get("lobbyId") or "")
            num = int(lobby_id) if lobby_id.isdigit() else i
            self.lobby_doors[str(num)] = str(lobby.get("lobbyName") or num)
            self.lobby_ips[str(num)] = str(lobby["lobbyIpaddr"])
            self.set_device("lobby", num, None, False)

    async def open_lobby_door(self, door_id: int) -> None:
        name = self.lobby_doors.get(str(door_id), door_id)
        ip = self.lobby_ips.get(str(door_id))
        if not ip:
            LOGGER.error("BESTIN 3.0: lobby door %s is not in the lobby list", name)
            return
        try:
            r = await self._call(self.client.open_lobby, ip)
        except Unite3Error as ex:
            LOGGER.error("BESTIN 3.0: lobby door %s: %s", name, ex)
            return
        if reply_ok(r):
            LOGGER.info("BESTIN 3.0: lobby door %s opened", name)
        else:
            LOGGER.error("BESTIN 3.0: lobby door %s: the server refused: %s", name, reply_text(r))

    async def fetch_cars(self) -> None:
        return

    async def read_cars_fast(self, _now=None) -> None:
        return

    # ------------------------------------------------------------ MQTT

    def _on_mqtt(self, payload: str) -> None:
        """"<type>_<featureId>_<unit>_<state>", e.g. smartlight_4_1_on/9/7."""
        parts = payload.split("_", 3)
        if len(parts) != 4:
            return
        kind, dev, unit, state = parts
        self.mqtt_last[kind] = payload[:120]
        if not dev.isdigit():
            return
        room = int(dev)
        s = state.split("/")
        if kind == "smartlight":
            units = [{"unit": unit, "state": s[0], "dimming": _num(s, 1), "color": _num(s, 2)}]
        elif kind == "thermostat":
            units = [{"unit": f"room{unit}", "state": state}]
            self._thermostat_reply = None
        elif kind == "electric":
            units = [{"unit": f"switch{unit}", "state": "/".join(s[:2])}]
        elif kind == "ventil":
            speed = "off" if s[0] == "off" else (s[1] if len(s) > 1 and s[1] in ("low", "mid", "high") else "low")
            units = [{"unit": self.ventil_units.get(room, "ventil"), "state": speed}]
        elif kind == "mode":
            units = [{"unit": self.mode_units.get(room, "null"), "state": state}]
        elif kind == "sysaircon":
            self._grouped.pop(kind, None)
            self._parse_sysaircon_status(room, unit, state)
            return
        elif kind == "hybridcooktop":
            self._parse_hybridcooktop_status(room, unit, state)
            return
        elif kind in ("gas", "light", "livinglight"):
            units = [{"unit": f"{kind}{unit}", "state": s[-1]}]
        elif kind == "curtain2":
            units = [{"unit": f"curtain{unit}", "state": state}]
        elif kind == "louver":
            units = [{"unit": f"louver{unit if unit.isdigit() else 1}", "state": s[-1]}]
            room = 1
        elif kind == "multivent":
            # "on/1/normal/..." is the whole system, a bare on/off one room (HC0054).
            units = [{"unit": "multivent0" if "/" in state else f"room{unit}", "state": state}]
            room = 1
        else:
            return
        self._grouped.pop(kind, None)
        if not any(f.get("name") == kind for f in self.features_list):
            return
        self._apply_feature_units(kind, room, units)

    # ------------------------------------------------------------ diagnostics

    def diagnostics_snapshot(self) -> dict:
        snap = super().diagnostics_snapshot()
        snap.update({
            "kind": "unite3",
            "vendor": self.client.pad_key,
            "unite_div": self.client.unite_div,
            "calls": dict(self.client.calls),
            "last_errors": dict(self.client.last_error),
            "renewals": self.renewals,
            "renew_failures": self.renew_failures,
            "server_available": self.server_available,
            "outages": self.outages,
            "unsupported": sorted(self.unsupported),
            "lobby_doors": len(self.lobby_ips),
            "mqtt": {
                "connected": self.mqtt.connected,
                "connects": self.mqtt.connects,
                "messages": self.mqtt.messages,
                "last_error": self.mqtt.last_error,
                "last_by_type": {k: v.split("_", 3)[-1] for k, v in self.mqtt_last.items()},
            },
        })
        return snap
