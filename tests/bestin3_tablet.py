#!/usr/bin/env python3
"""BESTIN 3.0 tablet test for ha-bestin-fork.

Signs in the way the official Pad (tablet) app does, so the phone app stays signed in.
Registers this script as the account's tablet once (6-digit code from the wallpad),
reads every device, tries a few controls with restore, and stays connected for about
an hour to check token renewal and that the phone app is not signed out.

공식 패드(태블릿) 앱과 같은 방식으로 로그인해서 휴대폰 앱의 로그인이 유지되는지 확인해요.
처음 한 번만 월패드에 표시되는 6자리 인증번호로 이 스크립트를 태블릿으로 등록하고, 모든 기기 상태를
읽고, 몇 가지 기기를 제어한 뒤 원래대로 되돌려요. 그다음 약 한 시간 동안 연결을 유지하면서 토큰 갱신과
휴대폰 앱 로그인 유지 여부를 확인해요.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import importlib
import json
import os
import platform
import re
import signal
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import warnings
from datetime import datetime, timezone
from typing import NamedTuple

TEST_VERSION = "tablet-1"
SERVER = "https://home-second-server.hdc-smart.com/hdc-unite"
AES_KEY = b"go_mcnc123!00000"  # uniteConst.SECRET_KEY in the app
AES_IV = b"go_hdc1234!00000"   # uniteConst.SECRET_IV


class Pad(NamedTuple):
    vendor: str      # body "vendor" and the authorization prefix (uniteConst.APP_VENDOR)
    app_type: str    # header appType and appVendor (uniteConst.APP_TYPE)
    version: str     # native app version
    content: str     # web content version
    send_iv: bool    # UNI0001 "iv": the BESTIN Pad sends it, the iPark Pad does not
    info_before: str  # header info_text before the home login


PADS = {
    "ipark": Pad("ipark", "ihpad", "1.0.2", "8.64", False, "undefined/undefined"),
    "bestin": Pad("bestin", "bhpad", "1.0.1", "2.92", True, ""),
}
CALL_GAP = 1.0
RETRY_WAIT = 5.0
# Never resent: logins, registration, and anything that moves something real.
NO_RETRY = {"UNI0001", "UNI1004", "UNI1002", "UNI1003", "UNI0030", "UNI2004", "UNI2201"}
# Account, registration and directory replies: log only their shape.
SHAPE_ONLY = {"UNI0001", "UNI1004", "UNI1208", "UNI9999", "UNI1002", "UNI1003", "UNI0030",
              "UNI1202", "UNI3701", "UNI3801", "UNI3401", "UNI3601"}
APPLIANCES = {"aircon", "airfurifier", "robot", "refrigerator", "dryer", "styler",
              "dishwasher", "washer"}  # LG/Samsung appliances: not part of this integration
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bestin3_tablet_state.json")

# ---------------------------------------------------------------- crypto


def aes_password(pw: str) -> str:
    data = pw.encode()
    pad = 16 - len(data) % 16
    data += bytes([pad]) * pad
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        enc = Cipher(algorithms.AES(AES_KEY), modes.CBC(AES_IV)).encryptor()
        out = enc.update(data) + enc.finalize()
    except ImportError:
        from Crypto.Cipher import AES  # pycryptodome
        out = AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(data)
    return base64.b64encode(out).decode()

# ---------------------------------------------------------------- masking


SECRET_KEYS = {
    "bdayyy", "bdaydt", "mbrcival", "mbrdival", "passwdsetdt", "identifier", "info_text",
    "dong", "ho", "aptdong", "aptho", "visitorid", "thingsid", "lobbyipaddr", "lobbyname",
    "roomname", "address", "addr", "loginid", "loginpasswd", "password", "passwd", "pw",
    "tknval", "refreshtknval", "accesstoken", "access_token", "authorization", "authkey",
    "pushtoken", "mbrid", "mbrnm", "username", "alias", "cellno", "phone", "emailaddr", "email",
    "carnumber", "carno", "plate", "device_id", "uuidval", "otsdcertid", "twinid", "userid",
    "key", "transaction", "imageurl", "imagename",
}
SECRET_KEY_RE = re.compile(r"(?i)(token|tkn|passw|secret|phone|cellno|email|birth|carn(o|um)|plate|cookie)")
PLATE_RE = re.compile(r"\d{2,3}\s?[가-힣]\s?\d{4}")
PHONE_RE = re.compile(r"01\d-?\d{3,4}-?\d{4}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
COMPLEX_KEYS = {
    "sitecode", "site", "siteurl", "site_url", "sitename", "site_name", "site_zone",
    "bldgzonnm", "aptindex", "aptid", "sitelatitude", "sitelongitude", "host", "ip",
    "topic", "mqtt_topic", "filter", "parkingloturl", "remotecallurl",
}


def shape(v: str) -> str:
    """Keep the format, hide the content: digits->9, letters->a/A, Hangul->가."""
    out = []
    for ch in v:
        if ch.isdigit():
            out.append("9")
        elif "가" <= ch <= "힣":
            out.append("가")
        elif ch.isascii() and ch.isalpha():
            out.append("A" if ch.isupper() else "a")
        else:
            out.append(ch)
    return "".join(out)


class Masker:
    def __init__(self, hide_complex: bool):
        self.values: dict[str, str] = {}
        self.hide_complex = hide_complex

    def add(self, value, label: str | None = None):
        if value is None:
            return
        s = str(value)
        hangul = any("가" <= ch <= "힣" for ch in s)
        if len(s) < (2 if hangul else 4) or s in ("null", "None", "true", "false"):
            return
        self.values[s] = label or (f"<masked len={len(s)}>" if len(s) > 24 else shape(s))

    def add_home(self, dong: str, ho: str):
        if dong and ho:
            self.values[f"{dong}/{ho}"] = f"{shape(dong)}/{shape(ho)}"
            self.values[f"{dong}-{ho}"] = f"{shape(dong)}-{shape(ho)}"

    def text(self, s: str) -> str:
        for v in sorted(self.values, key=len, reverse=True):
            if v in s:
                s = s.replace(v, self.values[v])
        s = PLATE_RE.sub(lambda m: shape(m.group(0)), s)
        s = PHONE_RE.sub(lambda m: shape(m.group(0)), s)
        return EMAIL_RE.sub("<email>", s)

    def obj(self, o, key: str = ""):
        k = key.lower()
        if self.hide_complex and k in COMPLEX_KEYS and o is not None:
            return "<complex>"
        if isinstance(o, dict):
            return {kk: self.obj(v, kk) for kk, v in o.items()}
        if isinstance(o, list):
            return [self.obj(v, key) for v in o]
        if isinstance(o, str):
            if o and (k in SECRET_KEYS or SECRET_KEY_RE.search(k)):
                if o in self.values:
                    return self.values[o]
                self.add(o)
                return f"<masked len={len(o)}>" if len(o) > 24 else shape(o)
            return self.text(o)
        if isinstance(o, (int, float)) and not isinstance(o, bool):
            if k in SECRET_KEYS or SECRET_KEY_RE.search(k):
                return shape(str(o))
        return o

# ---------------------------------------------------------------- record


class Record:
    def __init__(self, path: str, masker: Masker):
        self.path = path
        self.m = masker
        self.step = "start"
        self.events: list[dict] = []
        self.meta: dict = {}
        self.answers: dict = {}
        self.lock = threading.Lock()
        self.t0 = time.time()
        self.save_warned = False

    def add(self, kind: str, **data):
        ev = {"t": round(time.time() - self.t0, 2),
              "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "step": self.step, "kind": kind, **data}
        with self.lock:
            self.events.append(ev)
        self.save()
        return ev

    def save(self):
        with self.lock:
            doc = {"test_version": TEST_VERSION, "meta": self.meta,
                   "answers": self.answers, "events": self.events}
            text = json.dumps(self.m.obj(doc), ensure_ascii=False, indent=1)
            tmp = self.path + ".tmp"

            def private_file(path, flags):
                return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0), 0o600)

            for attempt in range(3):
                try:
                    with open(tmp, "w", encoding="utf-8", opener=private_file) as f:
                        f.write(text)
                    os.replace(tmp, self.path)
                    return
                except OSError:
                    time.sleep(0.2 * (attempt + 1))
            try:
                with open(self.path, "w", encoding="utf-8", opener=private_file) as f:
                    f.write(text)
            except OSError as e:
                if not self.save_warned:
                    self.save_warned = True
                    say(f"   (could not write the output file yet: {e}; will keep trying)")

# ---------------------------------------------------------------- ui


def say(msg: str):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "ascii"
        print(msg.encode(enc, "replace").decode(enc), flush=True)


def ask(prompt: str, default: str = "") -> str:
    try:
        v = input(prompt).strip()
    except EOFError:
        v = ""
    return v or default


def yes(prompt: str, default: bool = False) -> bool:
    v = ask(f"{prompt} [{'Y/n' if default else 'y/N'}] ").lower()
    return default if not v else v in ("y", "yes")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

# ---------------------------------------------------------------- test


class TabletTest:
    def __init__(self, args):
        self.args = args
        self.m = Masker(args.hide_complex)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.out = os.path.abspath(args.out or f"bestin3_tablet_{stamp}.json")
        self.rec = Record(self.out, self.m)
        self.pad = PADS["ipark"]
        self.state = self.load_state()
        # Same shape as the app's id: "andbz_" + Android ID (16 hex). Kept between runs.
        self.device_id = self.state.get("device_id") or "andbz_" + uuid.uuid4().hex[:16]
        self.m.add(self.device_id, "<tablet-device>")
        self.uid = ""
        self.pw_enc = ""           # kept in memory only, for a re-login if the account login ends
        self.rsp: dict = {}        # UNI0001 body
        self.auth = ""             # <vendor>_<mbrId>_TABLET
        self.login: dict = {}      # UNI1004 body
        self.token = ""
        self.token_at = 0.0        # when the current home token was issued
        self.token_no = 0
        self.unite_div = ""
        self.features: dict = {}   # name -> UNI2002 feature
        self.units: dict = {}      # featureName -> [(featureId, unitName, unitState, unit dict)]
        self.mqtt = None
        self.mqtt_msgs: list = []
        self.mqtt_connected = False
        self.mqtt_info: dict = {}
        self.last_call = 0.0
        self.last_start = 0.0
        self.http = urllib.request.build_opener(
            NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    # ------------------------------------------------ local state (no secrets)

    @staticmethod
    def load_state() -> dict:
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                s = json.load(f)
            return s if isinstance(s, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_state(self):
        self.state.update({"device_id": self.device_id, "vendor": self.pad.vendor,
                           "unite_div": self.unite_div})
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(self.state, f)
        except OSError:
            pass

    # ------------------------------------------------ transport

    def base_header(self, trcode: str) -> dict:
        """The envelope fields bizMOB adds around the page's header."""
        return {"result": True, "error_code": "", "error_text": "", "message_version": "",
                "login_session_id": "", "trcode": trcode}

    def header(self, trcode: str) -> dict:
        """uniteUtil.requestTr's default Pad header: no pageId."""
        tok = self.rsp.get("tokenInfo") or {}
        info = (f"{self.login.get('siteCode')}/{self.login.get('identifier')}"
                if self.login else self.pad.info_before)
        return {**self.base_header(trcode), "info_text": info, "authorization": self.auth,
                "access_token": self.token, "appType": self.pad.app_type,
                "refreshTknVal": tok.get("refreshTknVal", ""), "tknVal": tok.get("tknVal", ""),
                "appVendor": self.pad.app_type, "uniteDiv": self.unite_div}

    def own_header(self, trcode: str, fields: dict) -> dict:
        """A page's own _oHeader: the Pad merges in only appType and appVendor."""
        return {**self.base_header(trcode), **fields,
                "appType": self.pad.app_type, "appVendor": self.pad.app_type}

    def tr(self, trcode: str, body: dict | None = None, header: dict | None = None,
           label: str = "", quiet: bool = False) -> dict:
        h = header if header is not None else self.header(trcode)
        msg = {"header": h, "body": body or {}}
        data = urllib.parse.urlencode({"message": json.dumps(msg, ensure_ascii=False)}).encode()

        def make():
            return urllib.request.Request(f"{SERVER}/{trcode}.json", data=data, headers={
                "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "okhttp/4.12.0"})

        status, raw, err, ms = self.send(make(), self.args.timeout)
        retried = False
        if (err or (status or 0) >= 500) and trcode not in NO_RETRY:
            self.rec.add("tr_dropped", trcode=trcode, label=label, http=status, error=err, ms=ms)
            time.sleep(RETRY_WAIT)
            status, raw, err, ms = self.send(make(), self.args.timeout)
            retried = True
        try:
            resp = json.loads(raw) if raw else None
        except ValueError:
            resp = None
        out = dict(resp) if isinstance(resp, dict) and status == 200 else {}
        for k in ("header", "body"):
            if not isinstance(out.get(k), dict):
                out[k] = {}
        hd, b = out["header"], out["body"]
        if trcode in SHAPE_ONLY:
            logged = {"header": {k: hd.get(k) for k in ("result", "error_code", "error_text")},
                      "body": {"isSuccess": b.get("isSuccess"), "returnMsg": b.get("returnMsg"),
                               "keys": sorted(b)}}
            request = {"header": {k: h.get(k) for k in ("appType", "appVendor", "uniteDiv", "info_text")},
                       "header_keys": sorted(h), "body_keys": sorted(body or {})}
        else:
            logged, request = out, msg
        self.rec.add("tr", trcode=trcode, label=label, request=request, http=status, ms=ms,
                     retried=retried, error=err, response=logged)
        if not quiet:
            extra = ""
            if "isSuccess" in b:
                extra = f" isSuccess={b.get('isSuccess')} {self.m.text(str(b.get('returnMsg') or ''))}".rstrip()
            say(f"   {trcode:8} {label[:30]:30} http={status} result={hd.get('result')} "
                f"{hd.get('error_code') or ''}{extra} ({ms} ms){' ' + err if err else ''}")
        return out

    def send(self, req, timeout) -> tuple:
        wait = self.last_call + CALL_GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        t = self.last_start = time.time()
        status, raw, err = None, "", None
        try:
            with self.http.open(req, timeout=timeout) as r:
                status = r.status
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                raw = e.read().decode("utf-8", "replace")
            except Exception as e2:  # noqa: BLE001
                err = f"{type(e2).__name__}: {e2}"
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
        self.last_call = time.time()
        return status, raw, err, int((time.time() - t) * 1000)

    @staticmethod
    def ok(resp: dict) -> bool:
        return (resp.get("header", {}).get("result") is True
                and (resp.get("body") or {}).get("isSuccess", True) is True)

    @staticmethod
    def code(resp: dict) -> str:
        return str((resp.get("header") or {}).get("error_code") or "")

    def run_step(self, name: str, fn, *a):
        self.rec.step = name
        say(f"\n== {name}")
        try:
            return fn(*a)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001
            try:
                self.rec.add("crash", error=f"{type(e).__name__}: {e}", trace=traceback.format_exc())
            except Exception:  # noqa: BLE001
                pass
            say(f"   (this step failed: {type(e).__name__}: {e}; recorded, continuing)")
        return None

    def sub_test(self, label, fn, *a):
        try:
            return fn(*a)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001
            try:
                self.rec.add("crash", test=label, error=f"{type(e).__name__}: {e}",
                             trace=traceback.format_exc())
            except Exception:  # noqa: BLE001
                pass
            say(f"   ({label} failed: {type(e).__name__}: {e}; recorded, continuing)")
        return None

    # ------------------------------------------------ steps: environment and account

    def step_env(self):
        mods = {}
        for mod in ("cryptography", "Crypto", "paho.mqtt"):
            try:
                m = __import__(mod, fromlist=["x"])
                mods[mod] = getattr(m, "__version__", "present")
            except ImportError:
                mods[mod] = None
        self.rec.meta.update({
            "python": sys.version.split()[0], "platform": platform.platform(), "modules": mods,
            "local_time": datetime.now().astimezone().isoformat(),
            "hide_complex": self.args.hide_complex, "reused_state": bool(self.state),
        })

    def app_version(self) -> str:
        return f"{self.pad.version}_{self.pad.content}"

    def account_login(self, label: str) -> dict:
        """UNI0001 as the Pad's PLO0020 sends it (own header {})."""
        body = {
            "loginId": self.uid, "loginPasswd": self.pw_enc,
            "connInfo": {"appVerVal": self.app_version(), "cellMdlNm": "", "connIpVal": "",
                         "loginSctCd": "10", "macAddr": "", "osSctCd": "10",
                         "osVerVal": "14", "uuidVal": self.device_id},
            "otsdLinkInfo": {"otsdCertId": ""},
        }
        if self.pad.send_iv:
            body["iv"] = AES_IV.decode()
        return self.tr("UNI0001", body, header=self.own_header("UNI0001", {}), label=label)

    def take_account(self, r: dict):
        self.rsp = r.get("body") or {}
        info = self.rsp.get("mbrBaseInfo") or {}
        for k in ("mbrId", "loginId", "mbrNm", "cellNo", "emailAddr"):
            self.m.add(info.get(k))
        tok = self.rsp.get("tokenInfo") or {}
        self.m.add(tok.get("tknVal"), "<rsp-token>")
        self.m.add(tok.get("refreshTknVal"), "<rsp-refresh-token>")
        self.auth = f"{self.pad.vendor}_{info.get('mbrId', '')}_TABLET"
        self.m.add(self.auth, f"{self.pad.vendor}_<mbrId>_TABLET")

    def step_login(self):
        default = "2" if self.state.get("vendor") == "ipark" else "1"
        say("   Which app do you use? 어떤 앱을 쓰시나요?\n"
            "     1) 베스틴스마트홈3.0\n"
            "     2) 아이파크홈")
        self.pad = PADS["ipark"] if ask(f"   1/2 [{default}]: ", default) == "2" else PADS["bestin"]
        say("   Use the app's ID and password. 앱의 아이디와 비밀번호를 입력해 주세요.")
        self.uid = ask("   App ID / 앱 아이디: ")
        if not self.uid:
            return False
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            pw = getpass.getpass("   Password / 비밀번호(입력이 보이지 않아요): ").strip()
        if not pw:
            return False
        self.m.add(self.uid, "<login-id>")
        self.pw_enc = aes_password(pw)
        self.m.add(self.pw_enc, "<encrypted-password>")
        self.rec.meta.update({"vendor": self.pad.vendor, "app_type": self.pad.app_type,
                              "app_version": self.app_version()})
        r = self.account_login("account login (tablet)")
        hd = r.get("header", {})
        if not self.ok(r) or not ((r.get("body") or {}).get("mbrBaseInfo") or {}).get("mbrId"):
            say(f"   Login failed / 로그인 실패: {hd.get('error_code')} {hd.get('error_text')}")
            say("   Not retrying, to avoid a lockout. / 계정 잠금을 막기 위해 다시 시도하지 않아요.")
            self.uid = self.pw_enc = ""
            return False
        self.take_account(r)
        info = self.rsp.get("mbrBaseInfo") or {}
        self.rec.meta["account"] = {"status": info.get("mbrAdmsStatCd"),
                                    "body_keys": sorted(self.rsp.keys())}
        say("   Account login OK / 계정 로그인에 성공했어요.")
        return True

    # ------------------------------------------------ steps: home login and registration

    def home_login(self, label: str) -> dict:
        """UNI1004 as PLO0021.login and uniteUtil.tokenUpdate send it. Also the token renewal."""
        body = {"pushToken": "", "vendor": self.pad.vendor,
                "mbrId": (self.rsp.get("mbrBaseInfo") or {}).get("mbrId")}
        return self.tr("UNI1004", body, header=self.own_header("UNI1004", {
            "info_text": "", "authorization": self.auth, "uniteDiv": self.unite_div}), label=label)

    def take_home(self, r: dict) -> bool:
        b = r.get("body") or {}
        if not (self.ok(r) and b.get("isSuccess") is True and b.get("accessToken")
                and b.get("siteCode") and b.get("identifier")):
            return False
        if self.login and (b["siteCode"], b["identifier"]) != (self.login["siteCode"], self.login["identifier"]):
            return False
        self.login = b
        self.token = b["accessToken"]
        self.token_at = time.time()
        self.token_no += 1
        self.m.add(self.token, f"<access-token-{self.token_no}>")
        if self.m.hide_complex:
            self.m.add(b["siteCode"], "<site>")
            self.m.add(b.get("siteName"), "<site-name>")
        self.m.add(b.get("authKey"), "<wallpad-auth-key>")
        self.m.add(b.get("alias"))
        ident = str(b.get("identifier", ""))
        if "/" in ident:
            self.m.add_home(*ident.split("/", 1))
        return True

    def step_home(self):
        self.unite_div = self.state.get("unite_div", "") if self.state.get("vendor") == self.pad.vendor else ""
        r = self.home_login("home login (tablet)")
        b = r.get("body") or {}
        first = {"ok": self.ok(r) and b.get("isSuccess") is True, "error_code": self.code(r),
                 "returnMsg": b.get("returnMsg"), "unite_div": self.unite_div}
        self.rec.meta["first_home_login"] = first
        if self.take_home(r):
            say("   This account already has the tablet registered. / 이미 태블릿으로 등록되어 있어요.")
            return self.after_home()
        needs_reg = "장치" in str(b.get("returnMsg") or "") or self.code(r) == "UNI1004COM0006"
        if not needs_reg:
            say("   Home login failed for another reason; stopping. / 다른 이유로 집 로그인에 실패해서 멈춰요.")
            return False
        if not self.sub_test("registration", self.register):
            return False
        r = self.home_login("home login after registration")
        if not self.take_home(r):
            say("   Home login still fails after registration. / 등록 후에도 집 로그인에 실패했어요.")
            return False
        return self.after_home()

    def after_home(self):
        L = self.login
        self.save_state()
        self.rec.meta.update({"login_keys": sorted(L.keys()), "expire_min": L.get("expireMin"),
                              "expired_min": L.get("expiredMin"), "unite_div_used": self.unite_div})
        say(f"   Home login OK. expireMin={L.get('expireMin')!r} expiredMin={L.get('expiredMin')!r}")
        return True

    def register(self) -> bool:
        """PLO0015: complex list (UNI9999), code request (UNI1002), code check (UNI1003), space (UNI0030)."""
        say("\n   This account has no tablet registered yet. One-time registration follows.\n"
            "   이 계정에는 아직 태블릿이 등록되어 있지 않아요. 한 번만 등록하면 돼요.")
        r = self.tr("UNI9999", {"device_type": "tablet", "vendor": self.pad.vendor},
                    header=self.own_header("UNI9999", {}), label="complex list (tablet)")
        sites = [s for s in (r.get("body") or {}).get("siteInfoList") or [] if isinstance(s, dict)]
        self.rec.meta["complex_list"] = {"count": len(sites),
                                         "entry_keys": sorted({k for s in sites for k in s})}
        if not sites:
            say("   No complex list. / 단지 목록을 받지 못했어요.")
            return False
        site = None
        while site is None:
            q = ask("   Part of your complex name (as in the app) / 단지 이름 일부(앱에 표시된 대로): ")
            if not q:
                return False
            hits = [s for s in sites if q.replace(" ", "") in str(s.get("name", "")).replace(" ", "")]
            if not hits:
                say("   No match, try a shorter word. / 일치하는 단지가 없어요. 더 짧게 입력해 주세요.")
                continue
            for i, s in enumerate(hits[:20], 1):
                say(f"     {i}) {s.get('location', '')} {s.get('name', '')}")
            pick = ask("   Number / 번호: ")
            if pick.isdigit() and 1 <= int(pick) <= min(len(hits), 20):
                site = hits[int(pick) - 1]
        self.m.add(site.get("code"), "<site>")
        self.m.add(site.get("name"), "<site-name>")
        self.m.add(site.get("url"), "<site-url>")
        self.rec.meta["picked_complex"] = {"version": site.get("version"), "keys": sorted(site)}
        dong = ask("   Building (동) number / 동: ").strip()
        ho = ask("   Unit (호) number / 호: ").strip()
        if not (dong and ho):
            return False
        self.m.add_home(dong, ho)
        ident = f"{dong}/{ho}"
        alias = "HA"
        version = str(site.get("version") or "")
        hdr = {"authorization": self.auth, "uniteDiv": version}
        say("\n   -> On the WALLPAD open 설정 > 모바일 기기등록 > 등록(+), then press Enter here.\n"
            "      월패드에서 설정 > 모바일 기기등록 > 등록(+)을 누른 뒤, 여기에서 Enter를 눌러 주세요.")
        ask("      [Enter] ")
        r = self.tr("UNI1002", {"alias": alias, "identifier": ident, "site": site.get("code")},
                    header=self.own_header("UNI1002", hdr), label="request wallpad code")
        b = r.get("body") or {}
        if not (self.ok(r) and b.get("isSuccess")):
            msg = str(b.get("returnMsg") or "")
            self.rec.meta["registration"] = {"uni1002": "already registered" if "등록되" in msg else "failed",
                                             "error_code": self.code(r)}
            if "등록되" in msg:
                # The app offers a reset (UNI1112) here. That would remove an existing tablet, so never.
                say("   The server says a tablet is already registered for this home. Stopping here,\n"
                    "   without resetting anything. / 이 세대에는 이미 태블릿이 등록되어 있어요. 아무것도\n"
                    "   초기화하지 않고 여기서 멈춰요.")
            return False
        self.m.add(b.get("transaction"), "<transaction>")
        code = ""
        while not (code.isdigit() and len(code) == 6):
            code = ask("   6-digit code on the wallpad / 월패드에 표시된 6자리 인증번호: ").strip()
            if not code:
                return False
        self.m.add(code, "<wallpad-code>")
        r = self.tr("UNI1003", {
            "mbrId": (self.rsp.get("mbrBaseInfo") or {}).get("mbrId"), "vendor": self.pad.vendor,
            "password": code, "transaction": b.get("transaction"),
            "alias": alias, "identifier": ident, "site": site.get("code"),
            "site_zone": site.get("location"), "site_name": site.get("name"), "site_url": site.get("url"),
            "pushToken": "", "app_ver": self.pad.version, "os_type": "2", "os_ver": "14",
            "model": "bestin3-tablet-test", "device_type": "Tablet",
        }, header=self.own_header("UNI1003", hdr), label="send wallpad code")
        b3 = r.get("body") or {}
        ok = self.ok(r) and b3.get("isSuccess") is True
        self.rec.meta["registration"] = {"uni1002": "ok", "uni1003": ok, "error_code": self.code(r)}
        if not ok:
            say("   The code was not accepted. / 인증번호가 확인되지 않았어요.")
            return False
        self.unite_div = version
        self.save_state()
        r = self.tr("UNI0030", {"bldgZonNm": site.get("name"), "dong": dong, "ho": ho,
                                "mbrId": (self.rsp.get("mbrBaseInfo") or {}).get("mbrId")},
                    label="register space")
        self.rec.meta["registration"]["uni0030"] = self.ok(r)
        say("   Tablet registered. / 태블릿 등록을 마쳤어요.")
        return True

    # ------------------------------------------------ steps: reads

    def status_body(self, name, fid):
        return {"reserveAll": "", "featureId": fid, "featureName": name,
                "site": self.login.get("siteCode"), "identifier": self.login.get("identifier")}

    def step_reads(self):
        r = self.tr("UNI1208", label="MQTT connection info")
        self.mqtt_info = r.get("body") or {}
        self.m.add(self.mqtt_info.get("password"), "<mqtt-password>")
        self.m.add(self.mqtt_info.get("userName"), "<mqtt-user>")
        self.m.add(self.mqtt_info.get("ip"), "<mqtt-host>")
        self.rec.meta["mqtt_info_keys"] = sorted(self.mqtt_info)
        # PLO0021.reqFeatures: own reduced header.
        r = self.tr("UNI2002", header=self.own_header("UNI2002", {
            "info_text": f"{self.login['siteCode']}/{self.login['identifier']}",
            "authorization": self.auth, "access_token": self.token}), label="device features")
        for f in (r.get("body") or {}).get("features") or []:
            try:
                if int(f.get("quantity") or 0) > 0 and f.get("name") not in APPLIANCES:
                    self.features[f["name"]] = f
            except (TypeError, ValueError, KeyError, AttributeError):
                pass
        self.rec.meta["features"] = {k: [v.get("quantity"), v.get("option")] for k, v in self.features.items()}
        say(f"   Features: {self.rec.meta['features']}")
        for name, f in self.features.items():
            self.sub_test(f"{name} read", self.read_feature, name, f)
        self.rec.meta["units"] = {n: [[fid, un, st] for fid, un, st, _ in lst] for n, lst in self.units.items()}
        # Reads the integration may use, to see which the tablet route allows.
        now = datetime.now()
        reads = [
            ("UNI2007", {}, "home screen features"),
            ("UNI3301", {"viewType": "all", "energyType": "daily", "year": str(now.year),
                         "month": str(now.month), "day": "", "limit": "", "skip": ""}, "energy daily"),
            ("UNI3601", {}, "lobby list"),
            ("UNI1202", {"skip": "0", "limit": "20", "viewType": "scope"}, "notifications"),
            ("UNI3701", {"viewType": "scope", "limit": "10", "skip": "0"}, "visitors"),
            ("UNI3801", {"viewType": "scope", "limit": "10", "skip": "0"}, "parcels"),
            ("UNI3401", {}, "visitor cars"),
            ("UNI2101", {"limit": 24, "skip": 0, "viewType": "scope", "weatherTime": ""}, "weather"),
        ]
        allowed = {}
        for trc, body, label in reads:
            allowed[trc] = self.ok(self.tr(trc, body, label=label))
        self.rec.meta["tablet_reads_ok"] = allowed

    def read_feature(self, name, f):
        """featureId "all" first (what each Pad page reads), then each id for per-room features."""
        found = []
        r = self.tr("UNI2003", self.status_body(name, "all"), label=f"{name} all")
        rooms = (r.get("body") or {}).get("roomList") or []
        qty = int(f.get("quantity") or 1)
        if name == "sysaircon" and rooms:
            # PHC0060: one room in the reply, each unit is an AC with featureId = position + 1.
            for i, u in enumerate(rooms[0].get("unitList") or [], 1):
                found.append((str(i), u.get("unitName"), u.get("unitState"), u))
        elif name in ("thermostat", "hybridcooktop", "gas", "cooktop", "ventil", "mode") and rooms:
            # These pages use a fixed featureId "1"; rooms are units.
            for room in rooms:
                for u in room.get("unitList") or []:
                    found.append(("1", u.get("unitName"), u.get("unitState"), u))
        else:
            # Per-room features (lights, outlets). "all" fails for electric, so read each id.
            for fid in [str(i) for i in range(1, min(qty, 16) + 1)]:
                r = self.tr("UNI2003", self.status_body(name, fid), label=f"{name} {fid}")
                for room in (r.get("body") or {}).get("roomList") or []:
                    self.m.add(room.get("roomName"))
                    for u in room.get("unitList") or []:
                        found.append((fid, u.get("unitName"), u.get("unitState"), u))
        self.units[name] = [x for x in found if x[1]]
        if name in ("light", "livinglight", "smartlight"):
            self.tr("UNI2008", {"dev_num": "1"}, label=f"all-off switch {name} 1")

    # ------------------------------------------------ MQTT

    def step_mqtt(self):
        info = self.mqtt_info
        if not (info.get("ip") and info.get("webport")):
            say("   No MQTT info; skipping. / MQTT 정보가 없어 건너뛰어요.")
            return
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            say("   paho-mqtt not installed; skipping MQTT.")
            return
        topic = f"/hdc/status/{self.login['siteCode']}/{self.login['identifier']}"
        cid = "hdcUnite-" + self.device_id
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, transport="websockets")
        except AttributeError:
            client = mqtt.Client(client_id=cid, transport="websockets")
        client.ws_set_options(path="/mqtt")
        client.suppress_exceptions = True
        client.username_pw_set(info.get("userName"), info.get("password"))
        done = threading.Event()
        state = {"connects": 0}

        def on_connect(c, u, flags, rc, props=None):
            ok = (rc == 0) or (hasattr(rc, "is_failure") and not rc.is_failure)
            state["connects"] += 1
            self.mqtt_connected = ok
            self.rec.add("mqtt_connect" if state["connects"] == 1 else "mqtt_reconnect", rc=str(rc), ok=ok)
            if ok:
                c.subscribe(topic, qos=1)
            done.set()

        def on_disconnect(c, u, *a):
            self.mqtt_connected = False
            self.rec.add("mqtt_disconnect", detail=[str(x) for x in a])

        def on_message(c, u, msg):
            payload = msg.payload.decode("utf-8", "replace")
            parts = payload.split("_", 3)
            self.mqtt_msgs.append((time.time(), payload))
            self.rec.add("mqtt", payload=payload, retain=bool(msg.retain),
                         parsed=parts if len(parts) == 4 else None)
            say(f"   [MQTT] {self.m.text(payload)}")

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        try:
            client.connect(info["ip"], int(info["webport"]), keepalive=10)
            client.loop_start()
            done.wait(10)
        except Exception as e:  # noqa: BLE001
            self.rec.add("mqtt_error", error=f"{type(e).__name__}: {e}")
        say(f"   MQTT connected={self.mqtt_connected}")
        self.rec.meta["mqtt_connected"] = self.mqtt_connected
        if self.mqtt_connected:
            self.mqtt = client
            self.rec.meta["mqtt_state"] = state
        else:
            try:
                client.loop_stop()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------ controls

    def reread(self, name, fid, unit) -> str | None:
        r = self.tr("UNI2003", self.status_body(name, fid), label=f"read back {name} {fid}")
        for room in (r.get("body") or {}).get("roomList") or []:
            for u in room.get("unitList") or []:
                if isinstance(u, dict) and u.get("unitName") == unit:
                    return u.get("unitState")
        return None

    def control(self, name, fid, unit, state, label, extra=None) -> bool:
        """UNI2004 with the Pad's default header. Waits for the MQTT echo (or 3 s)."""
        body = {"featureId": fid, "featureName": name, "isAll": "N", "mode": "",
                "unitName": unit, "unitState": state, **(extra or {})}
        n0 = len(self.mqtt_msgs)
        r = self.tr("UNI2004", body, label=label)
        t = self.last_start
        echo = None
        for _ in range(20 if self.mqtt_connected else 6):
            hit = [w for w, p in self.mqtt_msgs[n0:] if p.startswith(name + "_") and w >= t]
            if hit:
                echo = int((hit[0] - t) * 1000)
                break
            time.sleep(0.5)
        time.sleep(1)
        self.rec.add("control_result", label=label, sent=state, reply_ok=self.ok(r),
                     return_msg=(r.get("body") or {}).get("returnMsg"), mqtt_echo_ms=echo)
        return self.ok(r)

    def cycle(self, key, name, fid, unit, orig, changes, restore, same):
        """Send each change, read back, then always restore. `same` compares the settings."""
        res = {"unit": [name, fid, unit], "orig": orig}
        self.rec.meta[f"{key}_test"] = res
        try:
            for label, value, extra in changes:
                ok = self.control(name, fid, unit, value, f"{key} {label}", extra)
                res[label] = {"sent": value, "reply_ok": ok, "after": self.reread(name, fid, unit)}
                if not ok:
                    break
        finally:
            value, extra = restore
            self.control(name, fid, unit, value, f"{key} restore", extra)
            back = self.reread(name, fid, unit)
            res["restored"] = back
            res["restore_ok"] = back is not None and same(orig, back)
            if not res["restore_ok"]:
                say(f"   ! Check {name} {unit} in the app; restore not confirmed.\n"
                    "     앱에서 기기 상태를 확인해 주세요. 원래대로 돌아갔는지 확인되지 않았어요.")
        say(f"   {key}: {self.m.obj(res)}")
        self.rec.save()

    @staticmethod
    def fields(state, n):
        return str(state or "").split("/")[:n]

    def step_controls(self):
        if not yes("\n   Change a light, a heating room and an AC setting, then put each back?\n"
                   "   조명, 난방, 에어컨 설정을 하나씩 바꾼 뒤 원래대로 되돌릴까요?", True):
            self.rec.answers["controls"] = "declined"
            return
        self.sub_test("light", self.test_light)
        self.sub_test("heating", self.test_heat)
        self.sub_test("aircon", self.test_aircon)
        self.sub_test("cooktop", self.test_cooktop)
        self.sub_test("elevator", self.test_elevator)

    def test_light(self):
        for name in ("smartlight", "light", "livinglight"):
            for fid, unit, st, u in self.units.get(name, []):
                if st not in ("on", "off"):
                    continue
                extra = None
                if name == "smartlight":
                    # PHC0010_2 sends dimming and color with every switch.
                    d = u.get("dimming", u.get("smartlightDimming"))
                    c = u.get("color", u.get("smartlightColor"))
                    extra = {"dimming": "null" if d in (None, "") else str(d),
                             "color": "null" if c in (None, "") else str(c)}
                flip = "off" if st == "on" else "on"
                self.cycle("light", name, fid, unit, st, [("flip", flip, extra)], (st, extra),
                           lambda a, b: a == b)
                return

    def test_heat(self):
        # PHC0020: featureId "1", unitName roomN, unitState "<on|off>/<set>".
        for fid, unit, st, _ in self.units.get("thermostat", []):
            p = self.fields(st, 3)
            if len(p) < 2 or p[0] != "on":
                continue
            try:
                setp = float(p[1])
            except ValueError:
                continue
            if not 6 <= setp <= 38:
                continue
            self.cycle("heat", "thermostat", fid, unit, st,
                       [("plus05", f"on/{setp + 0.5:.1f}", None),
                        ("off", f"off/{p[1]}", None)],
                       (f"on/{p[1]}", None),
                       lambda a, b: self.fields(a, 2) == self.fields(b, 2))
            return

    def test_aircon(self):
        # PHC0060: unitState "<on|off>/<mode>/<fan>/<set>/<current>". Only units that are off,
        # so nothing starts cooling; power-on is a separate question.
        for fid, unit, st, _ in self.units.get("sysaircon", []):
            p = self.fields(st, 5)
            if len(p) < 5 or p[0] != "off":
                continue
            try:
                setp = float(p[3])
            except ValueError:
                continue
            if not 18 <= setp <= 30:
                continue
            new_set = f"{setp + 1 if setp < 30 else setp - 1:g}"
            new_mode = "cool" if p[1] != "cool" else "dehum"
            changes = [("setpoint", "/".join([p[0], p[1], p[2], new_set, p[4]]), None),
                       ("mode", "/".join([p[0], new_mode, p[2], p[3], p[4]]), None)]
            if yes(f"   Also switch {unit} ON for a few seconds? / {unit}을(를) 몇 초 동안 켜 볼까요?"):
                changes.append(("power_on", "/".join(["on"] + p[1:5]), None))
            self.cycle("aircon", "sysaircon", fid, unit, st, changes, ("/".join(p[:5]), None),
                       lambda a, b: self.fields(a, 4) == self.fields(b, 4))
            return

    def test_cooktop(self):
        # PHC0041/0040/0042 can only close. Opt-in: the resident may have to reopen it by hand.
        for name, target in (("hybridcooktop", "off"), ("gas", "close"), ("cooktop", "close")):
            for fid, unit, st, _ in self.units.get(name, []):
                if self.fields(st, 2)[-1:] not in (["on"], ["open"]):
                    continue
                if not yes(f"   Close {name} {unit} ({st})? Only if no one is cooking; you may have to\n"
                           "   reopen it by hand. / 조리 중이 아닐 때만 진행해 주세요. 다시 열 때는 직접 열어야 할 수\n"
                           "   있어요. 닫을까요?"):
                    return
                ok = self.control(name, fid, unit, target, f"{name} close")
                self.rec.meta["cooktop_test"] = {"orig": st, "sent": target, "reply_ok": ok,
                                                 "after": self.reread(name, fid, unit)}
                return

    def test_elevator(self):
        if not yes("   Call the elevator once (it will really come)? / 엘리베이터를 한 번 호출할까요(실제로 와요)?"):
            return
        r = self.tr("UNI2201", {"dirType": "down"}, label="elevator call")
        self.rec.meta["elevator_test"] = {"reply_ok": self.ok(r)}

    # ------------------------------------------------ the hour

    def poll_once(self, label: str) -> dict:
        name = next((n for n in ("thermostat", "smartlight", "light") if n in self.units), None)
        fid = self.units[name][0][0] if name else "all"
        return self.tr("UNI2003", self.status_body(name or "thermostat", fid), label=label, quiet=True)

    def renew(self, why: str) -> bool:
        """uniteUtil.tokenUpdate: UNI1004 again. If the account login itself ended, log in again."""
        old = self.token
        r = self.home_login(f"token renewal ({why})")
        if self.take_home(r):
            self.rec.add("renewal", why=why, ok=True, new_token=self.token != old)
            return True
        self.rec.add("renewal", why=why, ok=False, error_code=self.code(r))
        if self.pw_enc and self.uid:
            a = self.account_login("account login again")
            if self.ok(a) and ((a.get("body") or {}).get("mbrBaseInfo") or {}).get("mbrId"):
                self.take_account(a)
                r = self.home_login("home login after account login again")
                ok = self.take_home(r)
                self.rec.add("relogin", ok=ok)
                return ok
        return False

    def step_hour(self):
        minutes = self.args.minutes
        if minutes <= 0:
            return
        say(f"\n   Last part: stay connected for {minutes} minutes and check every 5 minutes.\n"
            "   Use your phone app as usual meanwhile. Ctrl+C ends this part early.\n"
            f"   마지막 단계예요. {minutes}분 동안 연결을 유지하면서 5분마다 확인해요. 그동안 휴대폰 앱을\n"
            "   평소처럼 쓰셔도 돼요. Ctrl+C를 누르면 이 단계를 일찍 끝내요.")
        if not yes("   Start? / 시작할까요?", True):
            self.rec.answers["hour"] = "declined"
            return
        start = time.time()
        log = []
        try:
            while time.time() - start < minutes * 60:
                time.sleep(max(0.0, 300 - (time.time() - start) % 300))
                age = int((time.time() - self.token_at) / 60)
                r = self.poll_once(f"hour poll (token age {age} min)")
                entry = {"min": int((time.time() - start) / 60), "token_age_min": age,
                         "ok": self.ok(r), "error_code": self.code(r),
                         "mqtt_connected": self.mqtt_connected, "mqtt_msgs": len(self.mqtt_msgs)}
                if not self.ok(r):
                    # The Pad renews on COM0004 once its hour is over; do the same for any failure.
                    entry["renewed"] = self.renew(entry["error_code"] or "poll failed")
                    entry["ok_after"] = self.ok(self.poll_once("hour poll after renewal"))
                log.append(entry)
                self.rec.meta["hour"] = log
                self.rec.save()
                say(f"   {entry['min']:3} min: read ok={entry['ok']} {entry['error_code']} "
                    f"token age {age} min, MQTT {'on' if self.mqtt_connected else 'off'}, "
                    f"{entry['mqtt_msgs']} messages"
                    + (f", renewed={entry.get('renewed')}" if "renewed" in entry else ""))
        except KeyboardInterrupt:
            say("   (ended early / 일찍 끝냈어요)")
            self.rec.answers["hour"] = f"ended after {int((time.time() - start) / 60)} min"

    def step_questions(self):
        self.rec.answers["phone_app_logged_out"] = ask(
            "\n   Open the official PHONE app now. Did it ask you to log in again? (y/n)\n"
            "   지금 휴대폰의 공식 앱을 열어 보세요. 다시 로그인하라고 하나요? (y/n) ")

    def run(self):
        say(f"BESTIN 3.0 tablet test {TEST_VERSION}. Output file / 결과 파일:\n  {self.out}")
        self.run_step("environment", self.step_env)
        if not self.run_step("account login", self.step_login):
            return self.finish()
        if not self.run_step("home login", self.step_home):
            return self.finish()
        self.run_step("reads", self.step_reads)
        self.run_step("realtime (MQTT)", self.step_mqtt)
        self.run_step("controls", self.step_controls)
        self.run_step("one hour", self.step_hour)
        self.run_step("questions", self.step_questions)
        return self.finish()

    def finish(self):
        self.uid = self.pw_enc = ""
        self.rec.meta["finished"] = True
        self.rec.save()
        if self.mqtt:
            try:
                self.mqtt.disconnect()
                self.mqtt.loop_stop()
            except BaseException:  # noqa: BLE001
                pass
        say(f"\nResult file / 결과 파일:\n  {self.out}\n"
            "Check it for personal details before sharing. / 공유하기 전에 개인정보가 없는지 확인해 주세요.")


LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bestin3_probe_libs")
if os.path.isdir(LIB_DIR):
    sys.path.insert(0, LIB_DIR)


def missing_modules() -> list:
    miss = []
    try:
        import cryptography  # noqa: F401
    except ImportError:
        try:
            import Crypto  # noqa: F401
        except ImportError:
            miss.append("cryptography")
    try:
        import paho.mqtt.client  # noqa: F401
    except ImportError:
        miss.append("paho-mqtt")
    return miss


def check_modules() -> bool:
    miss = missing_modules()
    if not miss:
        return True
    say(f"Missing modules / 필요한 모듈이 없어요: {', '.join(miss)}")
    if yes(f"Install them into {LIB_DIR}? / 이 폴더에 설치할까요?", True):
        subprocess.run([sys.executable, "-m", "pip", "install", "--target", LIB_DIR, *miss])
        if LIB_DIR not in sys.path:
            sys.path.insert(0, LIB_DIR)
        importlib.invalidate_caches()
        if not missing_modules():
            return True
        say("Could not install them. / 설치하지 못했어요.")
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="output file (default bestin3_tablet_<time>.json)")
    ap.add_argument("--hide-complex", action=argparse.BooleanOptionalAction, default=True,
                    help="also mask the complex code, name and server address / 단지 정보도 가리기")
    ap.add_argument("--minutes", type=int, default=75,
                    help="how long the last part stays connected (0 skips it)")
    ap.add_argument("--timeout", type=float, default=20, help="request timeout in seconds")
    args = ap.parse_args()
    try:
        if not check_modules():
            return
    except KeyboardInterrupt:
        return
    t = TabletTest(args)
    try:
        t.run()
    except KeyboardInterrupt:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        t.rec.meta["interrupted_in_step"] = t.rec.step
        say("\nStopped. What was collected so far is saved. / 중단했어요. 지금까지의 내용은 저장했어요.")
        t.finish()
    except Exception as e:  # noqa: BLE001
        t.rec.add("crash", error=f"{type(e).__name__}: {e}", trace=traceback.format_exc())
        t.finish()


if __name__ == "__main__":
    main()
