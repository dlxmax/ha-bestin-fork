"""스마트홈 2.0 아이디/비밀번호 로그인 / Smart Home 2.0 ID and password login.

공식 앱(com.mobiletalk.valley 1.5.4)의 두 번째 로그인 방식("v20plus")이에요.
월패드에 모바일기기등록 메뉴가 없는 세대는 앱에서 회원가입하고 관리사무소
승인을 받은 뒤 아이디/비밀번호로 로그인해요. 예전 앱 계정이 그대로 되는
단지도 있어요 (2026-12-11 확인).

로그인은 단지 서버의 /v2/api/token 에 HTTP Basic 으로 해요. 답의
access-token 은 UUID 로그인(/v3/auth/login)과 같은 모양이라, 단지 주소만
붙이면 center.py 가 그대로 써요. 토큰은 60분("expired-min")짜리예요.

The official app's second login ("v20plus"). Households whose wallpad has
no mobile device registration menu sign up in the app, get approved by the
management office, then log in with an ID and password. Some complexes
accept the old app account as is (checked 2026-12-11).

Login is HTTP Basic to the complex server's /v2/api/token. The reply's
access-token has the same shape as the UUID login (/v3/auth/login), so with
the complex URL added center.py uses it unchanged. Tokens last 60 minutes
("expired-min").
"""

from __future__ import annotations

import base64
import json
from typing import Any

from .const import V2_ACCOUNT_TOKEN_PATH, V2_USER_AGENT


def v2_account_base_url(url: str) -> str:
    """단지 서버 주소를 https 로 / The complex server URL, over https.

    목록의 몇 곳은 http:// 인데, http 는 응답이 없고 https 는 돼요
    (2026-12-11). 비밀번호를 평문으로 보내지 않게
    항상 https 를 써요.
    A few list entries are http://, but http doesn't answer while https
    works (2026-12-11). Always use https so the
    password never goes out in plain text.
    """
    url = url.strip().rstrip("/")
    if url.startswith("http://"):
        url = "https://" + url.removeprefix("http://")
    elif not url.startswith("https://"):
        url = "https://" + url
    return url


async def v2_account_login(
    session, base_url: str, username: str, password: str
) -> tuple[dict[str, Any] | None, Any]:
    """앱처럼 로그인해요 / Log in the way the app does.

    성공하면 (세션, None), 실패하면 (None, (오류 키, 내용)).
    Returns (session, None) on success, (None, (error key, detail)) on failure.
    """
    base_url = v2_account_base_url(base_url)
    # 앱: btoa(id.trim() + ":" + password.trim()) / The app trims both.
    cred = base64.b64encode(
        f"{username.strip()}:{password.strip()}".encode()
    ).decode()
    headers = {
        "Authorization": f"basic {cred}",
        "Content-Type": "application/json",
        "User-Agent": V2_USER_AGENT,
    }
    body = {"url": base_url, "type": "basic", "base64": cred}
    async with session.post(
        f"{base_url}{V2_ACCOUNT_TOKEN_PATH}", headers=headers, json=body, timeout=10
    ) as response:
        text = await response.text(errors="replace")
        status = response.status
    try:
        resp = json.loads(text)
    except ValueError:
        resp = None
    if status == 200 and isinstance(resp, dict) and resp.get("access-token"):
        # 앱도 응답 주소에서 단지 주소를 붙여요. / The app adds the URL too.
        return {**resp, "url": base_url}, None
    if isinstance(resp, dict) and resp.get("err"):
        return None, ("login_failed", resp["err"])
    # 상태 줄만으로는 이유를 모르니 서버가 보낸 내용도 붙여요.
    # The status alone says nothing; add what the server sent.
    body = " ".join(text.split())[:200]
    return None, ("login_failed", f"HTTP {status}" + (f": {body}" if body else ""))
