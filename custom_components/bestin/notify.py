"""사용자 알림 — Persistent notifications for gateway outages.

단지 중앙 서버가 내려가면 지금까지는 HA 로그에 'Error setting up entry' 한 줄만
남았습니다. 로그를 열어보지 않는 이상 왜 모든 엔티티가 사라졌는지 알 수 없어서,
같은 내용을 HA 알림으로도 띄웁니다. 알림 ID 는 항목(entry)마다 고정이라 재시도
할 때마다 알림이 쌓이지 않고, 복구되면 자동으로 사라집니다.

Until v1.4.12 a central-server outage produced one line in the HA log and
nothing else: every entity simply went away. These helpers raise the same
information as a persistent notification. The notification id is stable per
config entry, so repeated retries update a single notification instead of
stacking, and it is dismissed automatically once the server answers again.
"""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, LOGGER


def _notification_id(entry: ConfigEntry) -> str:
    """항목별 고정 알림 ID — Stable notification id for one config entry."""
    return f"{DOMAIN}_unavailable_{entry.entry_id}"


def async_notify_unavailable(
    hass: HomeAssistant,
    entry: ConfigEntry,
    detail: str,
    *,
    retry_minutes: int | None = None,
) -> None:
    """서버 접속 실패 알림 — Tell the user the server cannot be reached."""
    if retry_minutes is None:
        retry_line = (
            "\n\n연결이 복구되면 이 알림은 자동으로 사라져요.\n"
            "This notification clears itself once the connection recovers."
        )
    else:
        retry_line = (
            f"\n\n{retry_minutes}분마다 자동으로 다시 시도해요. 연결이 복구되면 "
            "이 알림은 자동으로 사라져요.\n"
            f"Retrying automatically every {retry_minutes} minutes; this "
            "notification clears itself once the connection recovers."
        )
    persistent_notification.async_create(
        hass,
        title="BESTIN: 단지 서버 연결 실패 / Central server unreachable",
        message=(
            "iPark 스마트홈 서버에 연결할 수 없어요. 단지 서버가 점검 중이거나 "
            "다운됐다면 휴대폰 앱에도 '알림 호출에 실패했습니다' 가 떠요.\n"
            "Cannot reach the iPark Smarthome complex server. When the server "
            "itself is down the phone app fails the same way.\n\n"
            f"상세 / Detail: {detail}"
            f"{retry_line}"
        ),
        notification_id=_notification_id(entry),
    )


def _is_korean(hass: HomeAssistant) -> bool:
    """HA 언어가 한국어인지 — Whether Home Assistant is set to Korean."""
    return str(getattr(hass.config, "language", "") or "").lower().startswith("ko")


def async_notify_gateway_offline(
    hass: HomeAssistant, entry: ConfigEntry, target: str, minutes: int
) -> None:
    """RS-485 어댑터(EW11) 끊김 알림 — Tell the user the RS-485 adapter has been away for a while.

    HA 언어가 한국어면 한국어로, 그 밖에는 영어로만 보냅니다.
    Korean when Home Assistant is set to Korean, English only otherwise.
    """
    if _is_korean(hass):
        title = "BESTIN: 어댑터 연결 끊김"
        message = (
            f"BESTIN 어댑터({target})가 {minutes}분 넘게 응답하지 않아요. 엔티티는 "
            "사용할 수 없음으로 표시돼요. 어댑터(EW11)의 전원과 네트워크를 확인해 주세요. "
            "응답하면 자동으로 다시 연결돼요.\n\n"
            "연결이 복구되면 이 알림은 자동으로 사라져요."
        )
    else:
        title = "BESTIN: Adapter offline"
        message = (
            f"The BESTIN adapter at {target} has not answered for {minutes} minutes, "
            "so its entities are unavailable. Check the adapter's power and network "
            "link; the integration reconnects by itself once it answers.\n\n"
            "This notification clears itself once the connection recovers."
        )
    persistent_notification.async_create(
        hass, title=title, message=message, notification_id=_notification_id(entry)
    )


def async_notify_auth_failed(
    hass: HomeAssistant, entry: ConfigEntry, detail: str
) -> None:
    """자격 증명 거부 알림 — Tell the user their credentials were rejected."""
    persistent_notification.async_create(
        hass,
        title="BESTIN: 로그인 실패 / Login rejected",
        message=(
            "iPark 스마트홈 서버가 아이디 또는 비밀번호를 거부했어요. "
            "다시 시도해도 풀리지 않으니 설정 → 기기 및 서비스 → BESTIN 에서 "
            "다시 설정해 주세요.\n"
            "The iPark Smarthome server rejected the stored username or "
            "password. Retrying will not help. Re-add the integration under "
            "Settings → Devices & services → BESTIN.\n\n"
            f"상세 / Detail: {detail}"
        ),
        notification_id=_notification_id(entry),
    )


def async_clear_unavailable(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """알림 해제 — Dismiss the outage notification after a recovery."""
    persistent_notification.async_dismiss(hass, _notification_id(entry))
    LOGGER.debug("Dismissed outage notification for entry %s", entry.entry_id)
