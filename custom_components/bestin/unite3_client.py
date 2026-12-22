"""BESTIN 3.0 / 아이파크홈: the tablet and phone routes, 3.0 calls and MQTT.

The 3.0 apps talk to one HDC server ("hdc-unite") with numbered calls
(UNI....json). Home Assistant signs in the way the official tablet (Pad) app
does, so it takes the account's tablet slot and leaves the phone app alone.
The server offers the tablet route to a few complexes only; every other
complex is on the phone list, and there Home Assistant signs in the way the
phone app does instead (same calls, other headers):

  - UNI0001 account login, UNI1004 home login
    (authorization <vendor>_<mbrId>_TABLET, or _PHONE on the phone route)
  - a new device is registered once with a 6-digit code from the wallpad
    (UNI9999 complex list, UNI1002 code request, UNI1003 code check, UNI0030)
  - UNI2002 device list, UNI2003 status, UNI2004 control, UNI2201 elevator
  - UNI2301-2303 louver and curtains, UNI2020/2021 multi-room ventilation,
    UNI3601/3602 lobby doors
  - UNI1208 MQTT login; changes arrive as "<type>_<featureId>_<unit>_<state>"
  - an expired token (error COM0004) is renewed with UNI1004, as the Pad does

The device states are the same strings the 2.0 server uses
("on/26.0/26.2/off/off", "unset/on", ...), so this reuses the 2.0 code in
center.py and only swaps its transport (unite3.py). This module holds the
calls alone, without center.py, so setup and diagnostics can import it.

3.0 앱은 HDC 서버 하나에 번호가 붙은 호출(UNI....json)로 말해요. HA 는 공식
태블릿(Pad) 앱처럼 로그인해서 계정의 태블릿 자리를 쓰고 휴대폰 앱은
건드리지 않아요. 태블릿 목록에 없는 단지는 휴대폰 앱처럼 로그인해요. 기기 상태 문자열은 2.0 과 같아서 center.py 의 2.0 코드를
그대로 쓰고 전송만 바꿔요.
"""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import time
from typing import NamedTuple

import aiohttp

from .const import LOGGER

SERVER = "https://home-second-server.hdc-smart.com/hdc-unite"
# uniteConst.SECRET_KEY / SECRET_IV in both apps.
AES_KEY = b"go_mcnc123!00000"
AES_IV = b"go_hdc1234!00000"
USER_AGENT = "okhttp/4.12.0"
REQUEST_TIMEOUT = 20

CONF_UNITE3 = "unite3"
# Keys inside entry.data[CONF_UNITE3].
K_VENDOR = "vendor"
K_LOGIN_ID = "login_id"
K_PASSWORD = "password_enc"
K_DEVICE_ID = "device_id"
K_UNITE_DIV = "unite_div"
K_SITE = "site"
K_IDENTIFIER = "identifier"
K_SITE_NAME = "site_name"

# The tablet registration's device name, shown in the wallpad's device list.
DEVICE_ALIAS = "HA"
DEVICE_MODEL = "Home Assistant"


# UNI0001 codes the apps treat as a bad login (LO0020): wrong ID, wrong
# password, too many failures (MES0047, MES0052). Retrying cannot fix these
# and could lock the account.
LOGIN_REFUSED = {"UNI0001MES0002", "UNI0001MES0030", "UNI0001MES0047", "UNI0001MES0052"}


class Pad(NamedTuple):
    vendor: str       # body "vendor" and the authorization prefix
    app_type: str     # header appType
    app_vendor: str   # header appVendor
    version: str      # native app version
    content: str      # web content version
    send_iv: bool     # UNI0001 "iv": the iPark Pad alone leaves it out
    info_before: str  # header info_text before the home login
    role: str = "TABLET"  # authorization suffix; "PHONE" also adds pageId headers


# Keyed by the name stored in the entry (K_VENDOR). The phone apps send appType
# and appVendor apart ("bstin"/"bestin"), the Pads send the same value twice.
PADS = {
    "bestin": Pad("bestin", "bhpad", "bhpad", "1.0.1", "2.92", True, ""),
    "ipark": Pad("ipark", "ihpad", "ihpad", "1.0.2", "8.64", False, "undefined/undefined"),
    "bestin_phone": Pad("bestin", "bstin", "bestin", "2.0.7", "8.45", True,
                        "undefined/undefined", "PHONE"),
    "ipark_phone": Pad("ipark", "ipark", "ipark", "2.0.17", "15.93", True,
                       "undefined/undefined", "PHONE"),
}

# The phone apps add pageId (the page's file name) to every header. These are
# the pages that send each call (LO0020 login, LO0015 registration, LO0021
# home start, AC0010 elevator, AC0040 lobby); the rest run from home pages.
PHONE_PAGES = {
    "UNI0001": "LO0020",
    "UNI9999": "LO0015", "UNI1002": "LO0015", "UNI1003": "LO0015", "UNI0030": "LO0015",
    "UNI1004": "LO0021", "UNI1208": "LO0021", "UNI2002": "LO0021",
    "UNI2201": "AC0010", "UNI3601": "AC0040", "UNI3602": "AC0040",
}
PHONE_HOME_PAGE = "HM0010"


class Unite3Error(Exception):
    """서버에 닿지 못했거나 거절 / Server unreachable or refused."""


class Unite3AuthError(Unite3Error):
    """아이디나 비밀번호가 틀림 / The account login was refused."""


class Unite3NeedsRegistration(Unite3Error):
    """이 계정에 기기 등록이 없음 / No tablet (or phone) is registered for this account."""


class Unite3AlreadyRegistered(Unite3Error):
    """이 세대에 이미 등록됨 / This home already has one registered."""


def aes_password(pw: str) -> str:
    """The app's AES-CBC password encryption (uniteUtil.encryptAES)."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    data = pw.encode()
    pad = 16 - len(data) % 16
    data += bytes([pad]) * pad
    enc = Cipher(algorithms.AES(AES_KEY), modes.CBC(AES_IV)).encryptor()
    return base64.b64encode(enc.update(data) + enc.finalize()).decode()


def new_device_id() -> str:
    """Shaped like the app's id: "andbz_" + an Android ID (16 hex)."""
    return "andbz_" + secrets.token_hex(8)


def reply_ok(r: dict) -> bool:
    return (r.get("header") or {}).get("result") is True and (
        (r.get("body") or {}).get("isSuccess", True) is True
    )


def error_code(r: dict) -> str:
    return str((r.get("header") or {}).get("error_code") or "")


def reply_text(r: dict) -> str:
    h, b = r.get("header") or {}, r.get("body") or {}
    return " ".join(
        str(x) for x in (h.get("error_code"), h.get("error_text"), b.get("returnMsg")) if x
    ) or "no reason given"


class Unite3Client:
    """3.0 호출 하나하나 / The 3.0 calls, with the tablet or phone app's headers."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        vendor: str,
        device_id: str,
        unite_div: str = "",
        server: str = SERVER,
    ) -> None:
        self.session = session
        self.pad_key = vendor
        self.pad = PADS[vendor]
        self.device_id = device_id
        self.unite_div = unite_div
        self.server = server
        self.account: dict = {}  # UNI0001 body
        self.auth = ""           # <vendor>_<mbrId>_TABLET (or _PHONE)
        self.login: dict = {}    # UNI1004 body
        self.token = ""
        self.token_at = 0.0
        self.calls: dict[str, int] = {}
        self.last_error: dict[str, str] = {}
        # Monotonic time of the first call in a row that got no usable reply
        # (timeout, connection error, HTTP error); None once one answers.
        self.down_since: float | None = None

    @property
    def mbr_id(self) -> str:
        return str((self.account.get("mbrBaseInfo") or {}).get("mbrId") or "")

    @property
    def site(self) -> str:
        return str(self.login.get("siteCode") or "")

    @property
    def identifier(self) -> str:
        return str(self.login.get("identifier") or "")

    # ------------------------------------------------------------ transport

    @staticmethod
    def _base(trcode: str) -> dict:
        return {"result": True, "error_code": "", "error_text": "", "message_version": "",
                "login_session_id": "", "trcode": trcode}

    @property
    def phone(self) -> bool:
        return self.pad.role == "PHONE"

    def _app_fields(self, trcode: str) -> dict:
        """What requestTr adds to every header: appType, appVendor, and on a phone pageId."""
        fields = {"appType": self.pad.app_type, "appVendor": self.pad.app_vendor}
        if self.phone:
            fields["pageId"] = PHONE_PAGES.get(trcode, PHONE_HOME_PAGE)
        return fields

    def header(self, trcode: str) -> dict:
        """uniteUtil.requestTr's default header (the Pad's has no pageId)."""
        tok = self.account.get("tokenInfo") or {}
        info = f"{self.site}/{self.identifier}" if self.login else self.pad.info_before
        h = {**self._base(trcode), "info_text": info, "authorization": self.auth,
             "access_token": self.token, "appType": self.pad.app_type,
             "refreshTknVal": tok.get("refreshTknVal", ""), "tknVal": tok.get("tknVal", ""),
             "appVendor": self.pad.app_vendor, "uniteDiv": self.unite_div}
        return {**h, **self._app_fields(trcode)}

    def own_header(self, trcode: str, fields: dict) -> dict:
        """A page's own _oHeader: requestTr merges in only the app fields."""
        return {**self._base(trcode), **fields, **self._app_fields(trcode)}

    async def tr(self, trcode: str, body: dict | None = None, header: dict | None = None) -> dict:
        """Send one call. Raises Unite3Error when no usable reply comes back."""
        msg = {"header": header if header is not None else self.header(trcode),
               "body": body or {}}
        self.calls[trcode] = self.calls.get(trcode, 0) + 1
        try:
            r = await self._post(trcode, msg)
        except Unite3Error:
            if self.down_since is None:
                self.down_since = time.monotonic()
            raise
        self.down_since = None
        if not reply_ok(r):
            self.last_error[trcode] = reply_text(r)[:120]
        return r

    async def _post(self, trcode: str, msg: dict) -> dict:
        try:
            async with self.session.post(
                f"{self.server}/{trcode}.json",
                data={"message": json.dumps(msg, ensure_ascii=False)},
                headers={"User-Agent": USER_AGENT},
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                text = await resp.text(errors="replace")
                if resp.status != 200:
                    raise Unite3Error(f"{trcode}: HTTP {resp.status} {text.strip()[:120]}")
        except asyncio.TimeoutError as ex:
            self.last_error[trcode] = "timeout"
            raise Unite3Error(f"{trcode}: no reply from the 3.0 server (timeout)") from ex
        except aiohttp.ClientError as ex:
            self.last_error[trcode] = type(ex).__name__
            raise Unite3Error(f"{trcode}: {type(ex).__name__}: {ex}") from ex
        try:
            r = json.loads(text)
        except ValueError as ex:
            raise Unite3Error(f"{trcode}: not JSON: {text.strip()[:120]}") from ex
        if not isinstance(r, dict):
            raise Unite3Error(f"{trcode}: unexpected reply")
        for k in ("header", "body"):
            if not isinstance(r.get(k), dict):
                r[k] = {}
        return r

    @staticmethod
    def expired(r: dict) -> bool:
        """The Pad renews on COM0004 (uniteUtil.checkResponseError)."""
        return "COM0004" in error_code(r)

    # ------------------------------------------------------------ login

    async def account_login(self, login_id: str, password_enc: str) -> None:
        """UNI0001 as the Pad's PLO0020 (or the phone's LO0020) sends it (own header {})."""
        body = {
            "loginId": login_id, "loginPasswd": password_enc,
            "connInfo": {"appVerVal": f"{self.pad.version}_{self.pad.content}", "cellMdlNm": "",
                         "connIpVal": "", "loginSctCd": "10", "macAddr": "", "osSctCd": "10",
                         "osVerVal": "14", "uuidVal": self.device_id},
            "otsdLinkInfo": {"otsdCertId": ""},
        }
        if self.pad.send_iv:
            body["iv"] = AES_IV.decode()
        r = await self.tr("UNI0001", body, self.own_header("UNI0001", {}))
        info = (r.get("body") or {}).get("mbrBaseInfo") or {}
        if error_code(r) in LOGIN_REFUSED:
            raise Unite3AuthError(reply_text(r))
        if not reply_ok(r) or not info.get("mbrId"):
            # Anything else (maintenance, a server error) may pass: retried.
            raise Unite3Error(f"account login: {reply_text(r)}")
        self.account = r["body"]
        self.auth = f"{self.pad.vendor}_{info['mbrId']}_{self.pad.role}"

    async def home_login(self) -> None:
        """UNI1004 (PLO0021.login and uniteUtil.tokenUpdate). Also the token renewal."""
        r = await self.tr("UNI1004", {"pushToken": "", "vendor": self.pad.vendor, "mbrId": self.mbr_id},
                          self.own_header("UNI1004", {"info_text": "", "authorization": self.auth,
                                                      "uniteDiv": self.unite_div}))
        b = r.get("body") or {}
        if reply_ok(r) and b.get("accessToken") and b.get("siteCode") and b.get("identifier"):
            self.login = b
            self.token = b["accessToken"]
            self.token_at = time.monotonic()
            return
        if "장치" in str(b.get("returnMsg") or "") or error_code(r) == "UNI1004COM0006":
            raise Unite3NeedsRegistration(reply_text(r))
        raise Unite3Error(f"home login: {reply_text(r)}")

    # ------------------------------------------------------------ registration (PLO0015, LO0015)

    async def complexes(self) -> list[dict]:
        """UNI9999: the complexes the server offers this route ("tablet" or "phone")."""
        r = await self.tr("UNI9999", {"device_type": self.pad.role.lower(), "vendor": self.pad.vendor},
                          self.own_header("UNI9999", {}))
        if not reply_ok(r):
            # Setup picks the route from these lists, so a refused one must not read as empty.
            raise Unite3Error(f"complex list: {reply_text(r)}")
        return [s for s in (r.get("body") or {}).get("siteInfoList") or []
                if isinstance(s, dict) and s.get("code")]

    async def request_code(self, site: dict, dong: str, ho: str) -> str:
        """UNI1002: makes the wallpad show a 6-digit code. Returns the transaction."""
        r = await self.tr("UNI1002", {"alias": DEVICE_ALIAS, "identifier": f"{dong}/{ho}",
                                      "site": site.get("code")},
                          self.own_header("UNI1002", {"authorization": self.auth,
                                                      "uniteDiv": str(site.get("version") or "")}))
        b = r.get("body") or {}
        if reply_ok(r) and b.get("transaction"):
            return str(b["transaction"])
        if "등록되" in str(b.get("returnMsg") or ""):
            # The app offers a reset (UNI1112) here. That removes the other
            # registration, so it is never sent.
            raise Unite3AlreadyRegistered(reply_text(r))
        raise Unite3Error(reply_text(r))

    async def verify_code(self, site: dict, dong: str, ho: str, code: str, transaction: str) -> None:
        """UNI1003 with the wallpad's code, then UNI0030 (space registration)."""
        version = str(site.get("version") or "")
        r = await self.tr("UNI1003", {
            "mbrId": self.mbr_id, "vendor": self.pad.vendor, "password": code,
            "transaction": transaction, "alias": DEVICE_ALIAS, "identifier": f"{dong}/{ho}",
            "site": site.get("code"), "site_zone": site.get("location"),
            "site_name": site.get("name"), "site_url": site.get("url"), "pushToken": "",
            "app_ver": self.pad.version, "os_type": "2", "os_ver": "14",
            # bizMOB's Device.Info.device_type: "Phone" or "Tablet".
            "model": DEVICE_MODEL, "device_type": self.pad.role.title(),
        }, self.own_header("UNI1003", {"authorization": self.auth, "uniteDiv": version}))
        if not reply_ok(r):
            raise Unite3Error(reply_text(r))
        self.unite_div = version
        r = await self.tr("UNI0030", {"bldgZonNm": site.get("name"), "dong": dong, "ho": ho,
                                      "mbrId": self.mbr_id})
        if not reply_ok(r):
            # The Pad goes on regardless; only logged.
            LOGGER.info("BESTIN 3.0: space registration answered %s", reply_text(r))

    # ------------------------------------------------------------ devices

    async def features(self) -> dict:
        """UNI2002 with PLO0021.reqFeatures' own reduced header."""
        return await self.tr("UNI2002", header=self.own_header("UNI2002", {
            "info_text": f"{self.site}/{self.identifier}", "authorization": self.auth,
            "access_token": self.token}))

    async def status(self, name: str, feature_id: str) -> dict:
        return await self.tr("UNI2003", {"reserveAll": "", "featureId": feature_id,
                                         "featureName": name, "site": self.site,
                                         "identifier": self.identifier})

    async def control(self, body: dict) -> dict:
        return await self.tr("UNI2004", body)

    async def elevator(self, direction: str) -> dict:
        return await self.tr("UNI2201", {"dirType": direction})

    async def energy(self, energy_type: str, year: int, month: int | None = None) -> dict:
        """UNI3301 (AD0010_common): "monthly" rows for a year, "daily" rows for a month."""
        return await self.tr("UNI3301", {"viewType": "all", "energyType": energy_type,
                                         "year": str(year), "month": str(month or ""),
                                         "day": "", "limit": "", "skip": ""})

    async def mqtt_info(self) -> dict:
        return await self.tr("UNI1208")

    # Curtains and the louver (iPark phone HC0080 / HC0090; the Pads have no page).

    async def louvers(self) -> dict:
        """UNI2301: body.units [{state: open|close|ing|none|unkwon}]. The app only reads it."""
        return await self.tr("UNI2301", {"id": "all"})

    async def curtains(self) -> dict:
        """UNI2302: body.map [{dev_num, units: [{unit, state}]}]."""
        return await self.tr("UNI2302", {"id": "all"})

    async def curtain(self, group: str, unit: str, state: str) -> dict:
        """UNI2303: state open|close|stop for one unit (1-6) or "all" of a group."""
        return await self.tr("UNI2303", {"id": group, "state": state, "unit": unit})

    # Multi-room ventilation (HC0054 / PHC0054, the same bodies on phone and Pad).

    async def multivent(self) -> dict:
        """UNI2020: body.map[0] {state: "on/1/normal/manual/0/off", units: [{name, state}]}."""
        return await self.tr("UNI2020", {"dev_num": "all", "featureId": "1",
                                         "featureName": "multivent", "site": self.site,
                                         "identifier": self.identifier, "reserveAll": "ALL"})

    async def multivent_set(self, state: str | None, units: list[dict] | None = None) -> dict:
        """UNI2021: the whole state string, or one room {unit: "1", state: on|off}."""
        return await self.tr("UNI2021", {"dev_num": "1", "state": state, "units": units})

    # Lobby doors. The phone app finds the nearest lobby over Bluetooth, but the
    # door itself is opened by the server (OpenDoor.requestOpenDoorTr): UNI3602
    # with that lobby's IP from the UNI3601 list.

    async def lobbies(self) -> dict:
        """UNI3601: body.lobbyList [{lobbyId, lobbyName, lobbyIpaddr, dongCode}] (AC0040)."""
        return await self.tr("UNI3601")

    async def open_lobby(self, ip: str) -> dict:
        return await self.tr("UNI3602", {"lobbyIpaddr": ip})
