#!/usr/bin/env python3
"""BESTIN 3.0 probe for ha-bestin-fork issue #27.

Reads what Home Assistant needs from your BESTIN 3.0 home into one JSON file,
with personal data masked. Run it at home: python3 bestin3_probe.py

BESTIN 3.0 세대에서 Home Assistant에 필요한 정보를 읽어 개인정보를 가린 뒤 JSON 파일로
저장해요. 집에서 실행해 주세요: python3 bestin3_probe.py
"""

from __future__ import annotations

import argparse
import base64
import getpass
import importlib
import json
import os
import platform
import random
import re
import signal
import socket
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
from http.cookiejar import CookieJar
from datetime import datetime, timezone

PROBE_VERSION = "1"
SERVER = os.environ.get("BESTIN3_PROBE_SERVER", "https://home-second-server.hdc-smart.com/hdc-unite")
AES_KEY = b"go_mcnc123!00000"  # uniteConst.SECRET_KEY in the app
AES_IV = b"go_hdc1234!00000"   # uniteConst.SECRET_IV
# bizMOB builds app_version as major.minor.versionCode_contentMajor.contentMinor (bizMOB-core.js).
APP_BUILD = {"bestin": ("2", "0", "38", "HDIANP04"), "ipark": ("2", "0", "62", "HDIANP03")}
CONTENT_VER = ("8", "44")
UA =("Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/139.0.0.0 Mobile Safari/537.36")
# 2.0 REST reads the HA integration uses today (all GET, read-only).
REST_READS = [
    "/v2/api/refs/site",
    "/v2/api/features/apply",
    "/v2/api/onepass/doors",
    "/v2/api/meter/monthly/energies?skip=0&limit=1",
    "/v2/api/meter/daily/energies?skip=0&limit=3",
    "/v2/api/cars?skip=0&limit=5",
]
# 2.0 dropped calls that came too fast, so every call here is spaced like the integration's 2.0
# reads (READ_GAP_SECONDS in center.py). A read that gets no reply is retried once, later.
CALL_GAP = 1.0
RETRY_WAIT = 5.0
# Never resent: logins, commands, and anything that moves something real.
NO_RETRY = {"UNI0001", "UNI1004", "UNI0019", "UNI0023", "UNI1007", "UNI2004", "UNI2008", "UNI2021",
            "UNI2201", "UNI3602"}
# Page the app sends each trcode from (header.pageId).
PAGE = {
    "UNI0001": "LO0020", "UNI0019": "LO0020", "UNI0015": "LO0020", "UNI0023": "LO0020",
    "UNI1006": "CM0031", "UNI1007": "CM0031", "UNI1008": "CM0303", "UNI1004": "LO0021", "UNI1208": "LO0021",
    "UNI2002": "LO0021", "UNI0031": "LO0021", "UNI3601": "LO0021", "UNI9999": "LO0015",
    "UNI1204": "HM0010_R", "UNI2007": "HM0010_R", "UNI3301": "HM0010_R", "UNI3401": "HM0010_R",
    "UNI2003": "HC0010", "UNI2004": "HC0010", "UNI2008": "HC0010", "UNI2020": "HC0054",
    "UNI2201": "AC0010", "UNI3603": "MO0022", "UNI3902": "MO0040", "UNI1202": "CM0040",
    "UNI3602": "AC0040", "UNI3701": "AD0050", "UNI3801": "AD0020", "UNI1110": "AC0032",
}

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
    "loginid", "loginpasswd", "password", "passwd", "pw", "tknval", "refreshtknval",
    "accesstoken", "access_token", "access-token", "authorization", "authkey", "auth_key",
    "pushtoken", "push_key", "push_token", "mbrid", "mbrnm", "mbrname", "usernm", "username",
    "alias", "nickname", "name_kor", "cellno", "phone", "phoneno", "mobileno", "telno",
    "emailaddr", "email", "ci", "di", "birthdt", "brthdt", "birthday", "carnumber", "carno",
    "car_number", "carnum", "plate", "device_id", "deviceid", "uuidval", "otsdcertid",
    "twinid", "userid", "mbrid_enc", "key", "transaction", "transaction_id", "sessionid",
    "imageurl", "imagename", "image_url", "image_name", "fileurl", "imageuri", "imgurl",
}
SECRET_KEY_RE = re.compile(r"(?i)(token|tkn|passw|secret|phone|cellno|email|birth|carn(o|um)|plate|cookie)")
PLATE_RE = re.compile(r"\d{2,3}\s?[가-힣]\s?\d{4}")
PHONE_RE = re.compile(r"01\d-?\d{3,4}-?\d{4}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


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
            self._dong, self._ho = str(dong), str(ho)

    def text(self, s: str) -> str:
        for v in sorted(self.values, key=len, reverse=True):
            if v in s:
                s = s.replace(v, self.values[v])
        s = PLATE_RE.sub(lambda m: shape(m.group(0)), s)
        s = PHONE_RE.sub(lambda m: shape(m.group(0)), s)
        s = EMAIL_RE.sub("<email>", s)
        return s

    def obj(self, o, key: str = ""):
        k = key.lower()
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
            if k in ("dong", "ho", "aptdong", "aptho", "dongcode", "dong_no", "ho_no"):
                return shape(o)
            if self.hide_complex and k in ("sitecode", "site", "siteurl", "site_url", "url",
                                           "sitename", "site_name", "bldgzonnm", "aptindex"):
                return shape(o)
            return self.text(o)
        if isinstance(o, (int, float)) and not isinstance(o, bool):
            if k in SECRET_KEYS or SECRET_KEY_RE.search(k):
                return shape(str(o))
            if k in ("sitelatitude", "sitelongitude", "lat", "lng") and self.hide_complex:
                return round(float(o), 1)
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
            doc = {"probe_version": PROBE_VERSION, "meta": self.meta,
                   "answers": self.answers, "events": self.events}
            text = json.dumps(self.m.obj(doc), ensure_ascii=False, indent=1)
            tmp = self.path + ".tmp"
            # On Windows, antivirus or an open viewer can briefly lock the file and os.replace
            # then fails. A failed save must never stop the run: retry, then write in place,
            # and if that fails too, the next event's save tries again.
            for attempt in range(3):
                try:
                    with open(tmp, "w", encoding="utf-8") as f:
                        f.write(text)
                    os.replace(tmp, self.path)
                    return
                except OSError:
                    time.sleep(0.2 * (attempt + 1))
            try:
                with open(self.path, "w", encoding="utf-8") as f:
                    f.write(text)
            except OSError as e:
                if not self.save_warned:
                    self.save_warned = True
                    say(f"   (could not write the output file yet: {e}; will keep trying)")

# ---------------------------------------------------------------- ui

def say(msg: str):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:  # a server text the console can't show must not stop the run
        enc = sys.stdout.encoding or "ascii"
        print(msg.encode(enc, "replace").decode(enc), flush=True)


def ask(prompt: str, default: str = "") -> str:
    try:
        v = input(prompt).strip()
    except EOFError:
        v = ""
    return v or default


def yes(prompt: str, default: bool = False) -> bool:
    d = "Y/n" if default else "y/N"
    v = ask(f"{prompt} [{d}] ").lower()
    if not v:
        return default
    return v.startswith("y")

# ---------------------------------------------------------------- probe

class Probe:
    def __init__(self, args):
        self.args = args
        self.m = Masker(args.hide_complex)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.out = os.path.abspath(args.out or f"bestin3_probe_{stamp}.json")
        self.rec = Record(self.out, self.m)
        self.vendor = "bestin"
        # Same shape as the app's id: "andbz_" + Android ID (16 hex).
        self.device_id = "andbz_" + uuid.uuid4().hex[:16]
        self.m.add(self.device_id, "<probe-device>")
        self.uid = ""              # kept in memory only, for re-login tests
        self.pw_enc = ""
        self.pw_age: int | None = None
        self.before_twins: set | None = None  # None = list could not be read before login
        self.before_count = 0
        self.rsp: dict = {}        # UNI0001 body
        self.auth = ""             # bestin_<mbrId>_PHONE
        self.login: dict = {}      # UNI1004 body
        self.token = ""
        self.unite_div = ""
        self.features: dict = {}   # name -> feature
        self.rooms: dict = {}      # featureName -> {featureId: roomList item}
        self.mqtt = None
        self.mqtt_msgs: list = []
        self.mqtt_connected = False
        self.rest_ok = False
        self.lobbies: list = []      # UNI3601 lobbyList
        self.multivent: dict = {}    # UNI2020 map[0]
        self.visitors: list = []     # last UNI3701 list
        self.mqtt_info: dict = {}    # UNI1208 body
        self.mqtt_seen: dict = {}    # (topic, payload) -> time, to spot duplicate deliveries
        self.mqtt_extra: dict = {}   # subscribe mid -> extra topic filter
        self.last_call = 0.0
        self.last_start = 0.0      # when the last request actually went out (after the gap)
        self.dropped: list = []    # calls that got no reply (timeout, reset, 5xx)
        # Keep cookies like a normal HTTP client, in case the server ties the session to one.
        self.cookies = CookieJar()
        self.http = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ssl.create_default_context()),
            urllib.request.HTTPCookieProcessor(self.cookies))

    # ------------------------------------------------ transport

    def header(self, trcode: str, extra: dict | None = None) -> dict:
        tok = (self.rsp.get("tokenInfo") or {})
        h = {
            "result": True, "error_code": "", "error_text": "", "info_text": "",
            "message_version": "", "login_session_id": "", "trcode": trcode,
            "authorization": self.auth, "access_token": self.token,
            "refreshTknVal": tok.get("refreshTknVal", ""), "tknVal": tok.get("tknVal", ""),
            "appVendor": self.vendor, "appType": "bstin", "uniteDiv": self.unite_div,
            "pageId": PAGE.get(trcode, "HM0010_R"),
        }
        # The app sends "undefined/undefined" until the home login has stored siteCode/identifier.
        h["info_text"] = (f"{self.login.get('siteCode')}/{self.login.get('identifier')}"
                          if self.login else "undefined/undefined")
        if extra:
            h.update(extra)
        return h

    def tr(self, trcode: str, body: dict | None = None, header: dict | None = None,
           label: str = "", quiet: bool = False, full_header: dict | None = None) -> dict:
        h = full_header if full_header is not None else self.header(trcode, header)
        msg = {"header": h, "body": body or {}}
        data = urllib.parse.urlencode({"message": json.dumps(msg, ensure_ascii=False)}).encode()
        def make():
            return urllib.request.Request(f"{SERVER}/{trcode}.json", data=data, headers={
                "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "okhttp/4.12.0"})
        req = make()
        status, raw, err, rh, ms = self.send(req, self.args.timeout)
        retried = False
        if err or (status or 0) >= 500:
            self.dropped.append({"trcode": trcode, "label": label, "http": status, "error": err,
                                 "t": round(time.time() - self.rec.t0, 1)})
            self.rec.meta["dropped_calls"] = self.dropped
            if trcode not in NO_RETRY:
                self.rec.add("tr_dropped", trcode=trcode, label=label, http=status, error=err,
                             response_headers=rh, body=raw, ms=ms)
                time.sleep(RETRY_WAIT)
                req = make()
                status, raw, err, rh, ms = self.send(req, self.args.timeout)
                retried = True
        try:
            resp = json.loads(raw) if raw else None
        except ValueError:
            resp = {"_raw": raw}
        self.rec.add("tr", trcode=trcode, label=label, request=msg, http=status, ms=ms, retried=retried,
                     error=err, response_headers=rh, jar_names_sent=self.cookie_names(req),
                     response=resp)
        # The record above keeps the reply as sent. Callers read header and body as dicts,
        # so an unexpected shape becomes empty here instead of crashing the step.
        out = dict(resp) if isinstance(resp, dict) else {}
        for k in ("header", "body"):
            if k in out and not isinstance(out[k], dict):
                out[k] = {}
        if not quiet:
            hd = out.get("header") or {}
            b = out.get("body") or {}
            ok = hd.get("result")
            extra = ""
            if isinstance(b, dict) and "isSuccess" in b:
                extra = f" isSuccess={b.get('isSuccess')} {b.get('returnMsg') or ''}".rstrip()
            say(f"   {trcode:8} {label:28} http={status} result={ok} "
                f"{hd.get('error_code') or ''}{extra} ({ms} ms){' ' + err if err else ''}")
        return out

    def rest(self, method: str, path: str, body=None, label: str = "", token: str | None = None,
             timeout: float = 10, extra: dict | None = None) -> tuple[int | None, object]:
        base = (self.login.get("siteUrl") or "").rstrip("/")
        url = base + path
        headers = {"User-Agent": UA, "Content-Type": "application/json",
                   "access-token": self.token if token is None else token,
                   **getattr(self, "rest_extra", {}), **(extra or {})}
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        status, raw, err, rh, ms = self.send(req, timeout)
        try:
            resp = json.loads(raw) if raw else None
        except ValueError:
            resp = raw
        self.rec.add("rest", method=method, url=url, label=label, request_headers=headers,
                     request=body, http=status, ms=ms, error=err, response_headers=rh,
                     jar_names_sent=self.cookie_names(req), response=resp)
        say(f"   REST {method:4} {path[:46]:46} http={status} ({ms} ms){' ' + err if err else ''}")
        return status, resp

    def send(self, req, timeout) -> tuple:
        """One HTTP exchange: status, body text, error, reply headers, milliseconds."""
        wait = self.last_call + CALL_GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        t = self.last_start = time.time()
        status, raw, err, rh = None, "", None, None
        try:
            with self.http.open(req, timeout=timeout) as r:
                status, rh = r.status, dict(r.headers.items())
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, rh = e.code, dict(e.headers.items()) if e.headers else None
            try:
                raw = e.read().decode("utf-8", "replace")
            except Exception as e2:  # noqa: BLE001  (connection dropped while reading the error body)
                err = f"{type(e2).__name__}: {e2}"
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
        self.last_call = time.time()
        return status, raw, err, rh, int((time.time() - t) * 1000)

    @staticmethod
    def cookie_names(req) -> list:
        c = req.get_header("Cookie") or req.unredirected_hdrs.get("Cookie") or ""
        return [p.split("=", 1)[0].strip() for p in c.split(";") if p.strip()]

    @staticmethod
    def ok(resp: dict) -> bool:
        return bool(resp.get("header", {}).get("result")) and bool(
            (resp.get("body") or {}).get("isSuccess", True))

    # ------------------------------------------------ steps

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
            except Exception:  # noqa: BLE001  (recording the failure must not end the run)
                pass
            say(f"   (this step failed: {type(e).__name__}: {e}; recorded, continuing)")
        return None

    def step_env(self):
        mods = {}
        for mod in ("cryptography", "Crypto", "paho.mqtt"):
            try:
                m = __import__(mod, fromlist=["x"])
                mods[mod] = getattr(m, "__version__", "present")
            except ImportError:
                mods[mod] = None
        try:
            import paho.mqtt as pm
            mods["paho.mqtt"] = getattr(pm, "__version__", "present")
        except ImportError:
            pass
        self.rec.meta.update({
            "python": sys.version.split()[0], "platform": platform.platform(),
            "modules": mods, "local_time": datetime.now().astimezone().isoformat(),
            "hide_complex": self.args.hide_complex,
        })
        say(f"   python {sys.version.split()[0]}, modules {mods}")

    def app_version(self) -> str:
        major, minor, build, _ = APP_BUILD[self.vendor]
        return f"{major}.{minor}.{build}_{CONTENT_VER[0]}.{CONTENT_VER[1]}"

    def account_login(self, label: str) -> dict:
        """UNI0001 exactly as LO0020.rspLogin sends it."""
        body = {
            "loginId": self.uid, "loginPasswd": self.pw_enc,
            "connInfo": {"appVerVal": self.app_version(), "cellMdlNm": "", "connIpVal": "",
                         "loginSctCd": "10", "macAddr": "", "osSctCd": "10",
                         "osVerVal": "14", "uuidVal": self.device_id},
            "iv": AES_IV.decode(), "otsdLinkInfo": {"otsdCertId": ""},
        }
        return self.tr("UNI0001", body, full_header={
            "result": True, "error_code": "", "error_text": "", "info_text": "",
            "message_version": "", "login_session_id": "", "trcode": "UNI0001",
            "appType": "bstin", "appVendor": self.vendor, "pageId": "LO0020"}, label=label)

    def take_account(self, r: dict):
        self.rsp = r.get("body") or {}
        info = self.rsp.get("mbrBaseInfo") or {}
        for k in ("mbrId", "loginId", "mbrNm", "cellNo", "emailAddr"):
            self.m.add(info.get(k))
        tok = self.rsp.get("tokenInfo") or {}
        self.m.add(tok.get("tknVal"), "<rsp-token>")
        self.m.add(tok.get("refreshTknVal"), "<rsp-refresh-token>")
        self.auth = f"{self.vendor}_{info.get('mbrId', '')}_PHONE"
        self.m.add(self.auth, f"{self.vendor}_<mbrId>_PHONE")

    def step_login(self):
        say("   Which app do you use? 어떤 앱을 쓰시나요?\n"
            "     1) 베스틴스마트홈3.0 (com.hdc.bestinsmarthome)\n"
            "     2) 아이파크홈 (com.hdc.unite)")
        self.vendor = "ipark" if ask("   1/2 [1]: ", "1") == "2" else "bestin"
        say("   Use the app's ID and password. If you sign in with Kakao, Naver, Google or Apple,\n"
            "   your account still has both: see 아이디찾기 and 비밀번호 재설정 on the app's login screen.\n"
            "   앱의 아이디와 비밀번호를 입력해 주세요. 카카오, 네이버, 구글, 애플로 로그인하셔도 계정에는 "
            "아이디와 비밀번호가 있어요. 앱 로그인 화면의 '아이디찾기'와 '비밀번호 재설정'에서 확인할 수 있어요.")
        self.uid = ask("   App ID / 앱 아이디: ")
        pw = getpass.getpass("   Password / 비밀번호(입력이 보이지 않아요): ").strip()  # the app trims too
        self.m.add(self.uid, "<login-id>")
        self.m.add(pw, "<password>")
        self.pw_enc = aes_password(pw)
        self.m.add(self.pw_enc, "<encrypted-password>")
        self.rec.meta["vendor"] = self.vendor
        r = self.account_login("account login")
        hd = r.get("header", {})
        if not hd.get("result"):
            code = hd.get("error_code")
            say(f"   Login failed / 로그인 실패: {code} {hd.get('error_text')}")
            if code in ("UNI0001MES0002", "UNI0001MES0030"):
                say("   Check the ID/password (the same ones as the app). Not retrying, to avoid a lockout.\n"
                    "   아이디와 비밀번호를 확인해 주세요. 계정 잠금을 방지하기 위해 다시 시도하지 않아요.")
            elif code == "UNI0001MES0052":
                say("   Too many wrong passwords. Reset the password in the app, then run this again.\n"
                    "   비밀번호 오류 횟수를 초과했어요. 앱에서 비밀번호를 재설정한 뒤에 다시 실행해 주세요.")
            return False
        self.take_account(r)
        info = self.rsp.get("mbrBaseInfo") or {}
        # The app checks these before the home login (LO0020.checkRspMember).
        try:
            self.pw_age = (datetime.now() - datetime.strptime(str(info.get("passwdSetDt"))[:8], "%Y%m%d")).days
        except ValueError:
            self.pw_age = None
        terms = [a for a in self.rsp.get("agrmAgrInfoList") or []
                 if isinstance(a, dict) and a.get("agrmSctCd") != "POPR"]
        self.rec.meta["account"] = {
            "status": info.get("mbrAdmsStatCd"), "pw_age_days": self.pw_age,
            "terms_pending": [a.get("agrmSctCd") for a in terms if not a.get("agrmCheckState")],
            "diRegYn": self.rsp.get("diRegYn"), "joinChannelYn": info.get("joinChannelYn"),
            "body_keys": sorted(self.rsp.keys()),
        }
        say("   Account login OK / 계정 로그인에 성공했어요.")
        if info.get("mbrAdmsStatCd") not in (None, "10"):
            say(f"   ! Account status {info.get('mbrAdmsStatCd')} ({info.get('mbrAdmsStatCdNm') or ''}), "
                "not active. If the home login fails, open the app once and follow its prompts.\n"
                "   계정이 활성화되어 있지 않아요. 집 로그인이 실패하면 앱을 한 번 열어서 안내에 따라 주세요.")
        return True

    def device_info(self) -> dict:
        """bizMOB.Device.Info, the same keys DeviceInfoPlugin fills in."""
        major, minor, build, key = APP_BUILD[self.vendor]
        return {
            "device_id": self.device_id, "os_type": "Android", "device_os_type": "ANDROID",
            "os_version": "14", "device_os_version": "14", "mobile_number": "",
            "content_major_version": CONTENT_VER[0], "content_minor_version": CONTENT_VER[1],
            "app_major_version": major, "app_minor_version": minor, "app_build_version": build,
            "app_version": self.app_version(), "network_operater_name": "",
            "screen_density": "2.625", "screen_density_dpi": "420",
            "screen_width": "1080", "screen_height": "2400",
            "manufacturer": "probe", "model": "bestin3-probe", "device_type": "Phone",
            "app_key": key, "release_flag": True, "language": "ko", "locale": "ko_KR",
            "status_height": 63, "push_key": "", "carrier_code": "00000", "push_provider_type": "GCM",
        }

    def device_login(self, div: str, label: str) -> dict:
        """UNI1004 exactly as LO0021.login sends it: no tokens in the header."""
        body = {"pushToken": "", "vendor": self.vendor,
                "mbrId": (self.rsp.get("mbrBaseInfo") or {}).get("mbrId"),
                "deviceInfo": self.device_info()}
        return self.tr("UNI1004", body, full_header={
            "result": True, "error_code": "", "error_text": "", "info_text": "",
            "message_version": "", "login_session_id": "", "trcode": "UNI1004",
            "authorization": self.auth, "uniteDiv": div,
            "appType": "bstin", "appVendor": self.vendor, "pageId": "LO0021"}, label=label)

    def device_list(self, label: str) -> list | None:
        """Wallpad registrations on the account (the app's 우리집 정보 page). None if unreadable."""
        r = self.tr("UNI1008", {"allYn": "N", "mbrId": (self.rsp.get("mbrBaseInfo") or {}).get("mbrId"),
                                "vendor": self.vendor}, label=label)
        lst = (r.get("body") or {}).get("deviceList")
        return lst if self.ok(r) and isinstance(lst, list) else None

    def own_entries(self, lst: list | None) -> list:
        """Entries that only the probe can have made: new since login and naming its device id."""
        if not lst or self.before_twins is None:
            return []
        return [d for d in lst if isinstance(d, dict) and d.get("twinId")
                and d["twinId"] not in self.before_twins and self.device_id in json.dumps(d)]

    def home_login_round(self, tried: list) -> dict:
        r: dict = {}
        for div in ("3", "2", ""):
            r = self.device_login(div, f"home login {self.vendor} uniteDiv={div!r}")
            tried.append(f"{self.vendor}:{div}")
            if self.ok(r):
                self.unite_div = div
                self.login = r["body"]
                break
        return r

    def switch_vendor(self, vendor: str):
        self.vendor = vendor
        mbr = (self.rsp.get("mbrBaseInfo") or {}).get("mbrId", "")
        self.auth = f"{vendor}_{mbr}_PHONE"
        self.m.add(self.auth, f"{vendor}_<mbrId>_PHONE")

    def step_device_login(self):
        sites = self.load_valley()
        before = self.device_list("registered devices before home login")
        if before is not None:
            self.before_twins = {d.get("twinId") for d in before if isinstance(d, dict)}
            self.before_count = len(before)
        tried: list = []
        picked = self.vendor
        r = self.home_login_round(tried)
        if not self.login:
            # Same account works in both apps; the home may be registered in the other one.
            self.switch_vendor("bestin" if picked == "ipark" else "ipark")
            r = self.home_login_round(tried)
        if not self.login and (self.pw_age or 0) > 90:
            # The app sends UNI0023 ("change the password later") before the home login.
            self.switch_vendor(picked)
            self.tr("UNI0023", label="postpone password change (as the app does)")
            r = self.home_login_round(tried)
        if not self.login:
            self.switch_vendor(picked)
            say("   Home login failed for every combination. The file still shows why.\n"
                "   집 로그인이 모두 실패했어요. 이유는 파일에 기록되어 있어요.")
            msg = str(((r.get("body") or {}).get("returnMsg")) or "")
            if "장치" in msg or (r.get("header") or {}).get("error_code") == "UNI1004COM0006":
                say("   The server says no home is registered to this account in either app.\n"
                    "   Does the official app show your home after logging in with this same ID?\n"
                    "   두 앱 모두 이 계정에 등록된 집이 없다고 나와요. 같은 아이디로 공식 앱에 로그인했을 때 집이 보이나요?")
            if (self.rec.meta.get("account") or {}).get("terms_pending"):
                say("   The account also has terms to accept. Open the app, accept them, then run this again.\n"
                    "   동의하지 않은 약관도 있어요. 앱을 열어서 약관에 동의한 뒤 다시 실행해 주세요.")
            return False
        if self.vendor != picked:
            say(f"   Note: the home answered through the other app ({self.vendor}).")
        L = self.login
        self.token = L.get("accessToken", "")
        self.m.add(self.token, "<access-token>")
        self.m.add(L.get("authKey"), "<wallpad-auth-key>")
        self.m.add(L.get("alias"))
        self.m.add(L.get("mbrId"))
        ident = str(L.get("identifier", ""))
        if "/" in ident:
            self.m.add_home(*ident.split("/", 1))
        after = self.device_list("registered devices after home login")
        mine = self.tr("UNI1006", label="this device's registration")
        self.rec.meta["device_list"] = {
            "before": None if before is None else len(before),
            "after": None if after is None else len(after),
            "probe_entry_added": bool(self.own_entries(after)),
            "device_id_in_any_entry": any(self.device_id in json.dumps(d) for d in after or []),
            "entry_keys": sorted({k for d in after or [] if isinstance(d, dict) for k in d}),
            "uni1006_ok": self.ok(mine),
        }
        site = sites.get(str(L.get("siteCode")))
        self.rec.meta.update({
            "vendor_used": self.vendor, "vendor_picked": picked,
            "unite_div_used": self.unite_div, "home_login_tried": tried,
            "login_keys": sorted(L.keys()), "valley_entry": site,
            "site_url_host": urllib.parse.urlparse(L.get("siteUrl") or "").hostname,
        })
        say(f"   Home login OK with uniteDiv={self.unite_div!r}. Complex list says version="
            f"{(site or {}).get('version')!r}.")
        say(f"   Token lifetime expiredMin={L.get('expiredMin')!r}")
        return True

    def load_valley(self) -> dict:
        sites = {}
        for vendor in ("bestin", "ipark"):
            r = self.tr("UNI9999", {"device_type": "phone", "vendor": vendor},
                        full_header={"result": True, "error_code": "", "error_text": "",
                                     "info_text": "", "message_version": "", "login_session_id": "",
                                     "trcode": "UNI9999", "appType": "bstin", "appVendor": vendor,
                                     "pageId": "LO0015"}, label=f"complex list {vendor}", quiet=True)
            for s in (r.get("body") or {}).get("siteInfoList") or []:
                sites.setdefault(str(s.get("code")), s)
        # The list is public; keep only the user's entry later, not the whole list.
        self.rec.events[-1]["response"] = "<omitted: public list>"
        self.rec.events[-2]["response"] = "<omitted: public list>"
        return sites

    def step_session(self):
        """Second home login (like HA restarting): is the first token still valid?"""
        first = self.token
        r = self.device_login(self.unite_div, "second home login")
        if not self.ok(r):
            return
        second = r["body"].get("accessToken", "")
        self.m.add(second, "<access-token-2>")
        self.rec.meta["second_login_same_token"] = second == first
        a = self.tr("UNI2002", header={"access_token": first}, label="features with FIRST token")
        b = self.tr("UNI2002", header={"access_token": second}, label="features with SECOND token")
        c = self.tr("UNI2002", header={"access_token": "invalid" + first[7:]}, label="features with BAD token")
        d = self.tr("UNI2002", header={"access_token": ""}, label="features with NO token")
        self.rec.meta["first_token_valid_after_second_login"] = self.ok(a)
        self.rec.meta["bad_token_rejected"] = not self.ok(c)
        self.rec.meta["no_token_rejected"] = not self.ok(d)
        self.token = second
        say(f"   Same token both times: {second == first}. First still works: {self.ok(a)}. "
            f"Bad token rejected: {not self.ok(c)}. No token rejected: {not self.ok(d)}")
        # Does uniteDiv matter once the home is known? If not, HA's setup needn't ask for it.
        divs = {}
        for div in ("3", "2", ""):
            if div == self.unite_div:
                continue
            r = self.device_login(div, f"home login uniteDiv={div!r} (does it matter?)")
            b = r.get("body") or {}
            self.m.add(b.get("accessToken"), f"<access-token-div-{div or 'empty'}>")
            divs[div or "empty"] = {"ok": self.ok(r), "error": (r.get("header") or {}).get("error_code"),
                                    "same_site": b.get("siteCode") == self.login.get("siteCode"),
                                    "same_site_url": b.get("siteUrl") == self.login.get("siteUrl")}
        self.rec.meta["unite_div_other_values"] = divs
        say(f"   Other uniteDiv values: {divs}")
        # How the app starts with a saved login, and how HA would after a restart:
        # refresh the account token (UNI0019), look up the member (UNI0015), home login.
        rf = self.refresh("account token refresh (app start)")
        mb = self.tr("UNI0015", {"mbrId": (self.rsp.get("mbrBaseInfo") or {}).get("mbrId")},
                     label="member lookup (app start)")
        h = self.device_login(self.unite_div, "home login after refresh (restart path)")
        if self.ok(h):
            self.token = h["body"].get("accessToken", "")
            self.m.add(self.token, "<access-token-restart>")
        else:  # the extra logins above may have ended the earlier token; get a fresh one
            f = self.device_login(self.unite_div, "home login (fresh token for the next steps)")
            if self.ok(f):
                self.token = f["body"].get("accessToken", "")
                self.m.add(self.token, "<access-token-fresh>")
        self.rec.meta["restart_path"] = {"refresh_ok": rf, "member_ok": self.ok(mb),
                                         "home_login_ok": self.ok(h)}
        say(f"   Restart path (refresh, member, home login): {rf}, {self.ok(mb)}, {self.ok(h)}")

    def refresh(self, label: str) -> bool:
        """UNI0019: new account tokens from the saved ones, as LO0020.reqRspToken does."""
        r = self.tr("UNI0019", label=label)
        b = r.get("body") or {}
        if not (self.ok(r) and b.get("tknVal")):
            return False
        n = len(self.rec.meta.get("refresh_changed_token", [])) + 1
        self.m.add(b.get("tknVal"), f"<rsp-token-{n}>")
        self.m.add(b.get("refreshTknVal"), f"<rsp-refresh-token-{n}>")
        self.rec.meta.setdefault("refresh_changed_token", []).append(
            b.get("tknVal") != (self.rsp.get("tokenInfo") or {}).get("tknVal"))
        self.rsp.setdefault("tokenInfo", {}).update(
            {"tknVal": b.get("tknVal"), "refreshTknVal": b.get("refreshTknVal")})
        return True

    def step_network(self):
        L = self.login
        targets = [("home-second-server.hdc-smart.com", 443)]
        site = urllib.parse.urlparse(L.get("siteUrl") or "")
        if site.hostname:
            targets.append((site.hostname, site.port or (443 if site.scheme == "https" else 80)))
        self.rec.meta["network"] = []
        for host, port in targets:
            self.tcp(host, port)

    def tcp(self, host, port) -> bool:
        res = {"host": host, "port": port}
        try:
            res["ips"] = sorted({a[4][0] for a in socket.getaddrinfo(host, port, socket.AF_INET)})
        except Exception as e:  # noqa: BLE001
            res["dns_error"] = str(e)
        t = time.time()
        try:
            with socket.create_connection((host, port), timeout=6):
                res["tcp"] = "open"
        except Exception as e:  # noqa: BLE001
            res["tcp"] = f"{type(e).__name__}: {e}"
        res["ms"] = int((time.time() - t) * 1000)
        self.rec.meta.setdefault("network", []).append(res)
        self.rec.add("tcp", **res)
        say(f"   TCP {host}:{port} -> {res.get('tcp')} ({res['ms']} ms)")
        return res.get("tcp") == "open"

    def step_reads(self):
        r = self.tr("UNI1208", label="MQTT connection info")
        self.mqtt_info = (r.get("body") or {}) if self.ok(r) or r.get("body") else {}
        self.m.add(self.mqtt_info.get("password"), "<mqtt-password>")
        self.m.add(self.mqtt_info.get("userName"), "<mqtt-user>")
        if self.mqtt_info:  # does a new home login change the MQTT login? (HA re-logs in on expiry)
            h = self.device_login(self.unite_div, "home login (MQTT login check)")
            if self.ok(h):
                self.token = h["body"].get("accessToken", "")
                self.m.add(self.token, "<access-token-mqtt-check>")
                self.mqtt_creds_check("after a new home login")
        r = self.tr("UNI2002", label="device features")
        for f in (r.get("body") or {}).get("features") or []:
            try:
                if int(f.get("quantity") or 0) > 0:
                    self.features[f["name"]] = f
            except (TypeError, ValueError, KeyError, AttributeError):
                pass
        self.rec.meta["features"] = {k: v.get("quantity") for k, v in self.features.items()}
        say(f"   Features: {self.rec.meta['features']}")
        self.tr("UNI1204", label="home features")
        self.tr("UNI2007", label="features (home screen)")
        self.tr("UNI0031", {"mbrId": (self.rsp.get("mbrBaseInfo") or {}).get("mbrId")}, label="spaces")
        r = self.tr("UNI3601", label="lobby doors")
        self.lobbies = (r.get("body") or {}).get("lobbyList") or []
        self.sub_test("event lists", self.read_events, "first")
        now = datetime.now()
        self.tr("UNI3301", {"viewType": "all", "energyType": "daily", "year": str(now.year),
                            "month": str(now.month), "day": "", "limit": "", "skip": ""},
                label="energy daily (month)")
        self.tr("UNI3301", {"viewType": "all", "energyType": "monthly", "year": str(now.year),
                            "month": "", "day": "", "limit": "", "skip": ""}, label="energy monthly (year)")
        self.tr("UNI3603", {}, label="parking locations")
        self.tr("UNI3902", {}, label="EV charging")
        self.tr("UNI3901", {"locType": "all"}, label="EV chargers")
        ident = str(self.login.get("identifier") or "/")
        self.tr("UNI1105", {"action": "status", "aptDong": ident.partition("/")[0],
                            "aptHo": ident.partition("/")[2], "aptIndex": self.login.get("aptIndex")},
                label="my car's parking spot")

    def read_events(self, when: str) -> dict:
        """Lists that may show doorbell, lobby call, parcel and car events. Returns item counts."""
        ident = str(self.login.get("identifier") or "/")
        dong, _, ho = ident.partition("/")
        today = datetime.now().strftime("%Y-%m-%d")
        counts = {}
        reads = [
            ("UNI1202", {"skip": "0", "limit": "20", "viewType": "scope"}, "notifications"),
            ("UNI3701", {"viewType": "scope", "limit": "10", "skip": "0"}, "visitors"),
            ("UNI3801", {"viewType": "scope", "limit": "10", "skip": "0"}, "parcels"),
            ("UNI1110", {"aptIndex": self.login.get("aptIndex"), "aptDong": dong, "aptHo": ho,
                         "starttime": today, "endtime": today, "event": "all",
                         "service": "remotecall"}, "lobby call history"),
            ("UNI3401", {}, "visitor car registrations"),
        ]
        for trc, body, label in reads:
            r = self.tr(trc, body, label=f"{label} ({when})", quiet=when != "first")
            b = r.get("body") or {}
            n = None
            if isinstance(b, dict):
                for v in b.values():
                    if isinstance(v, list):
                        n = len(v)
                        if trc == "UNI3701":
                            self.visitors = v
                        break
            counts[label] = n
        self.rec.add("event_counts", when=when, counts=counts)
        self.visitor_image(when)
        return counts

    def visitor_image(self, when: str):
        """Doorbell snapshot: UNI3702 gives a download URL for a visitor's photo, as AD0050 does.
        Only the newest one, and only the reply status, type and size are kept, never the image.
        UNI3703, which the app sends after downloading, is not sent."""
        vs = [v for v in self.visitors if isinstance(v, dict) and v.get("visitorId")]
        if not vs:
            return
        r = self.tr("UNI3702", {"visitorId": vs[0]["visitorId"]}, label=f"newest visitor photo URL ({when})",
                    quiet=when != "first")
        url = str((r.get("body") or {}).get("imageUrl") or "")
        if not url.startswith("http"):
            return
        u = urllib.parse.urlparse(url)
        info = {"when": when, "host": u.hostname, "query_keys": sorted(urllib.parse.parse_qs(u.query))}
        t = time.time()
        try:  # a plain GET with no cookies or tokens: can HA fetch it the same way?
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}),
                                        timeout=15) as resp:
                info.update(http=resp.status, type=resp.headers.get("Content-Type"),
                            bytes=len(resp.read(10_000_000)))
        except urllib.error.HTTPError as e:
            info["http"] = e.code
        except Exception as e:  # noqa: BLE001
            info["error"] = f"{type(e).__name__}: {e}"
        info["ms"] = int((time.time() - t) * 1000)
        self.rec.add("visitor_photo_fetch", **info)

    def step_devices(self):
        site = self.login.get("siteCode")
        ident = self.login.get("identifier")
        for name, f in self.features.items():
            if name in ("aircon", "airfurifier", "robot", "refrigerator", "dryer", "styler",
                        "dishwasher", "washer"):
                continue  # LG/Samsung appliances: not part of this integration
            self.sub_test(f"{name} read", self.read_feature, name, f, site, ident)

    def read_feature(self, name, f, site, ident):
        qty = int(f.get("quantity") or 1)
        ids = ["all"] + [str(i) for i in range(1, min(qty, 16) + 1)]
        for fid in ids:
            r = self.tr("UNI2003", {"reserveAll": "", "featureId": fid, "featureName": name,
                                    "site": site, "identifier": ident}, label=f"{name} {fid}")
            for room in (r.get("body") or {}).get("roomList") or []:
                if not isinstance(room, dict):
                    continue
                key = str(room.get("featureId") or fid)
                if key != "all":
                    self.rooms.setdefault(name, {})[key] = room
        # The aircon page reads with reserveAll "ALL"; does that add schedules or other fields?
        self.tr("UNI2003", {"reserveAll": "ALL", "featureId": "all", "featureName": name,
                            "site": site, "identifier": ident}, label=f"{name} all (reserveAll=ALL)")
        if name in ("light", "livinglight", "smartlight"):
            for fid in ids[1:]:
                self.tr("UNI2008", {"dev_num": fid}, label=f"all-off switch {name} {fid}")
        if name in ("multivent", "ventil"):
            r = self.tr("UNI2020", {"dev_num": "all", "featureId": "1", "featureName": name,
                                    "site": site, "identifier": ident, "reserveAll": "ALL"},
                        label=f"{name} rooms")
            m = (r.get("body") or {}).get("map") or []
            if name == "multivent" and m and isinstance(m[0], dict):
                self.multivent = m[0]

    def step_fast_poll(self):
        """HA polls when realtime updates are missing. Ten reads at the 1 s call gap: any throttling?"""
        name = next(iter(self.rooms), None)
        res = []
        t = time.time()
        for i in range(10):
            if name:
                r = self.tr("UNI2003", {"reserveAll": "", "featureId": "all", "featureName": name,
                                        "site": self.login.get("siteCode"),
                                        "identifier": self.login.get("identifier")},
                            label=f"fast poll {name} {i + 1}/10", quiet=True)
            else:
                r = self.tr("UNI2002", label=f"fast poll features {i + 1}/10", quiet=True)
            res.append(self.ok(r))
        self.rec.meta["fast_poll"] = {"ok": res, "seconds": round(time.time() - t, 1)}
        say(f"   10 reads in {time.time() - t:.0f} s, all OK: {all(res)}")

    def snapshot(self, names) -> dict:
        """Every unit state of these features, read the way HA would poll."""
        out = {}
        for name in names:
            if name not in self.rooms:
                continue
            r = self.tr("UNI2003", {"reserveAll": "", "featureId": "all", "featureName": name,
                                    "site": self.login.get("siteCode"),
                                    "identifier": self.login.get("identifier")}, label=f"poll {name}")
            for room in (r.get("body") or {}).get("roomList") or []:
                if not isinstance(room, dict):
                    continue
                for u in room.get("unitList") or []:
                    if isinstance(u, dict):
                        out[f"{name}/{room.get('featureId')}/{u.get('unitName')}"] = u.get("unitState")
        return out

    def step_rest(self):
        """Does the complex server answer the 2.0 REST API with this token?"""
        if not self.login.get("siteUrl"):
            say("   No siteUrl in the home login; skipping.")
            return
        results = {}
        for p in REST_READS:
            st, _ = self.rest("GET", p, label="2.0 REST read")
            results[p] = st
        for name, rooms in self.rooms.items():
            if rooms:
                rid = sorted(rooms, key=lambda x: int(x) if x.isdigit() else 0)[0]
                st, _ = self.rest("GET", f"/v2/api/features/{name}/{rid}/apply", label="2.0 REST status")
                results[f"features/{name}/{rid}"] = st
        st, _ = self.rest("GET", "/v2/api/features/apply", label="2.0 REST no token", token="")
        results["no_token"] = st
        self.rest_ok = any(v == 200 for k, v in results.items() if k != "no_token")
        if not self.rest_ok and any(v in (401, 403) for v in results.values()):
            # The 2.0 app sends an X-UA header on some REST calls; try it once.
            for p in ("/v2/api/refs/site", "/v2/api/features/apply"):
                st, _ = self.rest("GET", p, label="2.0 REST read with X-UA", extra={"X-UA": UA})
                results[f"xua:{p}"] = st
                if st == 200:
                    self.rest_ok = True
                    self.rest_extra = {"X-UA": UA}
        self.rec.meta["rest"] = results
        say(f"   2.0 REST works from here: {self.rest_ok}")

    # ------------------------------------------------ MQTT

    def step_mqtt(self):
        info = self.mqtt_info
        if not info.get("ip"):
            say("   No MQTT info from UNI1208; skipping.")
            return
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            say("   paho-mqtt not installed; skipping MQTT.")
            return
        self.rec.meta["mqtt_info_keys"] = sorted(info.keys())
        ip, port, web = info.get("ip"), info.get("port"), info.get("webport")
        for p in {int(x) for x in (port, web) if x}:
            self.tcp(ip, p)
        site, ident = self.login.get("siteCode"), self.login.get("identifier")
        topic = f"/hdc/status/{site}/{ident}"
        self.rec.meta["mqtt_topic"] = topic
        # The app uses only Paho over plain WebSocket on webport, path /mqtt. Try every way once,
        # so HA knows all that work, then stay on the app's way if it works.
        attempts = []
        if web:
            attempts += [("websockets", int(web), False), ("websockets-tls", int(web), True)]
        if port:
            attempts += [("tcp", int(port), False), ("tcp-tls", int(port), True)]
        works = []
        for kind, p, tls in attempts:
            if self.mqtt_try(mqtt, kind, ip, p, tls, info, topic, keep=False):
                works.append((kind, p, tls))
        self.rec.meta["mqtt_transports_ok"] = [w[0] for w in works]
        if not works:
            say("   Could not connect to MQTT in any way (recorded).")
            return
        kind, p, tls = works[0]
        if not self.mqtt_try(mqtt, kind, ip, p, tls, info, topic, keep=True):
            say("   MQTT worked in the test but not on the second connect (recorded).")
            return
        # Doorbell, car or parcel events may come on another topic of this household, which the
        # app (it gets those by push) never subscribes to. Only this home's own topics.
        extra = f"/hdc/+/{site}/{ident}/#"
        res, mid = self.mqtt.subscribe(extra, qos=1)
        self.mqtt_extra[mid] = extra
        self.rec.add("mqtt_subscribe_extra", filter=extra, rc=str(res), mid=mid)
        time.sleep(3)
        say(f"   Also listening on {self.m.text(extra)}: connected={self.mqtt_connected}")

    def mqtt_try(self, mqtt, kind, ip, port, tls, info, topic, keep) -> bool:
        cid = "hdcUnite-" + self.device_id
        transport = "websockets" if kind.startswith("websockets") else "tcp"
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, transport=transport)
            v2 = True
        except AttributeError:
            client = mqtt.Client(client_id=cid, transport=transport)
            v2 = False
        if transport == "websockets":
            client.ws_set_options(path="/mqtt")
        if tls:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            client.tls_set_context(ctx)
        # A failing callback would otherwise kill paho's thread and MQTT would go quiet unseen.
        client.suppress_exceptions = True
        client.username_pw_set(info.get("userName"), info.get("password"))
        result = {"rc": None}
        state = {"connected": False, "connects": 0}
        done = threading.Event()

        def on_connect(c, u, flags, rc, props=None):
            ok = (rc == 0) or (hasattr(rc, "is_failure") and not rc.is_failure)
            state["connects"] += 1
            if state["connects"] == 1:
                result["rc"] = str(rc)
            elif keep:  # paho reconnects by itself: does the broker take the same login again?
                self.rec.add("mqtt_reconnect", rc=str(rc), ok=ok, transport=kind)
            state["connected"] = ok
            if keep:
                self.mqtt_connected = ok
                if ok:
                    c.subscribe(topic, qos=1)
                    for f in set(self.mqtt_extra.values()):  # keep the extra filter after a reconnect
                        _, m = c.subscribe(f, qos=1)
                        self.mqtt_extra[m] = f
            done.set()

        def on_disconnect(c, u, *a):
            state["connected"] = False
            if keep:
                self.mqtt_connected = False
                self.rec.add("mqtt_disconnect", detail=[str(x) for x in a])

        def on_message(c, u, msg):
            payload = msg.payload.decode("utf-8", "replace")
            parts = payload.split("_")
            now = time.time()
            key = (msg.topic, payload)
            dup = now - self.mqtt_seen.get(key, 0) < 1.5  # same message via the extra filter
            self.mqtt_seen[key] = now
            self.rec.add("mqtt", topic=msg.topic, payload=payload, duplicate=dup,
                         parsed={"type": parts[0] if parts else None,
                                 "dev_id": parts[1] if len(parts) > 1 else None,
                                 "unit_id": parts[2] if len(parts) > 2 else None,
                                 "state": "_".join(parts[3:]) if len(parts) > 3 else None},
                         retain=bool(msg.retain), qos=msg.qos)
            if not dup:
                self.mqtt_msgs.append((now, payload))
                say(f"   [MQTT] {self.m.text(msg.topic)} {self.m.text(payload)}")

        def on_subscribe(c, u, mid, granted, props=None):
            self.rec.add("mqtt_subscribed", mid=mid, filter=self.mqtt_extra.get(mid, topic),
                         granted=[str(g) for g in granted])

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        if keep:
            client.on_message = on_message
            client.on_subscribe = on_subscribe
        t = time.time()
        try:
            client.connect(ip, port, keepalive=10)
            client.loop_start()
            done.wait(10)
        except Exception as e:  # noqa: BLE001
            result["error"] = f"{type(e).__name__}: {e}"
        ms = int((time.time() - t) * 1000)
        ok = state["connected"]
        self.rec.add("mqtt_connect", transport=kind, port=port, tls=tls, client_v2=v2, kept=keep,
                     ms=ms, **result, connected=ok)
        say(f"   MQTT {kind}:{port} -> rc={result.get('rc')} {result.get('error', '')} connected={ok}"
            f"{' (staying connected)' if keep and ok else ''}")
        if keep and ok:
            self.mqtt = client
            self.rec.meta["mqtt_transport"] = {"kind": kind, "port": port, "tls": tls}
            time.sleep(3)  # retained messages, if any
            return True
        try:
            client.disconnect()
            client.loop_stop()
        except Exception:  # noqa: BLE001
            pass
        return ok

    def mqtt_creds_check(self, label: str):
        """Re-read UNI1208: does the MQTT login change after a new home login or with time?"""
        r = self.tr("UNI1208", label=f"MQTT connection info ({label})")
        b = r.get("body") or {}
        old = self.mqtt_info
        same = {k: b.get(k) == old.get(k) for k in ("ip", "port", "webport", "userName", "password")}
        self.rec.meta.setdefault("mqtt_info_same", {})[label] = same if b else None
        if b.get("password") and b.get("password") != old.get("password"):
            self.m.add(b.get("password"), f"<mqtt-password-{label}>")
        if b.get("ip"):
            self.mqtt_info = b  # connect with the newest login

    # ------------------------------------------------ guided observation

    def step_watch(self):
        """Only what needs a person: changes made at the wall, and the doorbell.
        Changes made through the server are covered by the control tests and their MQTT echoes."""
        names = [n for n in ("light", "livinglight", "smartlight", "thermostat", "temper") if n in self.rooms]
        say("   Two short steps that need you. Type s + Enter to skip one.\n"
            "   직접 해 주셔야 하는 간단한 단계가 두 개 있어요. 건너뛰려면 s + Enter를 입력해 주세요.")
        if names:
            self.rec.step = "watch:wall"
            before = self.snapshot(names)
            n0 = len(self.mqtt_msgs)
            say("\n   -> At the WALL: flip one light switch and change one room's heating by 1° on its\n"
                "      thermostat or the wallpad. Leave them changed, then press Enter.\n"
                "      벽 스위치로 조명 하나를 켜거나 끄고, 온도조절기나 월패드에서 방 하나의 난방 온도를 1도 바꿔 주세요. "
                "바꾼 상태 그대로 두고 Enter를 눌러 주세요.")
            if ask("      [Enter / s] ").lower() == "s":
                self.rec.add("skipped")
            else:
                time.sleep(5)
                after = self.snapshot(names)
                changed = {k: [before.get(k), after.get(k)] for k in set(before) | set(after)
                           if before.get(k) != after.get(k)}
                n = len(self.mqtt_msgs) - n0
                self.rec.add("wall_change", polled_changes=changed, mqtt_messages=n)
                self.rec.meta["wall_change"] = {"polled_changes": len(changed), "mqtt_messages": n}
                say(f"      Polling saw {len(changed)} change(s), MQTT brought {n} message(s).\n"
                    "      You can put them back now. 이제 원래대로 돌려놓으셔도 돼요.")
        self.rec.step = "watch:doorbell"
        n0 = len(self.mqtt_msgs)
        say("\n   -> Optional: ring the DOORBELL at your front door, or call your home from the LOBBY\n"
            "      intercom (answering or opening is not needed). Press Enter afterwards.\n"
            "      선택: 현관 초인종을 누르거나 공동현관 인터폰으로 집을 호출해 주세요(받거나 문을 열지 않아도 돼요). "
            "그 후 Enter를 눌러 주세요.")
        if ask("      [Enter / s] ").lower() == "s":
            self.rec.add("skipped")
            return
        say("      (listening 10 s... / 10초 동안 감지하는 중이에요...)")
        time.sleep(10)
        n = len(self.mqtt_msgs) - n0
        self.rec.add("watch_done", mqtt_messages=n)
        say(f"      {n} MQTT message(s).")
        self.read_events("doorbell")  # did it land in a list the integration could poll?

    # ------------------------------------------------ controls (opt-in)

    def find_unit(self, names, pred=lambda u: True):
        for name in names:
            for fid, room in sorted((self.rooms.get(name) or {}).items()):
                for u in room.get("unitList") or []:
                    if pred(u):
                        return name, fid, room, u
        return None

    def reread(self, name, fid) -> dict:
        r = self.tr("UNI2003", {"reserveAll": "", "featureId": fid, "featureName": name,
                                "site": self.login.get("siteCode"),
                                "identifier": self.login.get("identifier")},
                    label=f"read back {name} {fid}")
        rooms = (r.get("body") or {}).get("roomList") or []
        return rooms[0] if rooms and isinstance(rooms[0], dict) else {}

    def unit_state(self, room, unit_name):
        for u in room.get("unitList") or []:
            if isinstance(u, dict) and u.get("unitName") == unit_name:
                return u
        return {}

    def control(self, name, fid, unit, state, label, extra=None, wait=True):
        body = {"featureId": fid, "featureName": name, "isAll": "N", "mode": "",
                "unitName": unit, "unitState": state}
        if extra:
            body.update(extra)
        n0 = len(self.mqtt_msgs)
        r = self.tr("UNI2004", body, label=label)
        t = self.last_start  # echo time counts from the send, not from the wait before it
        echo_ms = None
        if wait and not self.mqtt_connected:
            time.sleep(3)  # no realtime channel: give the wallpad time before reading back
        elif wait:
            for _ in range(30):
                if len(self.mqtt_msgs) > n0:
                    echo_ms = int((self.mqtt_msgs[n0][0] - t) * 1000)
                    break
                time.sleep(0.5)
            time.sleep(1)
        self.rec.add("control_result", label=label, reply_ok=self.ok(r), mqtt_echo_ms=echo_ms,
                     mqtt_after=len(self.mqtt_msgs) - n0)
        return r

    def step_controls(self):
        if not yes("\n   Next, the probe tests controls by itself: one light, a dimmable light, one room's heating,\n"
                   "   the ventilation and the air conditioner's set temperature each change for a few seconds\n"
                   "   and go back. Outlets, the elevator, gas, the door lock and the lobby door ask separately.\n"
                   "   OK to run them?\n"
                   "   이제 제어 테스트를 자동으로 진행해요. 조명, 디밍 조명, 방 하나의 난방, 환기, 에어컨 설정 온도를 "
                   "몇 초 동안 바꿨다가 원래대로 되돌려요. 콘센트, 엘리베이터, 가스, 도어락, 공동현관은 진행 전에 따로 물어봐요. "
                   "진행할까요?", True):
            self.rec.answers["controls"] = "declined"
            return
        for label, fn in (("light", self.test_light), ("dimming", self.test_dimming),
                          ("heating", self.test_heat), ("ventilation", self.test_vent),
                          ("multivent", self.multivent_test), ("aircon", self.test_aircon),
                          ("outlet", self.test_outlet), ("elevator", self.test_elevator),
                          ("gas, cooktop, door lock", self.safety_controls),
                          ("lobby door", self.test_lobby)):
            self.sub_test(label, fn)

    def sub_test(self, label, fn, *a):
        """One part failing on an unexpected value must not skip the parts after it."""
        try:
            fn(*a)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001
            try:
                self.rec.add("crash", test=label, error=f"{type(e).__name__}: {e}",
                             trace=traceback.format_exc())
            except Exception:  # noqa: BLE001
                pass
            say(f"   ({label} failed: {type(e).__name__}: {e}; recorded, continuing)")

    def test_light(self):
        # light on/off + invalid value
        hit = self.find_unit(("light", "livinglight", "smartlight"),
                             lambda u: str(u.get("unitState", "")).split("/")[0] in ("on", "off"))
        if hit:
            say("\n   Test 1: switch one light, then back")
            self.rec.step = "control:light"
            name, fid, room, u = hit
            un = u["unitName"]
            orig = str(u.get("unitState"))
            flip = "off" if orig.split("/")[0] == "on" else "on"
            say(f"   Using {name} {fid} / {room.get('roomName')} / {un} (now {orig})")
            self.control(name, fid, un, flip, f"light -> {flip}")
            after = self.unit_state(self.reread(name, fid), un)
            self.control(name, fid, un, orig.split("/")[0], "light restore")
            back = self.unit_state(self.reread(name, fid), un)
            self.rec.meta["light_test"] = {"orig": orig, "after": after.get("unitState"),
                                           "restored": back.get("unitState")}
            say(f"   state: {orig} -> {after.get('unitState')} -> {back.get('unitState')}")
            # invalid value: does the server say OK for nonsense? (2.0 does)
            self.control(name, fid, un, "probe_invalid", "light INVALID state", wait=False)
            time.sleep(2)
            inv = self.unit_state(self.reread(name, fid), un)
            self.rec.meta["invalid_value_state_after"] = inv.get("unitState")
            if self.rest_ok:
                st, _ = self.rest("PUT", f"/v2/api/features/{name}/{fid}/apply",
                                  {"unit": un, "state": flip}, label="2.0 REST light toggle")
                time.sleep(2)
                a2 = self.unit_state(self.reread(name, fid), un)
                self.rest("PUT", f"/v2/api/features/{name}/{fid}/apply",
                          {"unit": un, "state": orig.split("/")[0]}, label="2.0 REST light restore")
                time.sleep(2)
                self.reread(name, fid)
                self.rec.meta["rest_light_test"] = {"http": st, "after": a2.get("unitState")}
            # make sure the light ends where it started
            fin = self.unit_state(self.reread(name, fid), un)
            if str(fin.get("unitState", "")).split("/")[0] != orig.split("/")[0]:
                self.control(name, fid, un, orig.split("/")[0], "light final restore")

    def test_dimming(self):
        # dimming (smart lights)
        hit = self.find_unit(("smartlight", "light", "livinglight"),
                             lambda u: any(str(u.get(k, "null")) not in ("null", "", "None")
                                           for k in ("dimming", "smartlightDimming", "color",
                                                     "smartlightColor")))
        if hit:
            say("\n   Test 2: change one dimmable light's brightness and color, then back")
            self.rec.step = "control:dimming"
            name, fid, room, u = hit
            un = u["unitName"]
            dim = u.get("dimming", u.get("smartlightDimming"))
            col = u.get("color", u.get("smartlightColor"))
            say(f"   Using {name} {fid} {un}: state={u.get('unitState')} dimming={dim} color={col}")
            try:
                new_dim = "1" if str(dim) not in ("1",) else "3"
            except Exception:  # noqa: BLE001
                new_dim = "1"
            self.control(name, fid, un, "on", f"dimming -> {new_dim}",
                         extra={"dimming": new_dim, "color": col if col is not None else "null"})
            after = self.unit_state(self.reread(name, fid), un)
            after_col = None
            if str(col) not in ("null", "", "None"):
                new_col = "1" if str(col) != "1" else "3"
                self.control(name, fid, un, "on", f"color -> {new_col}",
                             extra={"dimming": new_dim, "color": new_col})
                after_col = self.unit_state(self.reread(name, fid), un)
            self.control(name, fid, un, str(u.get("unitState", "on")).split("/")[0], "dimming restore",
                         extra={"dimming": str(dim), "color": str(col)})
            self.rec.meta["dimming_test"] = {"orig": u, "after": after, "after_color": after_col,
                                             "restored": self.unit_state(self.reread(name, fid), un)}

    def test_heat(self):
        # thermostat
        hit = self.find_unit(("thermostat", "temper"),
                             lambda u: len(str(u.get("unitState", "")).split("/")) >= 2)
        if hit:
            say("\n   Test 3: one room's heating +1°, +0.5°, off/on for a few seconds, then back")
            self.rec.step = "control:heating"
            name, fid, room, u = hit
            un = u["unitName"]
            orig = str(u.get("unitState"))
            parts = orig.split("/")
            power = parts[0]
            try:
                st = float(parts[1])
            except ValueError:
                st = 22.0
            fmt = (lambda v: str(int(v)) if v == int(v) else str(v))
            say(f"   Using {name} {fid} {room.get('roomName')} {un}: {orig}")
            self.control(name, fid, un, f"{power}/{fmt(st + 1)}", "heat +1")
            a1 = self.unit_state(self.reread(name, fid), un)
            self.control(name, fid, un, f"{power}/{fmt(st + 0.5)}", "heat +0.5")
            a2 = self.unit_state(self.reread(name, fid), un)
            flip = "off" if power == "on" else "on"
            self.control(name, fid, un, f"{flip}/{fmt(st)}", f"heat power -> {flip}")
            a4 = self.unit_state(self.reread(name, fid), un)
            self.control(name, fid, un, f"{power}/{fmt(st)}", "heat restore")
            a3 = self.unit_state(self.reread(name, fid), un)
            self.rec.meta["heat_test"] = {"orig": orig, "plus1": a1.get("unitState"),
                                          "plus05": a2.get("unitState"), "power_flip": a4.get("unitState"),
                                          "restored": a3.get("unitState")}
            say(f"   {orig} -> {a1.get('unitState')} -> {a2.get('unitState')} -> "
                f"{a4.get('unitState')} -> {a3.get('unitState')}")
            if self.rest_ok:
                st_code, _ = self.rest("GET", f"/v2/api/features/{name}/{fid}/apply",
                                       label="2.0 REST thermostat status")

    def test_vent(self):
        # ventilation
        hit = self.find_unit(("ventil",))
        if hit:
            say("\n   Test 4: change ventilation speed, then back")
            self.rec.step = "control:vent"
            name, fid, room, u = hit
            un = u["unitName"]
            orig = str(u.get("unitState"))
            p = orig.split("/")
            target = "low" if (len(p) < 2 or p[1] != "low") else "mid"
            self.control(name, fid, un, target, f"vent -> {target}")
            a1 = self.unit_state(self.reread(name, fid), un)
            restore = p[1] if (p[0] == "on" and len(p) > 1 and p[1] in ("low", "mid", "high")) else p[0]
            self.control(name, fid, un, restore, f"vent restore {restore}")
            a2 = self.unit_state(self.reread(name, fid), un)
            self.rec.meta["vent_test"] = {"orig": orig, "after": a1.get("unitState"),
                                          "restored": a2.get("unitState")}

    def test_aircon(self):
        # system air conditioner: state on|off/mode/flow/set/current[/...]; the app always sends
        # five fields with mode "cool". Power stays as it is, so an idle unit stays off.
        hit = self.find_unit(("sysaircon",),
                             lambda u: len(str(u.get("unitState", "")).split("/")) >= 5)
        if hit:
            say("\n   Test 5: raise the air conditioner's set temperature by 1°, then put it back")
            self.rec.step = "control:aircon"
            name, fid, room, u = hit
            un = u["unitName"]
            orig = str(u.get("unitState"))
            p = orig.split("/")
            try:
                st = int(float(p[3]))
            except ValueError:
                st = 24
            new = st + 1 if st < 30 else st - 1
            self.control(name, fid, un, "/".join([p[0], "cool", p[2], str(new), p[4]]),
                         f"aircon set -> {new}")
            a1 = self.unit_state(self.reread(name, fid), un)
            self.control(name, fid, un, "/".join(p[:5]), "aircon restore")
            a2 = self.unit_state(self.reread(name, fid), un)
            self.rec.meta["aircon_test"] = {"orig": orig, "after": a1.get("unitState"),
                                            "restored": a2.get("unitState")}
            say(f"   {orig} -> {a1.get('unitState')} -> {a2.get('unitState')}")

    def test_outlet(self):
        # outlet
        hit = self.find_unit(("electric",))
        if hit:
            rooms = self.rooms.get("electric") or {}
            say("\n   Test 6 (outlet) turns an outlet OFF for ~5 s. Only pick one with nothing\n"
                "   important plugged in.  콘센트를 약 5초 동안 꺼요. 중요한 기기가 꽂혀 있지 않은 곳만 선택해 주세요.")
            choices = []
            for fid, room in sorted(rooms.items()):
                for u in room.get("unitList") or []:
                    choices.append((fid, room, u))
                    say(f"     {len(choices)}) {room.get('roomName')} {u.get('unitName')} = {u.get('unitState')}")
            pick = ask("   Number to test, or Enter to skip / 번호(건너뛰려면 Enter): ")
            if pick.isdigit() and 1 <= int(pick) <= len(choices):
                self.rec.step = "control:outlet"
                fid, room, u = choices[int(pick) - 1]
                un = u["unitName"]
                orig = str(u.get("unitState"))
                flip = "off" if orig.split("/")[0] == "on" else "on"
                self.control("electric", fid, un, flip, f"outlet -> {flip}")
                a1 = self.unit_state(self.reread("electric", fid), un)
                self.control("electric", fid, un, orig.split("/")[0], "outlet restore")
                a2 = self.unit_state(self.reread("electric", fid), un)
                self.rec.meta["outlet_test"] = {"orig": orig, "after": a1.get("unitState"),
                                                "restored": a2.get("unitState")}
                # standby-power cut-off setting: second field set|unset, sent on its own
                p = orig.split("/")
                if len(p) > 1 and p[1] in ("set", "unset"):
                    sflip = "unset" if p[1] == "set" else "set"
                    self.control("electric", fid, un, sflip, f"outlet standby -> {sflip}")
                    b1 = self.unit_state(self.reread("electric", fid), un)
                    self.control("electric", fid, un, p[1], "outlet standby restore")
                    b2 = self.unit_state(self.reread("electric", fid), un)
                    self.rec.meta["outlet_standby_test"] = {"orig": orig, "after": b1.get("unitState"),
                                                            "restored": b2.get("unitState")}

    def test_elevator(self):
        # elevator
        if yes("\n   Test 7: call the elevator to your floor (it will really come)?  "
               "엘리베이터를 실제로 호출할까요?", False):
            self.rec.step = "control:elevator"
            n0 = len(self.mqtt_msgs)
            self.tr("UNI2201", {"dirType": "down"}, label="elevator call down")
            if self.rest_ok:
                pass  # one real call is enough
            say("   Watching 60 s for elevator messages... / 60초 동안 상태를 지켜보는 중이에요...")
            time.sleep(60)
            self.rec.add("elevator_watch", mqtt_after=len(self.mqtt_msgs) - n0)
            self.rec.answers["elevator_arrived"] = ask("   Did the elevator come? / 엘리베이터가 도착했나요? (y/n) ")

    def multivent_test(self):
        """Multi-room ventilation uses UNI2020 to read and UNI2021 to control (not UNI2004).
        Main state: power/airvol(0-3)/mode/drive/timer/sterilize; rooms: units [{unit, state}]."""
        mv = self.multivent
        if not mv:
            return
        orig = str(mv.get("state") or "")
        p = orig.split("/")
        units = [x for x in (mv.get("units") or []) if isinstance(x, dict)]
        say("\n   Test 4b: change the ventilation fan speed and one room's vent, then back")
        self.rec.step = "control:multivent"
        site, ident = self.login.get("siteCode"), self.login.get("identifier")

        def read():
            r = self.tr("UNI2020", {"dev_num": "all", "featureId": "1", "featureName": "multivent",
                                    "site": site, "identifier": ident, "reserveAll": "ALL"},
                        label="read back multivent")
            m = (r.get("body") or {}).get("map") or [{}]
            return m[0] if isinstance(m[0], dict) else {}

        def send(state, unit_list, label):
            n0 = len(self.mqtt_msgs)
            r = self.tr("UNI2021", {"dev_num": "1", "state": state, "units": unit_list}, label=label)
            time.sleep(3)
            self.rec.add("control_result", label=label, reply_ok=self.ok(r),
                         mqtt_after=len(self.mqtt_msgs) - n0)

        res = {"orig": orig, "orig_units": units}
        if len(p) >= 4 and p[0] == "on" and p[3] == "manual" and p[1] in ("1", "2", "3"):
            q = list(p)
            q[1] = "1" if p[1] != "1" else "2"
            send("/".join(q), None, f"multivent airvol -> {q[1]}")
            res["after_airvol"] = read().get("state")
            send(orig, None, "multivent restore")
            res["restored"] = read().get("state")
        else:
            res["airvol_skipped"] = "not on/manual"
        if units:
            u0 = units[0]
            ust = str(u0.get("state") or "")
            uflip = "off" if ust == "on" else "on"
            unit_no = "1"  # the app numbers rooms by list position, starting at 1
            send(None, [{"unit": unit_no, "state": uflip}], f"multivent room {unit_no} -> {uflip}")
            res["after_room"] = read().get("units")
            send(None, [{"unit": unit_no, "state": ust or "off"}], f"multivent room {unit_no} restore")
            res["restored_units"] = read().get("units")
        self.rec.meta["multivent_test"] = res
        say(f"   {res}")

    def close_send(self, hit, key, target):
        """Send a close/off/lock command (the safe direction) and read it back."""
        name, fid, room, u = hit
        un, orig = u["unitName"], str(u.get("unitState"))
        self.rec.step = f"control:{key}"
        self.control(name, fid, un, target, f"{key} -> {target}")
        a1 = self.unit_state(self.reread(name, fid), un)
        self.rec.meta[f"{key}_test"] = {"orig": orig, "sent": target, "after": a1.get("unitState")}
        say(f"   {key}: {orig} -> {a1.get('unitState')}")

    def safety_controls(self):
        # (features, key, command, is it already in the safe state?) The app only sends these.
        items = [(("gas",), "gas", "close", lambda s: "close" in s or "off" in s),
                 (("hybridcooktop",), "cooktop", "off", lambda s: s.endswith("off") or "close" in s),
                 (("cooktop",), "cooktop_outlet", "close", lambda s: "close" in s),
                 (("doorlock",), "doorlock", "close", lambda s: "close" in s)]
        found = [(self.find_unit(n), k, t, c) for n, k, t, c in items]
        found = [(h, k, t, c) for h, k, t, c in found if h]
        # Already closed: the command changes nothing, so it just runs.
        for h, k, t, c in found:
            if k != "doorlock" and c(str(h[3].get("unitState"))):
                self.close_send(h, k, t)
        ask_for = [(h, k, t) for h, k, t, c in found if k == "doorlock" or not c(str(h[3].get("unitState")))]
        if ask_for:
            names = ", ".join(f"{k} (now {h[3].get('unitState')})" for h, k, t in ask_for)
            if yes(f"\n   Send the safe command (close, off, lock) to: {names}?\n"
                   "   Anything open stays closed until you reopen it by hand, so only say yes if nothing is cooking.\n"
                   "   다음 기기에 안전 명령(닫기, 끄기, 잠금)을 보낼까요? 열려 있던 기기는 직접 다시 열기 전까지 닫힌 상태로 "
                   "유지되므로, 조리 중이 아닐 때만 진행해 주세요.", False):
                for h, k, t in ask_for:
                    self.close_send(h, k, t)

    def test_lobby(self):
        # lobby door: the app sends UNI3602 with the lobby's IP through the central server
        doors = [d for d in self.lobbies if isinstance(d, dict) and d.get("lobbyIpaddr")]
        if not doors:
            return
        say("\n   Test 11 (lobby door) really OPENS a shared entrance door for a few seconds.\n"
            "   공동현관 문이 몇 초 동안 실제로 열려요.")
        for i, d in enumerate(doors, 1):
            say(f"     {i}) {d.get('lobbyName')}")
        pick = ask("   Number to open, or Enter to skip / 열 문의 번호(건너뛰려면 Enter): ")
        if not (pick.isdigit() and 1 <= int(pick) <= len(doors)):
            return
        self.rec.step = "control:lobby"
        d = doors[int(pick) - 1]
        n0 = len(self.mqtt_msgs)
        r = self.tr("UNI3602", {"lobbyIpaddr": d.get("lobbyIpaddr")}, label="lobby door open")
        time.sleep(5)
        self.rec.meta["lobby_test"] = {"reply_ok": self.ok(r), "mqtt_after": len(self.mqtt_msgs) - n0}
        self.rec.answers["lobby_opened"] = ask("   Did that door open? / 문이 열렸나요? (y/n) ")

    # ------------------------------------------------ wrap up

    def step_questions(self):
        self.rec.answers["official_app_logged_out"] = ask(
            "\n   Last question: open the official app now. Did it ask you to log in again? (y/n)\n"
            "   마지막 질문이에요. 지금 공식 앱을 열어 보세요. 다시 로그인하라는 메시지가 나오나요? (y/n) ")

    def run(self):
        say(f"BESTIN 3.0 probe v{PROBE_VERSION}. Output file / 결과 파일:\n  {self.out}")
        self.run_step("environment", self.step_env)
        if not self.run_step("account login", self.step_login):
            return self.finish()
        if not self.run_step("home login", self.step_device_login):
            return self.finish()
        self.run_step("network", self.step_network)
        self.run_step("second login", self.step_session)
        self.run_step("reads", self.step_reads)
        self.run_step("devices", self.step_devices)
        self.run_step("fast polling", self.step_fast_poll)
        self.run_step("2.0 REST on the complex server", self.step_rest)
        self.run_step("realtime (MQTT)", self.step_mqtt)
        self.run_step("watch", self.step_watch)
        self.run_step("controls", self.step_controls)
        self.run_step("questions", self.step_questions)
        self.run_step("cleanup", self.step_cleanup)
        return self.finish()

    def step_cleanup(self):
        """Remove the probe's own entry from the account's device list, the way HA would on removal."""
        end = self.device_list("registered devices at the end")
        mine = self.own_entries(end)
        self.rec.meta["probe_entries_at_end"] = len(mine)
        # These entries are the household's wallpad registrations, and UNI1007 deletes one.
        # Only an entry that appeared after the probe logged in, carries the probe's device id,
        # and grew the list is ever offered for removal, so a real registration can't be hit.
        if end is None or len(end) - self.before_count < len(mine):
            mine = []
        if not mine:
            return
        say("   Removing the probe's own entry from your account's device list (your phones stay).\n"
            "   계정의 기기 목록에서 진단 스크립트 항목만 삭제해요. 휴대폰은 그대로 유지돼요.")
        for d in mine:
            if d.get("twinId"):
                self.tr("UNI1007", {"twinId": d["twinId"]}, label="remove probe device entry")
        left = self.own_entries(self.device_list("registered devices after removal"))
        self.rec.meta["probe_entries_after_removal"] = len(left)
        a = self.tr("UNI2002", label="features after removing the entry")
        self.rec.meta["token_works_after_removal"] = self.ok(a)

    def finish(self):
        self.rec.meta["finished"] = True
        self.rec.save()
        if self.mqtt:
            try:
                self.mqtt.disconnect()
                self.mqtt.loop_stop()
            except BaseException:  # noqa: BLE001
                pass
        say(f"\nDone. Please look through the file, then attach it to issue #27:\n  {self.out}\n"
            "진단이 끝났어요. 파일 내용을 가볍게 확인하신 뒤 이슈 #27에 첨부해 주세요.\n"
            "Personal data (ID, password, tokens, names, phone, dong/ho, car numbers) is masked.\n"
            "개인정보(아이디, 비밀번호, 토큰, 이름, 전화번호, 동/호, 차량번호)는 가려져 있어요.")


LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bestin3_probe_libs")
if os.path.isdir(LIB_DIR):  # installed by an earlier run
    sys.path.insert(0, LIB_DIR)


def missing_modules() -> list:
    miss = []
    try:
        import cryptography  # noqa: F401
    except ImportError:
        try:
            import Crypto  # noqa: F401  (pycryptodome works too)
        except ImportError:
            miss.append("cryptography")
    try:
        import paho.mqtt.client  # noqa: F401
    except ImportError:
        miss.append("paho-mqtt")
    return miss


def check_modules() -> bool:
    """Offer to install missing modules. False means stop."""
    miss = missing_modules()
    if not miss:
        return True
    # Into a folder next to the script: no admin rights, the system Python stays untouched,
    # and Linux distros that block a plain pip install allow it.
    cmd = [sys.executable, "-m", "pip", "install", "--target", LIB_DIR, *miss]
    say(f"Missing modules / 필요한 모듈이 없어요: {', '.join(miss)}")
    if yes(f"Install them into {LIB_DIR}? / 이 폴더에 설치할까요?", True):
        subprocess.run(cmd)
        if LIB_DIR not in sys.path:
            sys.path.insert(0, LIB_DIR)
        importlib.invalidate_caches()
        miss = missing_modules()
        if not miss:
            return True
        say("Could not install them. 설치하지 못했어요.")
        if sys.platform.startswith("linux"):
            say("Install them from your distribution, then start the script again:\n"
                "배포판 패키지로 설치한 뒤 스크립트를 다시 실행해 주세요:\n"
                "  Debian/Ubuntu: sudo apt install python3-cryptography python3-paho-mqtt\n"
                "  Fedora: sudo dnf install python3-cryptography python3-paho-mqtt\n"
                "  Arch: sudo pacman -S python-cryptography python-paho-mqtt")
    # cryptography for the login, paho-mqtt for the realtime checks: a run without either
    # would have to be repeated, so stop instead.
    say("Both modules are needed, so the probe stops here.\n"
        "두 모듈이 모두 있어야 진단할 수 있으므로, 여기에서 멈춰요.")
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="output file (default bestin3_probe_<time>.json)")
    ap.add_argument("--hide-complex", action="store_true",
                    help="also mask the complex code, name and server address / 단지 정보도 가리기")
    ap.add_argument("--timeout", type=float, default=20, help="request timeout in seconds")
    args = ap.parse_args()
    try:
        if not check_modules():
            return
    except KeyboardInterrupt:
        return
    p = Probe(args)
    try:
        p.run()
    except KeyboardInterrupt:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        p.rec.meta["interrupted_in_step"] = p.rec.step
        p.rec.add("interrupted")
        say("\nStopped. What was collected so far is saved. 진단을 중단했어요. 지금까지 내용은 저장되었어요.")
        p.finish()
    except Exception as e:  # noqa: BLE001  (anything outside a step: keep what was collected)
        p.rec.add("crash", error=f"{type(e).__name__}: {e}", trace=traceback.format_exc())
        p.finish()


if __name__ == "__main__":
    main()
