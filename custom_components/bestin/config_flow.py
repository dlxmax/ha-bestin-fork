"""Config flow to configure BESTIN."""

from __future__ import annotations
from typing import Any

import asyncio
import secrets
import voluptuous as vol

from homeassistant.core import callback
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlow,
    SOURCE_IMPORT,
)
from homeassistant.const import (
    CONF_IP_ADDRESS,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_UUID,
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    __version__ as HA_VERSION,
)
import homeassistant.helpers.config_validation as cv
from homeassistant.loader import async_get_integration

from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    selector,
)
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .hub import BestinHub
from .const import (
    DOMAIN,
    LOGGER,
    CONF_VERSION,
    CONF_VERSION_1,
    CONF_VERSION_2,
    CONF_SESSION,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_MAX_SEND_RETRY,
    DEFAULT_PACKET_VIEWER,
    V2_API_KEY,
    V2_DEVICE_ALIAS,
    V2_LOGIN_BODY,
    V2_LOGIN_URL,
    V2_REGISTRATION_URL,
    V2_USER_AGENT,
    V2_VALLEY_URL,
    V2_VERIFY_URL,
    CONF_V2_ACCOUNT_ID,
    CONF_V2_ACCOUNT_PASSWORD,
    CONF_V2_ACCOUNT_URL,
    CONF_CAR_POLL,
    CAR_POLL_MODES,
    DEFAULT_CAR_POLL,
    CONF_ENERGY_READS,
    DEFAULT_ENERGY_READS,
    ENERGY_READS_MODES,
)
from .v2_account import v2_account_base_url, v2_account_login
from .unite3_client import (
    CONF_UNITE3,
    PADS,
    Unite3AlreadyRegistered,
    Unite3AuthError,
    Unite3Client,
    Unite3Error,
    Unite3NeedsRegistration,
    aes_password,
    new_device_id,
)
from .iparkapp import fetch_directory
from .report import (
    build_issue_url,
    collect_secrets,
    error_text,
    flow_error_blocks,
    issue_title,
    scrub_text,
)
from .iparkapp_const import (
    CONF_IPARKAPP_PASSWORD,
    CONF_IPARKAPP_SITE,
    CONF_IPARKAPP_USERNAME,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_V2_SCAN_INTERVAL,
    CONF_FREQUENT_READS,
    CONF_SKIP_READS,
    CONF_FREQUENT_MINUTES,
    DEFAULT_FREQUENT_MINUTES,
    FREQUENT_MINUTES_RANGE,
    LOGIN_DATA_PATH,
    LOGIN_LANDING_PATH,
    USER_AGENT,
    CONF_DUTY_PULSE_ORDER,
    ROOM_SETTING_PREFIXES,
)


# 번역 문자열에는 URL 을 넣을 수 없어 (hassfest) 자리 표시자로 넘깁니다.
# hassfest does not allow URLs in translation strings, so they go in as placeholders.
_GUIDE_BASE = "https://github.com/dlxmax/ha-bestin-fork/blob/main/guide"
CENTER_GUIDE_URL = f"{_GUIDE_BASE}/center.md"
DUTY_CYCLE_GUIDE_URL = (
    f"{_GUIDE_BASE}/iparkapp.md#슬로우-듀티-사이클-제어--slow-duty-cycle-control"
)

def v2_new_uuid() -> str:
    """공식 앱과 같은 모양의 기기 UUID / A device UUID shaped like the app's.

    앱(generateUUID)은 "xxxx-xxxx-9xxx-yxxx-xxxx" 를 써요. y 는 8, 9, a, b 중 하나예요.
    The app (generateUUID) uses "xxxx-xxxx-9xxx-yxxx-xxxx", y being 8, 9, a or b.
    """
    h = secrets.token_hex(9)
    y = "89ab"[secrets.randbelow(4)]
    return f"{h[0:4]}-{h[4:8]}-9{h[8:11]}-{y}{h[11:14]}-{h[14:18]}"


class ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for BESTIN."""

    VERSION = 1
    data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return OptionsFlowHandler(entry)
    
    @staticmethod
    def int_between(min_int, max_int):
        """Return an integer between 'min_int' and 'max_int'."""
        return vol.All(vol.Coerce(int), vol.Range(min=min_int, max=max_int))

    async def _error_placeholders(
        self, step: str, exc: BaseException, user_input: dict[str, Any] | None
    ) -> dict[str, str]:
        """예상하지 못한 오류를 화면에 보이고 신고 링크를 만듭니다.

        아직 항목이 없어 진단을 내려받을 수 없는 단계입니다. 그래서 실제 오류와
        BESTIN 코드의 traceback 을 담은 GitHub 링크를 양식에 보여줍니다.

        Show an unexpected error on the form with a report link. No entry exists
        yet, so diagnostics can't be downloaded; the link carries the real error
        and the BESTIN frames of the traceback instead.
        """
        LOGGER.exception("설정 오류 / Setup step '%s' failed", step)
        secrets = collect_secrets({"input": user_input or {}, "site": self.data})
        try:
            version = str((await async_get_integration(self.hass, DOMAIN)).version)
        except Exception:  # noqa: BLE001
            version = None
        title = issue_title(f"setup:{step}", version, error_text(exc))
        url, _body = build_issue_url(
            scrub_text(title, secrets),
            "",
            flow_error_blocks(step, exc, version, HA_VERSION, secrets),
            attach_note=False,
        )
        return {
            "err": scrub_text(error_text(exc), secrets)[:300],
            "report": (
                "\n\n**[GitHub 에 문제 신고 / Report this on GitHub]("
                + url
                + ")** (내용은 GitHub 에서 확인 후 제출 / review it on GitHub before submitting)"
            ),
        }

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a flow initialized by the user."""
        return self.async_show_menu(
            step_id="user",
            # 대부분 스마트홈 연동을 써요. / Most people use the Smart Home integration.
            menu_options=["center", "unite3", "local", "iparkapp"],
        )

    async def async_step_local(
        self, 
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle local communication setup."""
        errors = {}
        placeholders = {"err": "", "report": ""}

        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input[CONF_PORT]
            hub = None
            connected = False

            try:
                hub = BestinHub(self.hass, entry=None)
                connected = await asyncio.wait_for(hub.connect(host, port), timeout=5)
            except asyncio.TimeoutError as ex:
                LOGGER.error(f"Connection to {host}:{port} failed due to timeout: {ex}")
                errors["base"] = "connect_failed"
            except Exception as ex:  # noqa: BLE001 / show the real error (issue #4)
                errors["base"] = "unknown_detail"
                placeholders = await self._error_placeholders("local", ex, user_input)
            finally:
                # 연결 확인용 소켓은 닫습니다. 항목이 설정되면 새로 엽니다.
                # Close the probe connection; setup opens its own.
                if hub is not None and hub.connection is not None:
                    try:
                        await hub.connection.close()
                    except Exception:  # noqa: BLE001
                        pass

            if not errors and not connected:
                errors["base"] = "connect_failed"
            if not errors:
                await self.async_set_unique_id(user_input[CONF_HOST])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input[CONF_HOST], data=user_input)

        return self.async_show_form(
            step_id="local",
            data_schema=vol.Schema({
                vol.Required(CONF_HOST): cv.string,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
            }),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def _v1_server_login(self, user_input, session) -> Any:
        """Login to the I'Park Smart Home server (v1) and retrieve session cookies."""
        url = f"http://{user_input[CONF_IP_ADDRESS]}/webapp/data/getLoginWebApp.php"
        params = {
            "login_ide": user_input[CONF_USERNAME],
            "login_pwd": user_input[CONF_PASSWORD],
        }

        try:
            async with session.get(url=url, params=params, timeout=5) as response:
                resp = await response.json(content_type="text/html")

                if response.status == 200 and "_fair" not in resp["ret"]:
                    cookies = response.cookies
                    new_cookie = {
                        "PHPSESSID": cookies.get("PHPSESSID").value if cookies.get("PHPSESSID") else None,
                        "user_id": cookies.get("user_id").value if cookies.get("user_id") else None,
                        "user_name": cookies.get("user_name").value if cookies.get("user_name") else None,
                    }
                    LOGGER.info(f"V1 login successful. Response: {resp}, Cookies: {new_cookie}")
                    return new_cookie, None
                elif "_fair" in resp["ret"]:
                    LOGGER.error(f"V1 login failed (200): Invalid credentials. {resp['msg']}")
                    return None, ("login_failed", resp["msg"])
                else:
                    LOGGER.error(f"V1 login failed. Status: {response.status}")
                    return None, ("network_error", None)

        except Exception as ex:
            LOGGER.error(f"V1 Login exception: {type(ex).__name__}. Details: {ex}")
            return None, ("unknown_detail", ex)

    async def _v2_server_login(self, user_input, session) -> Any:
        """Login to the I'Park Smart Home server (v2) and retrieve session cookies."""
        url = V2_LOGIN_URL
        # 공식 앱처럼 X-API-KEY 와 본문 "V2" 를 보내요 (#11, #12).
        # Send X-API-KEY and the "V2" body like the official app (#11, #12).
        headers = {
            "Content-Type": "application/json",
            "Authorization": user_input[CONF_UUID],
            "X-API-KEY": V2_API_KEY,
            "User-Agent": "mozilla/5.0 (windows nt 10.0; win64; x64) applewebkit/537.36 (khtml, like gecko) chrome/78.0.3904.70 safari/537.36"
        }

        try:
            async with session.post(
                url=url, headers=headers, data=V2_LOGIN_BODY, timeout=5
            ) as response:
                resp = await response.json()
        
                if response.status == 200:
                    LOGGER.info(f"V2 login successful: {resp}")
                    return resp, None
                elif response.status == 500:
                    LOGGER.error(f"V2 login failed (500): {resp["err"]}")
                    return None, ("login_failed", resp["err"])
                else:
                    LOGGER.error(f"V2 login failed. Status: {response.status}")
                    return None, ("network_error", None)
        
        except Exception as ex:
            LOGGER.error(f"V2 Login exception: {type(ex).__name__}. Details: {ex}")
            return None, ("unknown_detail", ex)

    async def _login_error_placeholders(
        self, step: str, detail: Any, user_input: dict[str, Any]
    ) -> dict[str, str]:
        """로그인 오류 내용을 양식용 값으로 / Login error detail for the form.

        v1.4.22 까지 v2 는 ``detail["msg"]`` 를 바로 읽어서, 네트워크 오류
        (detail 이 None) 때 TypeError 로 '알 수 없는 오류' 가 났습니다.
        Through v1.4.22 v2 read ``detail["msg"]`` directly, so a network error
        (detail None) crashed with TypeError and showed "unknown error".
        """
        if isinstance(detail, BaseException):
            return await self._error_placeholders(step, detail, user_input)
        if isinstance(detail, dict):
            detail = detail.get("msg", detail)
        return {"err": "" if detail is None else str(detail), "report": ""}

    async def async_step_center(
        self, 
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle user selection for center version."""
        errors = {}

        if user_input is not None:
            if user_input[CONF_VERSION] == CONF_VERSION_1:
                return await self.async_step_center_v1()
            else:
                return await self.async_step_center_v2_start()

        return self.async_show_form(
            step_id="center",
            data_schema=vol.Schema({
                "version": selector({
                    "select": {
                        "options": [CONF_VERSION_1, CONF_VERSION_2],
                        "mode": "dropdown",
                    }
                })
            }),
            errors=errors,
            description_placeholders={"center_guide_url": CENTER_GUIDE_URL},
        )

    async def async_step_center_v1(
        self, 
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the center version 1."""
        errors = {}
        description_placeholders = {"err": "", "report": ""}

        if user_input is not None:
            session = async_create_clientsession(self.hass)

            response, error_message = await self._v1_server_login(user_input, session)

            if error_message:
                errors["base"] = error_message[0]
                description_placeholders = await self._login_error_placeholders(
                    "center_v1", error_message[1], user_input
                )
            else:
                user_input[CONF_SESSION] = response
                await self.async_set_unique_id(user_input[CONF_USERNAME])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input[CONF_USERNAME], data=user_input)

        data_schema = vol.Schema({
            vol.Required(CONF_IP_ADDRESS): cv.string,
            vol.Required(CONF_USERNAME): cv.string,
            vol.Required(CONF_PASSWORD): cv.string,
        })

        return self.async_show_form(
            step_id="center_v1",
            data_schema=data_schema,
            errors=errors,
            description_placeholders=description_placeholders
        )

    async def async_step_center_v2(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the center version 2."""
        errors = {}
        description_placeholders = {"err": "", "report": ""}

        if user_input is not None:
            session = async_create_clientsession(self.hass)

            response, error_message = await self._v2_server_login(user_input, session)

            if error_message:
                errors["base"] = error_message[0]
                description_placeholders = await self._login_error_placeholders(
                    "center_v2", error_message[1], user_input
                )
            else:
                user_input[CONF_SESSION] = response
                await self.async_set_unique_id(user_input[CONF_UUID])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input[CONF_UUID], data=user_input)

        # 방금 등록했다면 UUID 를 채워 둬요. / Prefill the UUID we just registered.
        registered = getattr(self, "_v2_reg", {}).get("verified_uuid")
        data_schema = vol.Schema({
            vol.Required(
                CONF_UUID, default=registered or vol.UNDEFINED
            ): cv.string,
        })

        return self.async_show_form(
            step_id="center_v2",
            data_schema=data_schema,
            errors=errors,
            description_placeholders=description_placeholders
        )


    # ------------------------------------------------------------------
    # 스마트홈 2.0 새 기기 등록 (#26) / Smart Home 2.0 new device registration
    # 공식 앱(com.mobiletalk.valley 1.5.4)의 "장치인증" 과 같아요: 단지를 고르고,
    # 동/호로 등록하면 월패드에 6자리 번호가 떠요. 그 번호로 확인하면 UUID 가 생겨요.
    # Same as the official app's "device auth": pick the complex, register with
    # dong/ho, the wallpad shows a 6-digit code, verifying it activates the UUID.
    # ------------------------------------------------------------------

    async def _v2_auth_request(
        self,
        session,
        method: str,
        url: str,
        uuid: str | None = None,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        """center.hdc-smart.com /v3/auth 호출 / Call a /v3/auth endpoint like the app."""
        headers = {
            "X-API-KEY": V2_API_KEY,
            "Accept": "application/json",
            "User-Agent": V2_USER_AGENT,
        }
        if uuid is not None:
            headers["Authorization"] = uuid
            headers["Content-Type"] = "application/json"
        async with session.request(
            method, url, headers=headers, json=body, timeout=10
        ) as response:
            try:
                resp = await response.json(content_type=None)
            except ValueError:
                resp = None
            return response.status, resp

    @staticmethod
    def _v2_error_detail(status: int, resp: Any) -> Any:
        """서버 오류 내용 / What the server said went wrong.

        앱(presentAlert)은 500 일 때 ``err.msg`` 를 보여줘요.
        The app (presentAlert) shows ``err.msg`` on a 500.
        """
        if isinstance(resp, dict) and resp.get("err"):
            return resp["err"]
        return f"HTTP {status}"

    async def async_step_center_v2_start(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """아이디 로그인, 새 등록, 가진 UUID 중에서 / ID login, register, or a UUID."""
        return self.async_show_menu(
            step_id="center_v2_start",
            menu_options=["center_v2_account", "center_v2_register", "center_v2"],
        )

    async def _v2_load_complexes(self, session) -> list[dict[str, Any]]:
        """단지 목록(valley)을 한 번 받아 둬요 / Fetch the complex list once."""
        complexes = getattr(self, "_v2_complexes", None)
        if complexes is not None:
            return complexes
        try:
            status, resp = await self._v2_auth_request(session, "GET", V2_VALLEY_URL)
        except Exception as ex:  # noqa: BLE001
            LOGGER.warning("V2 complex list failed: %s: %s", type(ex).__name__, ex)
            status, resp = 0, None
        complexes = [
            c for c in (resp if status == 200 and isinstance(resp, list) else [])
            if isinstance(c, dict) and c.get("code") and c.get("name")
            # 앱도 시험용 단지는 숨겨요. / The app hides test complexes too.
            and c.get("vendor") != "시험용" and c.get("location") != "테스트"
        ]
        # 지역 안에서는 이름순(가나다)이에요. / Name order (가나다) within a region.
        complexes.sort(key=lambda c: c["name"])
        # 목록을 못 받았으면 다음에 다시 받아요. / Retry the list next time if it failed.
        if complexes:
            self._v2_complexes = complexes
        return complexes

    async def _v2_region_or_none(self, next_step: str) -> ConfigFlowResult | None:
        """지역을 아직 안 골랐으면 지역 화면을 보여요 / Ask for the region first.

        앱처럼 지역 → 단지 순서로 골라요. 170개 가까운 단지를 한 목록에서
        찾기 어려웠어요. 목록을 못 받으면 건너뛰어요.
        Like the app, pick the region, then the complex. Finding one of
        nearly 170 complexes in a single list was hard. Skipped when the
        list can't be fetched.
        """
        if getattr(self, "_v2_region", None) is not None:
            return None
        complexes = await self._v2_load_complexes(async_create_clientsession(self.hass))
        if not complexes:
            return None
        self._v2_next = next_step
        return await self.async_step_center_v2_region()

    async def async_step_center_v2_region(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """지역 고르기 / Pick the region."""
        complexes = self._v2_complexes
        if user_input is not None:
            self._v2_region = user_input["region"]
            return await getattr(self, f"async_step_{self._v2_next}")()
        counts: dict[str, int] = {}
        for c in complexes:
            region = c.get("location") or ""
            counts[region] = counts.get(region, 0) + 1
        return self.async_show_form(
            step_id="center_v2_region",
            data_schema=vol.Schema({
                vol.Required("region"): selector({
                    "select": {
                        "options": [
                            {"value": region, "label": f"{region or '?'} ({n})"}
                            for region, n in sorted(counts.items())
                        ],
                        "mode": "dropdown",
                    }
                }),
            }),
        )

    def _v2_site_selector(self) -> Any:
        """고른 지역의 단지 목록 / Complexes in the chosen region."""
        region = getattr(self, "_v2_region", None)
        complexes = [
            c for c in getattr(self, "_v2_complexes", None) or []
            if region is None or (c.get("location") or "") == region
        ]
        if not complexes:
            return None
        return selector({
            "select": {
                "options": [
                    {
                        "value": str(c["code"]),
                        "label": f"{c['name']} ({c.get('address') or c.get('location') or ''})",
                    }
                    for c in complexes
                ],
                "mode": "dropdown",
            }
        })

    async def async_step_center_v2_account(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """아이디/비밀번호로 로그인 / Log in with an ID and password (v2_account.py)."""
        errors: dict[str, str] = {}
        description_placeholders = {
            "err": "", "report": "", "center_guide_url": CENTER_GUIDE_URL,
            "server_example": "https://xxx.hdc-smart.com",
        }
        if user_input is None and (form := await self._v2_region_or_none("center_v2_account")):
            return form

        site_field = self._v2_site_selector()

        if user_input is not None:
            if site_field is not None:
                code = str(user_input["site"])
                base_url = next(
                    (c.get("url") for c in self._v2_complexes if str(c["code"]) == code), None
                )
            else:
                base_url = str(user_input["server"])
            session = async_create_clientsession(self.hass)
            resp, error = None, ("login_failed", "no server URL for this complex")
            if base_url:
                try:
                    resp, error = await v2_account_login(
                        session, base_url,
                        user_input[CONF_USERNAME], user_input[CONF_PASSWORD],
                    )
                except Exception as ex:  # noqa: BLE001
                    errors["base"] = "unknown_detail"
                    description_placeholders.update(
                        await self._error_placeholders("center_v2_account", ex, user_input)
                    )
            if not errors and error:
                LOGGER.error("V2 ID login failed: %s", error[1])
                errors["base"] = error[0]
                description_placeholders.update(
                    await self._login_error_placeholders(
                        "center_v2_account", error[1], user_input
                    )
                )
            elif not errors:
                site = resp.get("site") or ""
                identifier = resp.get("identifier") or ""
                await self.async_set_unique_id(
                    f"v2account:{site}:{identifier}:{user_input[CONF_USERNAME].strip()}"
                )
                self._abort_if_unique_id_configured()
                data = {
                    CONF_V2_ACCOUNT_URL: v2_account_base_url(base_url),
                    CONF_V2_ACCOUNT_ID: user_input[CONF_USERNAME].strip(),
                    CONF_V2_ACCOUNT_PASSWORD: user_input[CONF_PASSWORD].strip(),
                    CONF_SESSION: resp,
                }
                title = " ".join(p for p in (resp.get("site_name"), identifier) if p)
                return self.async_create_entry(title=title or "Smart Home 2.0", data=data)

        schema: dict[Any, Any] = {}
        if site_field is not None:
            schema[vol.Required("site")] = site_field
        else:
            # 목록이 없으면 단지 서버 주소를 받아요. / No list: take the server address.
            schema[vol.Required("server")] = cv.string
        schema[vol.Required(CONF_USERNAME)] = cv.string
        schema[vol.Required(CONF_PASSWORD)] = cv.string
        # 엘리베이터와 공동현관은 단지 기능을 읽어서 알아서 만들어요 (center.py
        # fetch_site_features). Elevator and lobby doors are found from the
        # complex's features (center.py fetch_site_features).
        return self.async_show_form(
            step_id="center_v2_account",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders=description_placeholders,
        )

    async def async_step_center_v2_register(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """단지와 동/호를 받아 등록을 시작해요 / Pick the complex and start registering."""
        errors: dict[str, str] = {}
        description_placeholders = {
            "err": "", "report": "", "center_guide_url": CENTER_GUIDE_URL,
        }
        if user_input is None and (form := await self._v2_region_or_none("center_v2_register")):
            return form
        session = async_create_clientsession(self.hass)

        if user_input is not None:
            site = str(user_input["site"]).strip()
            # "101동", "1203호" 처럼 적어도 숫자만 보내요. / Accept "101동" / "1203호" too.
            dong = str(user_input["dong"]).strip().removesuffix("동").strip()
            ho = str(user_input["ho"]).strip().removesuffix("호").strip()
            uuid = v2_new_uuid()
            try:
                status, resp = await self._v2_auth_request(
                    session, "POST", V2_REGISTRATION_URL, uuid,
                    {
                        "type": "homedev",
                        "site": site,
                        "identifier": f"{dong}/{ho}",
                        "alias": V2_DEVICE_ALIAS,
                    },
                )
            except Exception as ex:  # noqa: BLE001
                errors["base"] = "unknown_detail"
                description_placeholders.update(
                    await self._error_placeholders("center_v2_register", ex, user_input)
                )
            else:
                # 앱처럼 2xx 면 성공이에요. / Any 2xx is success, as in the app.
                if 200 <= status < 300 and isinstance(resp, dict) and resp.get("transaction"):
                    LOGGER.info("V2 registration started for site %s", site)
                    self._v2_reg = {"uuid": uuid, "transaction": resp["transaction"]}
                    return await self.async_step_center_v2_verify()
                LOGGER.error("V2 registration failed: %s %s", status, resp)
                errors["base"] = "registration_failed"
                description_placeholders.update(
                    await self._login_error_placeholders(
                        "center_v2_register", self._v2_error_detail(status, resp), user_input
                    )
                )

        site_field = self._v2_site_selector()
        if site_field is None:
            # 목록이 없으면 단지 코드를 직접 받아요. / No list: take the complex code by hand.
            site_field = cv.string

        return self.async_show_form(
            step_id="center_v2_register",
            data_schema=vol.Schema({
                vol.Required("site"): site_field,
                vol.Required("dong"): cv.string,
                vol.Required("ho"): cv.string,
            }),
            errors=errors,
            description_placeholders=description_placeholders,
        )

    async def async_step_center_v2_verify(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """월패드의 6자리 번호로 확인해요 / Verify with the wallpad's 6-digit code."""
        errors: dict[str, str] = {}
        description_placeholders = {"err": "", "report": ""}
        reg = self._v2_reg

        if user_input is not None:
            session = async_create_clientsession(self.hass)
            try:
                status, resp = await self._v2_auth_request(
                    session, "POST", V2_VERIFY_URL, reg["uuid"],
                    {
                        "transaction": reg["transaction"],
                        "password": str(user_input["code"]).strip(),
                    },
                )
            except Exception as ex:  # noqa: BLE001
                errors["base"] = "unknown_detail"
                description_placeholders = await self._error_placeholders(
                    "center_v2_verify", ex, user_input
                )
            else:
                if 200 <= status < 300:
                    LOGGER.info("V2 device registered")
                    reg["verified_uuid"] = reg["uuid"]
                    return await self.async_step_center_v2()
                LOGGER.error("V2 verify failed: %s %s", status, resp)
                errors["base"] = "verify_failed"
                description_placeholders = await self._login_error_placeholders(
                    "center_v2_verify", self._v2_error_detail(status, resp), user_input
                )

        return self.async_show_form(
            step_id="center_v2_verify",
            data_schema=vol.Schema({vol.Required("code"): cv.string}),
            errors=errors,
            description_placeholders=description_placeholders,
        )

    # ------------------------------------------------------------------
    # 베스틴 3.0 / 아이파크홈 앱 (unite3.py): 앱과 단지를 먼저 고르고, 서버의
    # 단지 목록으로 태블릿 방식과 휴대폰 방식을 정해요. 처음에는 월패드의
    # 6자리 번호로 한 번 등록해요.
    # BESTIN 3.0 / 아이파크홈 app (unite3.py): the app and complex come first,
    # and the server's complex lists pick the route: tablet where the server
    # offers it, phone everywhere else. The first time, HA is registered once
    # with the wallpad's code.
    # ------------------------------------------------------------------

    async def async_step_unite3(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """앱 / The app."""
        if user_input is not None:
            self._unite3 = {"app": user_input["app"]}
            return await self.async_step_unite3_site()
        return self.async_show_form(
            step_id="unite3",
            data_schema=vol.Schema({
                vol.Required("app", default="bestin"): selector({
                    "select": {
                        "options": [k for k, p in PADS.items() if p.role == "TABLET"],
                        "translation_key": "unite3_app",
                        "mode": "list",
                    }
                }),
            }),
            description_placeholders={"err": "", "report": ""},
        )

    async def _unite3_sites(self, app: str) -> dict[str, tuple[str, dict]]:
        """Both complex lists, fetched at setup because the server changes them.

        Code -> (profile, complex). A complex on both lists takes the tablet
        route, which leaves the account's phone login alone.
        """
        session = async_create_clientsession(self.hass)
        sites: dict[str, tuple[str, dict]] = {}
        for key in (f"{app}_phone", app):
            for site in await Unite3Client(session, key, "").complexes():
                sites[str(site["code"])] = (key, site)
        return sites

    async def async_step_unite3_site(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """단지: 로그인 방식이 여기서 정해져요 / The complex; it sets the route."""
        errors: dict[str, str] = {}
        placeholders = {"err": "", "report": ""}
        reg = self._unite3
        if not reg.get("sites"):
            try:
                reg["sites"] = await self._unite3_sites(reg["app"])
            except Unite3Error as ex:
                LOGGER.error("BESTIN 3.0 complex list failed: %s", ex)
                reg["sites"] = {}
                placeholders["err"] = str(ex)[:200]
        sites: dict[str, tuple[str, dict]] = reg["sites"]
        if not sites:
            # Submitting the empty form fetches the lists again.
            errors["base"] = "unite3_sites_failed"
        elif user_input is not None and str(user_input.get("site")) in sites:
            reg["pad_key"], reg["site"] = sites[str(user_input["site"])]
            role = PADS[reg["pad_key"]].role
            LOGGER.info("BESTIN 3.0: complex %s takes the %s route",
                        reg["site"].get("code"), role.lower())
            if role == "PHONE":
                return await self.async_step_unite3_phone()
            return await self.async_step_unite3_login()

        options = sorted(
            ({"value": code,
              "label": " ".join(str(v) for v in (s.get("location"), s.get("name")) if v)}
             for code, (_, s) in sites.items()),
            key=lambda o: o["label"],
        )
        schema: dict[Any, Any] = {}
        if options:
            schema[vol.Required("site")] = selector({
                "select": {"options": options, "mode": "dropdown"}
            })
        return self.async_show_form(
            step_id="unite3_site",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_unite3_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """태블릿 방식: 아이디와 비밀번호 / Tablet route: ID and password."""
        return await self._unite3_login_step("unite3_login", user_input)

    async def async_step_unite3_phone(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """휴대폰 방식: 앱을 쓰지 않는 가족의 아이디 / Phone route: a household member's ID."""
        return await self._unite3_login_step("unite3_phone", user_input)

    async def _unite3_login_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        reg = self._unite3
        errors: dict[str, str] = {}
        placeholders = {"err": "", "report": "", "site": str(reg["site"].get("name") or "")}
        if user_input is not None:
            login_id = str(user_input[CONF_USERNAME]).strip()
            password_enc = aes_password(str(user_input[CONF_PASSWORD]).strip())
            client = Unite3Client(async_create_clientsession(self.hass), reg["pad_key"],
                                  new_device_id())
            reg.update({"client": client, "login_id": login_id, "password_enc": password_enc})
            try:
                await client.account_login(login_id, password_enc)
                await client.home_login()
            except Unite3AuthError as ex:
                LOGGER.error("BESTIN 3.0 login refused: %s", ex)
                errors["base"] = "login_failed"
                placeholders["err"] = str(ex)[:200]
            except Unite3NeedsRegistration:
                LOGGER.info("BESTIN 3.0: not registered yet (%s), registering", client.pad.role.lower())
                return await self.async_step_unite3_register()
            except Unite3Error as ex:
                LOGGER.error("BESTIN 3.0 login failed: %s", ex)
                errors["base"] = "connect_failed_detail"
                placeholders["err"] = str(ex)[:200]
            except Exception as ex:  # noqa: BLE001
                errors["base"] = "unknown_detail"
                placeholders.update(await self._error_placeholders("unite3", ex, user_input))
            else:
                return await self._unite3_create_entry()

        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({
                vol.Required(CONF_USERNAME): cv.string,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type="password")
                ),
            }),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_unite3_register(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """동/호를 받아 월패드에 번호를 띄워요 / Dong and ho; the wallpad then
        shows a code."""
        errors: dict[str, str] = {}
        reg = self._unite3
        site: dict = reg["site"]
        placeholders = {"err": "", "report": "", "site": str(site.get("name") or "")}
        client: Unite3Client = reg["client"]

        if user_input is not None:
            dong = str(user_input["dong"]).strip().removesuffix("동").strip()
            ho = str(user_input["ho"]).strip().removesuffix("호").strip()
            try:
                transaction = await client.request_code(site, dong, ho)
            except Unite3AlreadyRegistered as ex:
                # The app could reset it (UNI1112), but that removes the other registration.
                LOGGER.error("BESTIN 3.0: already registered: %s", ex)
                errors["base"] = "unite3_already_registered"
            except Unite3Error as ex:
                LOGGER.error("BESTIN 3.0 code request failed: %s", ex)
                errors["base"] = "registration_failed"
                placeholders["err"] = str(ex)[:200]
            else:
                reg.update({"dong": dong, "ho": ho, "transaction": transaction})
                return await self.async_step_unite3_verify()

        return self.async_show_form(
            step_id="unite3_register",
            data_schema=vol.Schema({
                vol.Required("dong"): cv.string,
                vol.Required("ho"): cv.string,
            }),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_unite3_verify(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """월패드의 6자리 번호 / The wallpad's 6-digit code."""
        errors: dict[str, str] = {}
        placeholders = {"err": "", "report": ""}
        reg = self._unite3
        client: Unite3Client = reg["client"]
        if user_input is not None:
            code = str(user_input["code"]).strip()
            try:
                await client.verify_code(reg["site"], reg["dong"], reg["ho"], code,
                                         reg["transaction"])
                await client.home_login()
            except Unite3Error as ex:
                LOGGER.error("BESTIN 3.0 code check failed: %s", ex)
                errors["base"] = "verify_failed"
                placeholders["err"] = str(ex)[:200]
            else:
                LOGGER.info("BESTIN 3.0 %s registered", client.pad.role.lower())
                return await self._unite3_create_entry()
        return self.async_show_form(
            step_id="unite3_verify",
            data_schema=vol.Schema({vol.Required("code"): cv.string}),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def _unite3_create_entry(self) -> ConfigFlowResult:
        reg = self._unite3
        client: Unite3Client = reg["client"]
        await self.async_set_unique_id(
            f"unite3:{client.site}:{client.identifier}:{reg['login_id']}"
        )
        self._abort_if_unique_id_configured()
        site_name = str(client.login.get("siteName") or "")
        data = {CONF_UNITE3: {
            "vendor": client.pad_key,
            "login_id": reg["login_id"],
            "password_enc": reg["password_enc"],
            "device_id": client.device_id,
            "unite_div": client.unite_div,
            "site": client.site,
            "identifier": client.identifier,
            "site_name": site_name,
        }}
        title = " ".join(p for p in (site_name, client.identifier) if p)
        return self.async_create_entry(title=title or "BESTIN 3.0", data=data)

    # ------------------------------------------------------------------
    # 아이디/비밀번호 바꾸기 / Change the ID and password
    # ------------------------------------------------------------------
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """항목을 지우지 않고 로그인을 바꿔요 / Change the login in place.

        항목의 unique_id 는 그대로 둬요. 허브 기기와 엔티티 ID 가 거기서
        나와서, 바꾸면 모든 기기가 새로 생겨요.
        The entry's unique_id stays as it is: the hub device and entity IDs
        come from it, so changing it would recreate every device.
        """
        return await self._credentials_step("reconfigure", user_input)

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """로그인이 거절되면 HA 가 여기로 와요 / HA starts here after a refused login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._credentials_step("reauth_confirm", user_input)

    @staticmethod
    def _login_of(data: dict[str, Any]) -> str | None:
        """항목의 아이디, 아이디 로그인이 아니면 None / The entry's ID, or None
        when it doesn't log in with one (UUID or RS-485)."""
        if CONF_V2_ACCOUNT_ID in data:
            return data[CONF_V2_ACCOUNT_ID]
        if CONF_UNITE3 in data:
            return data[CONF_UNITE3]["login_id"]
        if CONF_IPARKAPP_USERNAME in data:
            return data[CONF_IPARKAPP_USERNAME]
        return data.get(CONF_USERNAME)

    async def _credentials_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        current = self._login_of(entry.data)
        if current is None:
            return self.async_abort(reason="no_login")
        errors: dict[str, str] = {}
        placeholders = {"err": "", "report": "", "title": entry.title}
        if user_input is not None:
            login_id = str(user_input[CONF_USERNAME]).strip()
            password = str(user_input[CONF_PASSWORD]).strip()
            try:
                data, error = await self._check_new_login(entry, login_id, password)
            except Exception as ex:  # noqa: BLE001
                data, error = None, ("unknown_detail", ex)
            if data is not None:
                LOGGER.info("Login changed for %s", entry.title)
                return self.async_update_reload_and_abort(
                    entry, data=data,
                    reason="reauth_successful" if step_id == "reauth_confirm"
                    else "reconfigure_successful",
                )
            errors["base"] = error[0]
            placeholders.update(
                await self._login_error_placeholders(step_id, error[1], user_input)
            )
            placeholders["title"] = entry.title
            current = login_id
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({
                vol.Required(CONF_USERNAME, default=current): cv.string,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type="password")
                ),
            }),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def _check_new_login(
        self, entry: ConfigEntry, login_id: str, password: str
    ) -> tuple[dict[str, Any] | None, Any]:
        """새 로그인을 해 보고 같은 집인지 봐요 / Try the new login and check
        it reaches the same home. Returns (new entry data, None) or
        (None, (error key, detail))."""
        old = dict(entry.data)
        session = async_create_clientsession(self.hass)
        if CONF_V2_ACCOUNT_ID in old:
            resp, error = await v2_account_login(
                session, old[CONF_V2_ACCOUNT_URL], login_id, password
            )
            if error:
                return None, error
            # unique_id: v2account:{site}:{identifier}:{처음 아이디 / first ID}
            _, site, identifier = (entry.unique_id or "::").split(":")[:3]
            got = (str(resp.get("site") or ""), str(resp.get("identifier") or ""))
            if got != (site, identifier):
                return None, ("other_home", " ".join(got))
            return {**old, CONF_V2_ACCOUNT_ID: login_id,
                    CONF_V2_ACCOUNT_PASSWORD: password, CONF_SESSION: resp}, None
        if CONF_UNITE3 in old:
            cfg = old[CONF_UNITE3]
            password_enc = aes_password(password)
            # 같은 장치 ID 로 / With the same device ID, so it stays this tablet.
            client = Unite3Client(session, cfg["vendor"], cfg["device_id"],
                                  cfg.get("unite_div", ""))
            try:
                await client.account_login(login_id, password_enc)
                await client.home_login()
            except Unite3AuthError as ex:
                return None, ("login_failed", str(ex)[:200])
            except Unite3NeedsRegistration:
                return None, ("unite3_not_registered", None)
            except Unite3Error as ex:
                return None, ("connect_failed_detail", str(ex)[:200])
            got = (str(client.site), str(client.identifier))
            if got != (str(cfg["site"]), str(cfg["identifier"])):
                return None, ("other_home", " ".join(got))
            return {**old, CONF_UNITE3: {**cfg, "login_id": login_id,
                                         "password_enc": password_enc}}, None
        if CONF_IPARKAPP_USERNAME in old:
            ok, err = await self._iparkapp_verify_login(
                session, old[CONF_IPARKAPP_SITE], login_id, password
            )
            if not ok:
                if isinstance(err, BaseException):
                    return None, ("unknown_detail", err)
                return None, (err or "login_failed", None)
            return {**old, CONF_IPARKAPP_USERNAME: login_id,
                    CONF_IPARKAPP_PASSWORD: password}, None
        new = {**old, CONF_USERNAME: login_id, CONF_PASSWORD: password}
        resp, error = await self._v1_server_login(new, session)
        if error:
            return None, error
        return {**new, CONF_SESSION: resp}, None

    # ------------------------------------------------------------------
    # iPark 스마트홈 앱 — new gateway type config flow
    # iPark Smarthome App config flow
    # ------------------------------------------------------------------

    async def async_step_iparkapp(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """단지 선택 단계 — Step 1: pick the apartment complex."""
        errors: dict[str, str] = {}
        session = async_create_clientsession(self.hass)

        # 디렉터리를 로딩하고 셀렉터에 표시합니다 — Try the directory first.
        directory = await fetch_directory(session)
        site_choices = {
            f"{item['sitecode']}|{item['ip']}": f"{item['sitename']} ({item['ip']})"
            for item in directory
            if item.get("sitecode") and item.get("ip") and item.get("sitename")
        }

        if user_input is not None:
            picked = user_input.get("site")
            if picked == "__manual__" or not directory:
                # 매뉴얼 입력 단계로 전환 — Switch to manual entry.
                return await self.async_step_iparkapp_manual()

            sitecode, ip = picked.split("|", 1)
            match = next(
                (it for it in directory if it.get("sitecode") == sitecode), None
            )
            if match is None:
                errors["base"] = "directory_lookup_failed"
            else:
                self.data = {CONF_IPARKAPP_SITE: match}
                return await self.async_step_iparkapp_login()

        if not site_choices:
            # 디렉터리 응답 실패 시 매뉴얼로 폴백 — Fall back to manual on directory error.
            return await self.async_step_iparkapp_manual()

        # 매뉴얼 입력 옵션 추가 — Append a manual-entry option to the dropdown.
        choices = dict(site_choices)
        choices["__manual__"] = "직접 입력 / Enter manually"

        data_schema = vol.Schema(
            {
                vol.Required("site"): selector(
                    {
                        "select": {
                            "options": [
                                {"value": k, "label": v} for k, v in choices.items()
                            ],
                            "mode": "dropdown",
                        }
                    }
                ),
            }
        )
        return self.async_show_form(
            step_id="iparkapp",
            data_schema=data_schema,
            errors=errors,
        )

    async def async_step_iparkapp_manual(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """단지 정보 직접 입력 — Step 1b: manually enter the site fields."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self.data = {
                CONF_IPARKAPP_SITE: {
                    "sitecode": user_input.get("sitecode", "").strip(),
                    "sitename": user_input.get("sitename", "").strip()
                                 or user_input["ip"].strip(),
                    "ip": user_input["ip"].strip(),
                    "weather": user_input.get("weather", "").strip(),
                    "lat": user_input.get("lat", "").strip(),
                    "lng": user_input.get("lng", "").strip(),
                }
            }
            return await self.async_step_iparkapp_login()

        data_schema = vol.Schema(
            {
                vol.Required("ip"): cv.string,
                vol.Optional("sitename", default=""): cv.string,
                vol.Optional("sitecode", default=""): cv.string,
                vol.Optional("weather", default=""): cv.string,
                vol.Optional("lat", default=""): cv.string,
                vol.Optional("lng", default=""): cv.string,
            }
        )
        return self.async_show_form(
            step_id="iparkapp_manual",
            data_schema=data_schema,
            errors=errors,
        )

    async def async_step_iparkapp_login(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """로그인 단계 — Step 2: username + password (no token copy-paste needed)."""
        errors: dict[str, str] = {}
        description_placeholders: dict[str, str] = {"err": "", "report": ""}

        if user_input is not None:
            session = async_create_clientsession(self.hass)
            site = self.data[CONF_IPARKAPP_SITE]
            ok, err = await self._iparkapp_verify_login(
                session,
                site,
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if not ok and isinstance(err, BaseException):
                errors["base"] = "unknown_detail"
                description_placeholders = await self._error_placeholders(
                    "iparkapp_login", err, user_input
                )
            elif not ok:
                errors["base"] = err or "login_failed"
                description_placeholders = {"err": "", "report": ""}
            else:
                entry_data = {
                    CONF_IPARKAPP_SITE: site,
                    CONF_IPARKAPP_USERNAME: user_input[CONF_USERNAME],
                    CONF_IPARKAPP_PASSWORD: user_input[CONF_PASSWORD],
                }
                # 단지 IP + 사용자명을 unique_id 로 사용 (한 사용자가 여러 단지 가능)
                # Use site IP + username as the unique_id (a user can pair to >1 site).
                unique_id = f"iparkapp:{site['ip']}:{user_input[CONF_USERNAME]}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                title = (
                    f"{site.get('sitename') or site['ip']} "
                    f"— {user_input[CONF_USERNAME]}"
                )
                return self.async_create_entry(title=title, data=entry_data)

        data_schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): cv.string,
                vol.Required(CONF_PASSWORD): cv.string,
            }
        )
        return self.async_show_form(
            step_id="iparkapp_login",
            data_schema=data_schema,
            errors=errors,
            description_placeholders=description_placeholders,
        )

    @staticmethod
    async def _iparkapp_verify_login(
        session,
        site: dict[str, str],
        username: str,
        password: str,
    ) -> tuple[bool, str | BaseException | None]:
        """로그인 확인 — Run the 2-step login to verify credentials.

        Returns ``(True, None)`` on success or ``(False, error_key)`` where
        ``error_key`` is one of the keys translated in the JSON files, or the
        exception itself when something unexpected went wrong.
        """
        ip = site["ip"]
        landing_url = f"http://{ip}{LOGIN_LANDING_PATH}"
        landing_params = {
            "device": "WA",
            "login_ide": username,
            "login_pwd": password,
            "SITEWeather": site.get("weather", ""),
            "SITELat": site.get("lat", ""),
            "SITELng": site.get("lng", ""),
        }
        try:
            async with session.get(
                landing_url,
                params=landing_params,
                headers={"User-Agent": USER_AGENT},
                timeout=10,
            ) as resp:
                if resp.status >= 400:
                    return False, "network_error"

            data_url = f"http://{ip}{LOGIN_DATA_PATH}"
            data_body = {
                "device": "WA",
                "login_ide": username,
                "login_pwd": password,
                "siteweather": site.get("weather", ""),
                "sitelat": site.get("lat", ""),
                "sitelng": site.get("lng", ""),
            }
            async with session.post(
                data_url,
                data=data_body,
                headers={
                    "User-Agent": USER_AGENT,
                    "X-Requested-With": "XMLHttpRequest",
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                },
                timeout=10,
            ) as resp:
                payload = await resp.json(content_type=None)
                if payload.get("ret") == "success":
                    return True, None
                return False, "login_failed"
        except asyncio.TimeoutError:
            return False, "connect_failed"
        except Exception as ex:  # pragma: no cover — defensive
            LOGGER.warning("iparkapp login verify exception: %s", ex)
            return False, ex


class OptionsFlowHandler(OptionsFlow):
    """Handle an option flow for BESTIN."""

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize options flow."""
        self.entry = entry
    
    def get_data_schema(self) -> vol.Schema:
        """Get the appropriate schema based on the entry data."""
        # iPark 스마트홈 앱 — new gateway type takes its own option panel.
        if CONF_IPARKAPP_SITE in self.entry.data:
            fields: dict[Any, Any] = {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=self.entry.options.get(
                        CONF_SCAN_INTERVAL, DEFAULT_POLL_INTERVAL
                    ),
                ): cv.positive_int,
            }
            self._add_pulse_order_field(fields)
            return vol.Schema(fields)
        if CONF_UNITE3 in self.entry.data:
            fields = {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=self.entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): cv.positive_int,
            }
            self._add_pulse_order_field(fields)
            return vol.Schema(fields)
        if CONF_SESSION not in self.entry.data:
            fields = {
                vol.Required(
                    "max_send_retry",
                    default=self.entry.options.get("max_send_retry", DEFAULT_MAX_SEND_RETRY)
                ): ConfigFlow.int_between(1, 30),
                vol.Required(
                    "packet_viewer",
                    default=self.entry.options.get("packet_viewer", DEFAULT_PACKET_VIEWER)
                ): cv.boolean,
            }
            # RS-485 도 듀티 사이클을 해요 / RS-485 duty cycles too.
            self._add_pulse_order_field(fields)
            return vol.Schema(fields)
        fields = {
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=self.entry.options.get(
                    CONF_SCAN_INTERVAL,
                    DEFAULT_V2_SCAN_INTERVAL if self._is_v2() else DEFAULT_SCAN_INTERVAL,
                )
            ): cv.positive_int,
        }
        if self._is_v2():
            # 차량 입출차 읽기: 끄기, 정기 조회와 함께, 2분마다 (자동화용).
            # Car entry reads: off, with the regular update, every 2 minutes.
            fields[vol.Required(
                CONF_CAR_POLL,
                default=self.entry.options.get(CONF_CAR_POLL, DEFAULT_CAR_POLL),
            )] = selector({
                "select": {
                    "options": list(CAR_POLL_MODES),
                    "translation_key": CONF_CAR_POLL,
                    "mode": "dropdown",
                }
            })
            # 에너지: 매시간이나 하루 한 번 / Energy: every hour or once a day.
            fields[vol.Required(
                CONF_ENERGY_READS,
                default=self.entry.options.get(CONF_ENERGY_READS, DEFAULT_ENERGY_READS),
            )] = selector({
                "select": {
                    "options": list(ENERGY_READS_MODES),
                    "translation_key": CONF_ENERGY_READS,
                    "mode": "dropdown",
                }
            })
            self._add_frequent_fields(fields)
        # 1.0 과 2.0 도 듀티 사이클을 해요 / 1.0 and 2.0 duty cycle too.
        self._add_pulse_order_field(fields)
        return vol.Schema(fields)

    def _api(self) -> Any:
        """불러온 항목의 API, 없으면 None / The loaded entry's API, or None."""
        hass = getattr(self, "hass", None)
        hub = hass.data.get(DOMAIN, {}).get(self.entry.entry_id) if hass else None
        return getattr(hub, "api", None)

    def _add_frequent_fields(self, fields: dict[Any, Any]) -> None:
        """자주 읽을 기기와 간격 / Devices to read often, and how often.

        선택지는 불러온 항목이 읽는 것들이에요. 이미 고른 것은 지금 목록에
        없어도 남겨요.
        The choices are what the loaded entry reads; a saved pick stays even
        when the current list doesn't have it.
        """
        api = self._api()
        hass = getattr(self, "hass", None)
        korean = bool(hass) and (hass.config.language or "").startswith("ko")
        choices = (
            api.frequent_read_choices(korean) if hasattr(api, "frequent_read_choices") else {}
        )
        saved = [str(k) for k in (self.entry.options.get(CONF_FREQUENT_READS) or [])]
        for key in saved:
            choices.setdefault(key, key)
        fields[vol.Optional(CONF_FREQUENT_READS, default=saved)] = selector({
            "select": {
                "options": [{"value": k, "label": v} for k, v in choices.items()],
                "multiple": True,
                "mode": "dropdown",
            }
        })
        fields[vol.Required(
            CONF_FREQUENT_MINUTES,
            default=self.entry.options.get(CONF_FREQUENT_MINUTES, DEFAULT_FREQUENT_MINUTES),
        )] = selector({
            "number": {
                "min": FREQUENT_MINUTES_RANGE[0],
                "max": FREQUENT_MINUTES_RANGE[1],
                "step": 1,
                "unit_of_measurement": "min",
                "mode": "box",
            }
        })
        # 읽지 않을 기기: 같은 선택지 / Devices not to read: the same choices.
        skipped = [str(k) for k in (self.entry.options.get(CONF_SKIP_READS) or [])]
        skip_choices = dict(choices)
        for key in skipped:
            skip_choices.setdefault(key, key)
        fields[vol.Optional(CONF_SKIP_READS, default=skipped)] = selector({
            "select": {
                "options": [{"value": k, "label": v} for k, v in skip_choices.items()],
                "multiple": True,
                "mode": "dropdown",
            }
        })

    def _call_placeholders(self) -> dict[str, str]:
        """설정 화면에 보일 요청 수 / Request counts for the settings form."""
        api = self._api()
        if not hasattr(api, "estimate_calls_per_hour"):
            return {"calls_per_hour": "?", "calls_last_hour": "?"}
        return {
            "calls_per_hour": str(api.estimate_calls_per_hour(dict(self.entry.options))),
            "calls_last_hour": str(api.call_counts()["last_hour"]),
        }

    def _is_v2(self) -> bool:
        """스마트홈 2.0 (클라우드) 항목 / A Smart Home 2.0 cloud entry."""
        return CONF_SESSION in self.entry.data and CONF_USERNAME not in self.entry.data

    def _add_pulse_order_field(self, fields: dict[Any, Any]) -> None:
        """듀티 사이클 펄스 순서 / Duty-cycle pulse order.

        방별 온도계와 밸브 열림 시간은 온도조절기 기기 페이지에 있어요.
        A room's thermometer and valve open time are on the thermostat
        device page.
        """
        # 비우면 순서가 지워지도록 suggested_value 를 써요.
        # suggested_value so clearing the field really removes the order.
        fields[vol.Optional(
            CONF_DUTY_PULSE_ORDER,
            description={"suggested_value": self.entry.options.get(CONF_DUTY_PULSE_ORDER)},
        )] = selector({"text": {}})

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """옵션 메뉴 / Options menu: settings, or report a problem (v1.4.23)."""
        if self.entry.source == SOURCE_IMPORT:
            return self.async_show_form(step_id="init", data_schema=None)
        return self.async_show_menu(
            step_id="init",
            menu_options=["settings", "report"],
        )

    async def async_step_settings(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle options flow."""
        errors = {}

        if user_input is not None:
            # 기기 페이지에서 저장한 방별 설정은 그대로 둬요.
            # Keep the per-room settings saved from the device page.
            kept = {
                key: value for key, value in self.entry.options.items()
                if key.startswith(ROOM_SETTING_PREFIXES)
            }
            return self.async_create_entry(title="", data={**kept, **user_input})

        return self.async_show_form(
            step_id="settings",
            data_schema=self.get_data_schema(),
            errors=errors,
            description_placeholders={
                "duty_cycle_guide_url": DUTY_CYCLE_GUIDE_URL,
                **self._call_placeholders(),
            },
        )

    def _diagnostics_link(self) -> str:
        """진단 파일을 바로 내려받는 서명된 링크 / Signed diagnostics download link.

        HA 의 '진단 다운로드' 버튼과 같은 방식으로, 지금 이 창을 연 관리자의
        토큰으로 10분짜리 서명 링크를 만듭니다. 토큰을 찾지 못하면 통합 페이지로
        보냅니다 (거기서 점 세 개 메뉴로 받으면 됩니다).
        Signs a 10 minute link with the token of the admin who opened this
        dialog, the same way HA's own download button does. Without that token
        it links to the integration page, where the three-dot menu has it.
        """
        fallback = f"/config/integrations/integration/{DOMAIN}"
        try:
            from datetime import timedelta

            from homeassistant.components.http.auth import async_sign_path
            from homeassistant.components.http.const import (
                KEY_HASS_REFRESH_TOKEN_ID,
            )
            from homeassistant.helpers.http import current_request

            token_id = None
            request = current_request.get()
            if request is not None and KEY_HASS_REFRESH_TOKEN_ID in request:
                token_id = request[KEY_HASS_REFRESH_TOKEN_ID]
            else:
                from homeassistant.components.websocket_api import (
                    current_connection,
                )

                conn = current_connection.get()
                if conn is not None:
                    token_id = conn.refresh_token_id
            if not token_id:
                return fallback
            return async_sign_path(
                self.hass,
                f"/api/diagnostics/config_entry/{self.entry.entry_id}",
                timedelta(minutes=10),
                refresh_token_id=token_id,
            )
        except Exception as ex:  # noqa: BLE001
            LOGGER.debug("Could not sign the diagnostics link: %r", ex)
            return fallback

    async def async_step_report(
        self,
        user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """문제 신고 / Report a problem.

        사용자가 적은 내용과 가린 요약으로 GitHub 새 이슈 링크를 만듭니다.
        통합은 아무것도 보내지 않고, 사용자가 GitHub 에서 확인 후 제출합니다.
        Builds a GitHub new-issue link from what the user typed plus the
        redacted summary. Nothing is sent: the user reviews and submits it.
        """
        if user_input is not None:
            # diagnostics 는 HA 의 diagnostics 구성요소를 불러오므로 필요할 때만
            # 가져옵니다. Imported on use: it pulls in HA's diagnostics component.
            from .diagnostics import async_build_report

            url, body = await async_build_report(
                self.hass, self.entry, user_input.get("description", "")
            )
            # 옵션을 건드리지 않고 끝내려고 abort 를 씁니다. 빈 data 로
            # create_entry 를 하면 옵션이 지워집니다.
            # Abort ends the flow without touching options; create_entry with
            # empty data would wipe them.
            return self.async_abort(
                reason="report_ready",
                description_placeholders={
                    "url": url,
                    # 번역 문자열 안에 HTML 태그를 쓰면 HA 화면이 INVALID_TAG
                    # 오류를 냅니다. 그래서 링크 태그는 자리표시자 값으로 넣습니다.
                    # target 이 있어야 HA 가 앱 안 이동으로 가로채지 않고
                    # 브라우저가 파일을 내려받습니다.
                    # An HTML tag inside a translation string fails with
                    # INVALID_TAG in the frontend, so the tag goes in the
                    # placeholder value. The target attribute stops HA from
                    # routing the click inside the app, so the browser downloads.
                    "diag": (
                        f'<a href="{self._diagnostics_link()}" target="_blank">'
                        f"config_entry-bestin.json</a>"
                    ),
                    "summary": body,
                },
            )
        return self.async_show_form(
            step_id="report",
            data_schema=vol.Schema(
                {
                    vol.Optional("description", default=""): TextSelector(
                        TextSelectorConfig(multiline=True)
                    ),
                }
            ),
        )
