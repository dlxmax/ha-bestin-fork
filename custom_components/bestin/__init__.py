"""The BESTIN component."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL, CONF_USERNAME, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import (
    DOMAIN, LOGGER, PLATFORMS, CONF_SESSION, CONF_V2_ACCOUNT_ID,
    CONF_CAR_POLL, CAR_POLL_OFF,
)
from .errors import BestinIparkAppError, IparkAppAuthError
from .hub import BestinHub
from .iparkapp_const import CONF_IPARKAPP_SITE, DEFAULT_V2_SCAN_INTERVAL
from .unite3_client import CONF_UNITE3, Unite3AuthError, Unite3Error, Unite3NeedsRegistration
from .report import (
    FAILED_GATEWAY_KEY,
    SETUP_ERRORS_KEY,
    error_text,
    gateway_snapshot,
    install_log_ring,
)
from .notify import (
    async_clear_unavailable,
    async_notify_auth_failed,
    async_notify_unavailable,
)

# 단지 서버가 죽었을 때 재시도 간격 — Minimum spacing between real login
# attempts while the complex server is unreachable. HA 자체 백오프는 최대
# 80초 남짓이라 다운된 서버를 계속 두드리게 됩니다. 실제 접속 시도는 이
# 쿨다운으로 5분에 한 번으로 묶고, 그 사이에 들어오는 HA 재시도는 네트워크를
# 건드리지 않고 곧바로 ConfigEntryNotReady 로 돌려보냅니다.
# HA's own setup backoff tops out around 80 s, which would keep hammering a
# server that is down. The cooldown pins actual login attempts to one per five
# minutes; HA retries landing inside the window return immediately without
# touching the network.
IPARKAPP_RETRY_SECONDS = 300

# entry_id → 마지막 실제 로그인 시도 시각 (monotonic).
# entry_id → monotonic timestamp of the last real login attempt. Module-level
# so it survives the config entry being torn down and set up again.
_LAST_IPARKAPP_ATTEMPT: dict[str, float] = {}


def _cleanup_stale_doorlock_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """도어락·외출 모드의 이전 플랫폼 엔티티를 레지스트리에서 제거해요.

    RS-485 도어락은 ``switch``, iPark 앱과 클라우드 1.0 은 상태 센서
    (``binary_sensor``) 예요. 2.0 은 도어락이 ``lock``, 외출 모드가
    ``alarm_control_panel`` 이라서, 예전 센서·스위치·버튼은 지워요.
    게이트웨이에 맞지 않는 쪽의 엔트리가 'unavailable' 로 남지 않게 해요.

    The RS-485 door lock is a ``switch``; the iPark app and cloud 1.0 show a
    status sensor (``binary_sensor``). On 2.0 the door lock is a ``lock`` and
    away mode an ``alarm_control_panel``, so the old sensors, switch and
    buttons go. Entries on a platform the gateway no longer uses are removed
    so they do not linger as 'unavailable' orphans.
    """
    if CONF_SESSION in entry.data and CONF_USERNAME not in entry.data:
        removed = [
            entity_id
            for domain in (
                Platform.SWITCH.value,
                Platform.BINARY_SENSOR.value,
                Platform.BUTTON.value,
            )
            for entity_id in _remove_entities_matching(hass, entry, _DOORLOCK_RE, domain)
            + _remove_entities_matching(hass, entry, _MODE_RE, domain)
        ]
    else:
        stale_domain = (
            Platform.SWITCH.value
            if CONF_IPARKAPP_SITE in entry.data or CONF_SESSION in entry.data
            else Platform.BINARY_SENSOR.value
        )
        removed = _remove_entities_matching(hass, entry, _DOORLOCK_RE, stale_domain)
    if removed:
        LOGGER.info(
            "예전 도어락·외출 모드 엔티티 %d개 제거 / "
            "Removed %d old door lock and away mode entries: %s",
            len(removed),
            len(removed),
            ", ".join(removed),
        )


def _cleanup_elevator_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """예전 엘리베이터 엔티티를 레지스트리에서 제거해요 (클라우드 2.0 만).

    v1.4.36 이후 엘리베이터 호출은 스위치가 아니라 버튼이에요. 층수·방향
    센서와 엘리베이터별 하향 호출도 뺐어요. 층수는 관리자용 스트림에만
    있었는데 2.0 계정으로도 401 이고, 호출은 엘리베이터와 상관없이 같은
    요청이에요. 'unavailable' 로 남지 않도록 지워요.

    After v1.4.36 elevator calls are buttons, not switches, and the floor and
    direction sensors and the per-car down calls are gone: the floor came
    only from the admin stream, which answers 401 even to a 2.0 account, and
    every car's call was the same request. Removed so they do not linger as
    'unavailable' orphans. RS-485 has no elevator entities.
    """
    if CONF_SESSION not in entry.data:
        return
    removed = _remove_entities_matching(
        hass, entry, _ELEVATOR_SWITCH_RE, Platform.SWITCH.value
    ) + _remove_entities_matching(hass, entry, _ELEVATOR_GONE_RE)
    if removed:
        LOGGER.info(
            "예전 엘리베이터 엔티티 %d개 제거 / Removed %d old elevator entries: %s",
            len(removed), len(removed), ", ".join(removed),
        )


def _cleanup_car_entity(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """차량 입출차를 끄면 이벤트 엔티티를 지워요 / Remove the car event when it is off.

    끈 채로 두면 'unavailable' 로 남아요. 다시 켜면 첫 읽기에서 다시 생겨요.
    Left alone it would linger as 'unavailable'. Turning it back on brings
    it back with the first read.
    """
    if (entry.options or {}).get(CONF_CAR_POLL) != CAR_POLL_OFF:
        return
    ent_reg = er.async_get(hass)
    device_ids = {
        ent.device_id
        for ent in ent_reg.entities.values()
        if ent.config_entry_id == entry.entry_id
        and ent.domain == Platform.EVENT.value
        and _CAR_RE.match(ent.unique_id or "")
        and getattr(ent, "device_id", None)
    }
    removed = _remove_entities_matching(hass, entry, _CAR_RE, Platform.EVENT.value)
    # 빈 "BESTIN Parking" 기기도 지워요. / Drop the emptied "BESTIN Parking" device too.
    dev_reg = dr.async_get(hass)
    for device_id in device_ids:
        if not er.async_entries_for_device(
            ent_reg, device_id, include_disabled_entities=True
        ):
            dev_reg.async_remove_device(device_id)
    if removed:
        LOGGER.info("Car entries are off, removed %s", ", ".join(removed))


# urlsafe-base64 hash suffix may include '_' and '-' (e.g. 'RI4_NLDU').
_HASH_SUFFIX = r"(-[A-Z0-9_-]+)?"
_DOORLOCK_RE = re.compile(r".*doorlock", re.IGNORECASE)
_MODE_RE = re.compile(r"^bestin_mode_")
_ELEVATOR_SWITCH_RE = re.compile(r"^bestin_elevator_")
_CAR_RE = re.compile(r"^bestin_car_")
_ELEVATOR_GONE_RE = re.compile(r"^bestin_elevator_1_(floor_\d+|direction_\d+|[2-4])$")
_LEGACY_HEATSOURCE_RE = re.compile(rf"^bestin_heatsource_\d+_supply{_HASH_SUFFIX}$")

# v1.4.11 — 도어락 unique_id 가 서버 응답의 unit_num 철자에 딸려 다녔습니다.
# ``bestin_doorlock_<n>_doorlock<n>`` 형태는 그 시절의 잔재이며, 현재 코드는
# 항상 ``bestin_doorlock_<n>_1`` 로 고정합니다 (iparkapp._dispatch_status).
# v1.4.11: the doorlock unique_id used to follow whichever unit_num spelling
# the server returned. ``bestin_doorlock_<n>_doorlock<n>`` is a leftover from
# that; current code pins it to ``bestin_doorlock_<n>_1``.
_LEGACY_DOORLOCK_SUBTYPE_RE = re.compile(
    rf"^bestin_doorlock_\d+_doorlock\d*{_HASH_SUFFIX}$"
)

# v1.4.11 — 'Heating supply' 센서 제거. 값의 의미가 확인된 적 없고 상수에
# 고정되어 있었습니다 (const.ENERGY_FRIENDLY_LABELS 주석 참고).
# v1.4.11: the "Heating supply" sensor is gone — an unconfirmed guess that in
# practice never moved off a constant (see const.ENERGY_FRIENDLY_LABELS).
_LEGACY_HEAT_SUPPLY_RE = re.compile(
    rf"^bestin_energy_\d+_heat_supply(_\d+)?{_HASH_SUFFIX}$"
)


def _remove_entities_matching(
    hass: HomeAssistant,
    entry: ConfigEntry,
    pattern: re.Pattern[str],
    domain: str | None = None,
) -> list[str]:
    """``unique_id`` 가 패턴과 일치하는 엔티티를 레지스트리에서 제거합니다.

    Remove this config entry's registry entries whose ``unique_id`` matches
    ``pattern`` (optionally restricted to one platform domain). Returns the
    removed entity_ids so callers can log something specific.
    """
    registry = er.async_get(hass)
    removed: list[str] = []
    for entity_id, ent in list(registry.entities.items()):
        if ent.config_entry_id != entry.entry_id:
            continue
        if domain is not None and ent.domain != domain:
            continue
        if not pattern.match(ent.unique_id or ""):
            continue
        registry.async_remove(entity_id)
        removed.append(entity_id)
    return removed


def _get_device(
    hass: HomeAssistant, entry: ConfigEntry, identifier: tuple[str, str]
) -> dr.DeviceEntry | None:
    """이 설정 항목이 가진 디바이스를 식별자로 찾습니다.

    Look up this entry's device by identifier. HA deprecated
    ``async_get_device`` (identifiers are only unique per config entry now) in
    favour of ``async_get_device_by_identifier``; older HA only has the former.
    """
    dev_reg = dr.async_get(hass)
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        return dev_reg.async_get_device_by_identifier(identifier, entry.entry_id)
    return dev_reg.async_get_device(identifiers={identifier})


def _remove_device_if_empty(
    hass: HomeAssistant, entry: ConfigEntry, identifier: tuple[str, str]
) -> bool:
    """엔티티가 하나도 남지 않은 디바이스 항목을 제거합니다.

    Drop a device registry entry once nothing references it any more. HA does
    not garbage-collect devices that still belong to a live config entry, so an
    emptied device would otherwise sit on the integration page forever showing
    no entities.
    """
    dev_reg = dr.async_get(hass)
    device = _get_device(hass, entry, identifier)
    if device is None:
        return False
    ent_reg = er.async_get(hass)
    if er.async_entries_for_device(ent_reg, device.id, include_disabled_entities=True):
        return False
    dev_reg.async_remove_device(device.id)
    return True


def _cleanup_legacy_doorlock_subtype(
    hass: HomeAssistant, entry: ConfigEntry, hub: BestinHub, hub_device_id: str
) -> None:
    """v1.4.11 마이그레이션: 유령 'BESTIN Door Lock' 디바이스를 제거합니다.

    도어락 상태는 허브 디바이스의 ``binary_sensor.*_door_lock`` 이 이미 정상
    보고하고 있습니다. 그 옆에 있던 별도 'BESTIN Door Lock' 디바이스는 예전
    unique_id 규칙에서 만들어진 뒤 다시 채워지지 않아, 'unavailable' 엔티티
    하나만 담은 채 남아 있었습니다.

    v1.4.11 migration: remove the ghost "BESTIN Door Lock" device. The working
    doorlock state lives on the hub device as ``binary_sensor.*_door_lock``;
    the separate device group was minted under an older unique_id rule, never
    repopulated, and has been sitting there holding a single permanently
    'unavailable' entity.

    v1.4.36 이후의 2.0 'Lock door' 버튼도 처음엔 같은 식별자의 별도
    디바이스에 붙었어요. 이제 허브에 붙으니, 남아 있는 엔티티를 허브로
    옮긴 뒤 빈 디바이스를 지워요. 옮기지 않고 지우면 이름 변경 같은 사용자
    설정이 함께 사라져요.

    The 2.0 "Lock door" button added after v1.4.36 first landed on a separate
    device with that same identifier. It belongs to the hub now, so any
    entities still there move to the hub before the empty device is removed;
    removing it first would drop the user's renames and settings with it.
    """
    legacy = _get_device(hass, entry, (DOMAIN, f"{hub.wp_version}_Doorlock"))
    if legacy is not None and legacy.id != hub_device_id:
        ent_reg = er.async_get(hass)
        for ent in er.async_entries_for_device(
            ent_reg, legacy.id, include_disabled_entities=True
        ):
            if not _LEGACY_DOORLOCK_SUBTYPE_RE.match(ent.unique_id or ""):
                ent_reg.async_update_entity(ent.entity_id, device_id=hub_device_id)
    removed = _remove_entities_matching(
        hass, entry, _LEGACY_DOORLOCK_SUBTYPE_RE, Platform.BINARY_SENSOR.value
    )
    # 'doorlock:doorlock' → device.py 의 formatted_name() 이 만들던 식별자.
    # The device identifier device.py's formatted_name() produced for the
    # 'doorlock:doorlock' sub-type.
    device_gone = _remove_device_if_empty(
        hass, entry, (DOMAIN, f"{hub.wp_version}_Doorlock")
    )
    if removed or device_gone:
        LOGGER.info(
            "v1.4.11 마이그레이션: 유령 도어락 엔티티 %d개 / 디바이스 %s 제거 / "
            "Removed %d orphaned doorlock entities%s.",
            len(removed),
            "제거됨" if device_gone else "없음",
            len(removed),
            " and the empty 'BESTIN Door Lock' device" if device_gone else "",
        )


def _cleanup_heat_supply_sensors(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """v1.4.11 마이그레이션: 'Heating supply' 센서를 제거합니다.

    v1.4.11 migration: drop the "Heating supply" sensor. It was a guess at what
    the wallpad reports beyond its controllable rooms and never moved off a
    constant value, so it is no longer created.
    """
    removed = _remove_entities_matching(
        hass, entry, _LEGACY_HEAT_SUPPLY_RE, Platform.SENSOR.value
    )
    if removed:
        LOGGER.info(
            "v1.4.11 마이그레이션: 'Heating supply' 센서 %d개 제거 / "
            "Removed %d 'Heating supply' sensor(s) — the reading was an "
            "unconfirmed guess pinned to a constant value.",
            len(removed),
            len(removed),
        )


def _merge_main_device_into_hub(
    hass: HomeAssistant, entry: ConfigEntry, hub: BestinHub, hub_device_id: str
) -> None:
    """v1.4.11 마이그레이션: 중복된 'BESTIN' 디바이스를 허브로 합칩니다.

    v1.4.10 까지 MAIN_DEVICES 엔티티(도어락 / 외출 모드 / 환기)는 허브와 이름이
    같은 별도 디바이스에 붙었습니다. 그래서 통합 페이지에 'BESTIN' 이 두 개
    보였고, 그중 허브 쪽은 엔티티 없이 자식 디바이스 링크만 나열했습니다.
    엔티티를 허브 디바이스로 옮긴 뒤 빈 껍데기를 지웁니다. 디바이스를 먼저
    지우면 딸린 엔티티 레지스트리 항목까지 함께 사라져 사용자의 이름 변경 /
    영역 지정 / 비활성화 설정을 잃게 되므로, 순서가 중요합니다.

    v1.4.11 migration: fold the duplicate "BESTIN" device into the hub device.
    Through v1.4.10 the MAIN_DEVICES entities (doorlock / away mode /
    ventilation) attached to a device entry that shared the hub's name, so the
    integration page listed "BESTIN" twice — and the hub copy held no entities,
    rendering as nothing but links to its children. Reassign the entities
    first, then delete the emptied entry: removing the device first would take
    its entity registry entries with it, losing user renames, area assignments
    and enable/disable state.
    """
    dev_reg = dr.async_get(hass)
    legacy = _get_device(hass, entry, (DOMAIN, f"{hub.wp_version}_{hub.model}"))
    if legacy is None or legacy.id == hub_device_id:
        return

    ent_reg = er.async_get(hass)
    moved = 0
    for ent in er.async_entries_for_device(
        ent_reg, legacy.id, include_disabled_entities=True
    ):
        ent_reg.async_update_entity(ent.entity_id, device_id=hub_device_id)
        moved += 1

    # 사용자가 지정한 영역 / 이름은 살아남는 쪽으로 옮깁니다 (허브 쪽에 이미
    # 값이 있으면 건드리지 않습니다).
    # Carry the user's area/name over to the surviving entry, without
    # overwriting anything already set on the hub device.
    hub_device = dev_reg.async_get(hub_device_id)
    updates: dict[str, str] = {}
    if legacy.area_id and hub_device is not None and not hub_device.area_id:
        updates["area_id"] = legacy.area_id
    if legacy.name_by_user and hub_device is not None and not hub_device.name_by_user:
        updates["name_by_user"] = legacy.name_by_user
    if updates:
        dev_reg.async_update_device(hub_device_id, **updates)

    dev_reg.async_remove_device(legacy.id)
    LOGGER.info(
        "v1.4.11 마이그레이션: 중복 'BESTIN' 디바이스 통합 (엔티티 %d개 이동) / "
        "Merged the duplicate 'BESTIN' device into the hub device "
        "(%d entities moved).",
        moved,
        moved,
    )


def _cleanup_legacy_heatsource_sensors(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """v1.4.3 마이그레이션: heatsource 센서가 BESTIN Energy 로 이동했습니다.

    1.4.2 까지 ``BESTIN Heat Sensor`` 디바이스 그룹에 노출되던
    ``bestin_heatsource_<n>_supply-<hash>`` 엔티티는 1.4.3 부터 BESTIN Energy
    그룹의 ``bestin_energy_1_heat_supply*`` 로 이동했습니다. 자동 rename 대신
    레지스트리에서 제거하고, 다음 폴링에서 새 unique_id 로 다시 등록되도록
    합니다 (v1.4.2 의 도어락 정리와 동일한 트레이드오프).

    v1.4.3 migration: the orphan "BESTIN Heat Sensor" device group was folded
    into BESTIN Energy as "Heating supply". Drop the legacy
    ``bestin_heatsource_<n>_supply-*`` entries; new
    ``bestin_energy_1_heat_supply*`` entities appear on the next poll. Same
    trade-off the v1.4.2 doorlock cleanup made.
    """
    registry = er.async_get(hass)
    removed = 0
    for entity_id, ent in list(registry.entities.items()):
        if ent.config_entry_id != entry.entry_id:
            continue
        if not _LEGACY_HEATSOURCE_RE.match(ent.unique_id or ""):
            continue
        registry.async_remove(entity_id)
        removed += 1
    if removed:
        LOGGER.info(
            "v1.4.3 마이그레이션: 오래된 heatsource 센서 %d개 제거 / "
            "Removed %d legacy heatsource sensor entries (folded into BESTIN Energy).",
            removed,
            removed,
        )


async def _async_setup_iparkapp(
    hass: HomeAssistant, entry: ConfigEntry, hub: BestinHub
) -> None:
    """iParkApp 게이트웨이 설정 — Start the iParkApp gateway, or arrange a retry.

    단지 중앙 서버는 종종 통째로 내려갑니다 (그럴 때 휴대폰 앱도 '알림 호출에
    실패했습니다' 를 띄웁니다). v1.4.12 까지는 이 경우 HA 가 'Error setting up
    entry' 한 줄만 남기고 끝났습니다. 이제는:

      1. 5분 간격으로 자동 재시도하고 (``IPARKAPP_RETRY_SECONDS``),
      2. 무슨 일이 벌어졌는지 HA 알림으로 알리며,
      3. 복구되면 알림이 스스로 사라집니다.

    The complex server goes down as a whole from time to time — when it does,
    the phone app fails too. Through v1.4.12 that produced a bare "Error
    setting up entry" and nothing else. Now the entry retries on a five-minute
    cadence, says what happened through a persistent notification, and clears
    the notification once the server answers again.
    """
    entry_id = entry.entry_id
    now = hass.loop.time()
    last_attempt = _LAST_IPARKAPP_ATTEMPT.get(entry_id)
    if last_attempt is not None:
        wait = IPARKAPP_RETRY_SECONDS - (now - last_attempt)
        if wait > 0:
            # HA 의 짧은 백오프로 불려온 재시도입니다. 서버를 다시 두드리지
            # 않고 그대로 돌려보냅니다.
            # An HA backoff retry inside our cooldown: hand it straight back
            # without another request to a server we know is down.
            hass.data[DOMAIN].pop(entry_id, None)
            raise ConfigEntryNotReady(
                f"iParkApp server unreachable; next attempt in {wait:.0f}s."
            )

    _LAST_IPARKAPP_ATTEMPT[entry_id] = now
    try:
        await hub.async_initialize_iparkapp()
    except IparkAppAuthError as ex:
        # 자격 증명 거부는 재시도로 풀리지 않습니다. 그래도 항목을 죽이지
        # 않고 같은 5분 주기를 유지합니다 — 서버가 장애 중에 로그인 실패로
        # 응답하는 경우가 있어, 재설정을 강요하면 멀쩡한 설정을 지우게 됩니다.
        # 대신 알림으로 무엇을 해야 하는지 명확히 알립니다.
        # A rejected credential will not fix itself, but the entry keeps the
        # same five-minute cadence rather than demanding reconfiguration: the
        # server has been seen answering "login failed" mid-outage, and
        # forcing a re-setup then would throw away a working configuration.
        # The notification says plainly what to do if it really is the
        # password.
        _remember_failed_gateway(hass, entry_id, hub)
        await hub.async_close()
        hass.data[DOMAIN].pop(entry_id, None)
        async_notify_auth_failed(hass, entry, str(ex))
        raise ConfigEntryNotReady(f"iParkApp login rejected: {ex}") from ex
    except BestinIparkAppError as ex:
        _remember_failed_gateway(hass, entry_id, hub)
        await hub.async_close()
        hass.data[DOMAIN].pop(entry_id, None)
        async_notify_unavailable(
            hass,
            entry,
            str(ex),
            retry_minutes=IPARKAPP_RETRY_SECONDS // 60,
        )
        raise ConfigEntryNotReady(f"iParkApp server unreachable: {ex}") from ex

    _LAST_IPARKAPP_ATTEMPT.pop(entry_id, None)
    async_clear_unavailable(hass, entry)


async def _async_setup_unite3(
    hass: HomeAssistant, entry: ConfigEntry, hub: BestinHub
) -> None:
    """베스틴 3.0 시작 / Start BESTIN 3.0.

    로그인 거절과 사라진 기기 등록은 다시 해도 풀리지 않아서 멈춰요. 계속
    다시 하면 계정이 잠길 수 있어요. 서버 문제는 HA 가 다시 시도해요.
    A refused login or a removed registration won't fix itself, so
    setup stops; retrying could lock the account. Server trouble is retried
    by HA.
    """
    try:
        await hub.async_initialize_unite3()
    except (Unite3AuthError, Unite3NeedsRegistration) as ex:
        _remember_failed_gateway(hass, entry.entry_id, hub)
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if isinstance(ex, Unite3AuthError):
            # HA 가 새 비밀번호를 물어요 (config_flow reauth).
            # HA asks for the new password (config_flow reauth).
            raise ConfigEntryAuthFailed(
                f"BESTIN 3.0: the login was refused; enter the new ID and password ({ex})"
            ) from ex
        raise ConfigEntryError(
            "BESTIN 3.0: the HA registration is gone; remove this entry "
            f"and add it again ({ex})"
        ) from ex
    except Unite3Error as ex:
        _remember_failed_gateway(hass, entry.entry_id, hub)
        hass.data[DOMAIN].pop(entry.entry_id, None)
        raise ConfigEntryNotReady(f"BESTIN 3.0 server: {ex}") from ex


def _register_hub_device(hass: HomeAssistant, entry: ConfigEntry, hub: BestinHub) -> None:
    """허브 디바이스를 등록하고 v1.4.11 정리 작업을 실행합니다.

    ``hub.wp_version`` 을 읽으므로 RS-485 에서는 게이트웨이 모드가 정해진 뒤에
    호출해야 합니다. v1.4.4 ~ v1.4.21 은 그 전에 읽어서, 모드가 아직 저장되지
    않은 새 RS-485 설치는 'NoneType is not subscriptable' 로 설정에 실패했습니다.

    Reads ``hub.wp_version``, so on RS-485 this must run after the gateway mode
    is known. v1.4.4 through v1.4.21 read it earlier, and a new RS-485 install
    (no saved mode yet) failed setup with "NoneType is not subscriptable".
    """
    # 세대에 하나뿐인 장치(도어락 / 외출 모드 / 환기)는 이 허브 디바이스에
    # 직접 붙어요. device.py 를 보세요.
    # The one-per-home devices (doorlock / away mode / ventilation) live
    # directly on this hub device. See device.py.
    device_registry = dr.async_get(hass)
    hub_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, str(hub.hub_id))},
        manufacturer="HDC Labs Co., Ltd.",
        model=hub.wp_version,
        name=hub.name,
        sw_version=hub.sw_version,
    )
    # 예전에는 모든 디바이스를 허브에 연결해서 기기 화면마다 "BESTIN을 통해
    # 연결됨"이 보였어요. 등록부에 남은 연결은 직접 지워야 사라져요.
    # Every device used to be linked to the hub, so each device page said
    # "Connected via BESTIN". A link saved in the registry stays until cleared.
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        if device.via_device_id == hub_device.id:
            device_registry.async_update_device(device.id, via_device_id=None)

    # 허브 디바이스가 존재해야 실행할 수 있는 v1.4.11 정리 작업들.
    # v1.4.11 cleanups — these need the hub device to exist first.
    _merge_main_device_into_hub(hass, entry, hub, hub_device.id)
    _cleanup_legacy_doorlock_subtype(hass, entry, hub, hub_device.id)
    _cleanup_heat_supply_sensors(hass, entry)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """예전 기본 스캔 간격을 한 번만 바꿔요 / Move the old default interval, once.

    스마트홈 2.0 의 기본값은 30분이었고, 옵션을 저장하면 그 값이 함께 저장됐어요.
    저장된 30분만 지금 기본값으로 바꾸고, 직접 고른 다른 값은 그대로 둬요.
    Smart Home 2.0 used to default to 30 minutes, and saving the options stored
    that. Only a stored 30 moves to today's default; any other value was chosen.
    """
    if entry.version == 1 and entry.minor_version < 2:
        options = dict(entry.options)
        is_v2 = CONF_SESSION in entry.data and CONF_USERNAME not in entry.data
        if is_v2 and options.get(CONF_SCAN_INTERVAL) == 30:
            options[CONF_SCAN_INTERVAL] = DEFAULT_V2_SCAN_INTERVAL
            LOGGER.info(
                "Smart Home 2.0 scan interval changed from 30 to %s minutes",
                DEFAULT_V2_SCAN_INTERVAL,
            )
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the BESTIN integration.

    v1.4.23: 마지막 설정 실패 이유를 남겨, 항목이 로드되지 않았어도 진단과
    문제 신고에서 보이게 합니다.
    v1.4.23: remembers why the last setup failed, so diagnostics and the
    problem report can show it even when the entry is not loaded.
    """
    install_log_ring(LOGGER)
    errors: dict[str, str] = hass.data.setdefault(SETUP_ERRORS_KEY, {})
    try:
        result = await _async_setup_entry(hass, entry)
    except Exception as ex:
        if isinstance(ex, ConfigEntryNotReady) and ex.__cause__ is None and entry.entry_id in errors:
            # iPark 대기 중 재시도 ('next attempt in Ns') 는 원인이 없는
            # NotReady 입니다. 앞서 남긴 진짜 원인을 덮어쓰지 않습니다.
            # An iPark cooldown retry ("next attempt in Ns") is a NotReady
            # with no cause; keep the real reason recorded before it.
            raise
        cause = ex.__cause__ if isinstance(ex, ConfigEntryNotReady) and ex.__cause__ else ex
        errors[entry.entry_id] = (
            f"{datetime.now().isoformat(timespec='seconds')} {error_text(cause)}"
        )
        raise
    errors.pop(entry.entry_id, None)
    hass.data.get(FAILED_GATEWAY_KEY, {}).pop(entry.entry_id, None)
    return result


def _remember_failed_gateway(hass: HomeAssistant, entry_id: str, hub: BestinHub) -> None:
    """설정 실패로 허브를 버리기 전에 상태를 남깁니다.

    로그인 응답이나 요청 기록처럼 문제 신고에 가장 필요한 정보가 바로 이
    허브에 있습니다. 가리기는 진단을 만들 때 합니다.
    Save the hub's gateway state before setup failure throws the hub away:
    the login reply and request log a report needs most live on it.
    Scrubbing happens when diagnostics are built.
    """
    snapshot = gateway_snapshot(hub)
    if snapshot:
        snapshot["from_failed_setup"] = True
        snapshot["saved_at"] = datetime.now().isoformat(timespec="seconds")
        hass.data.setdefault(FAILED_GATEWAY_KEY, {})[entry_id] = snapshot


async def _log_startup(hass: HomeAssistant, entry: ConfigEntry, hub: BestinHub) -> None:
    """버전과 연결 방식을 한 줄로 남겨요 / Log the version and connection type.

    로그 일부만 붙여 넣어도 무엇을 쓰는지 알 수 있게요. 단지 서버 주소는
    공개 이슈에 붙여 넣으니 남기지 않아요.
    So even a partial log paste says what is in use. The complex server
    address is left out, since logs get pasted into public issues.
    """
    try:
        from homeassistant.loader import async_get_integration

        version = (await async_get_integration(hass, DOMAIN)).version
    except Exception:  # noqa: BLE001 - only for the log line
        version = None
    if CONF_IPARKAPP_SITE in entry.data:
        method = "iPark Smarthome App (old)"
    elif CONF_UNITE3 in entry.data:
        vendor = str(entry.data[CONF_UNITE3].get("vendor"))
        method = f"BESTIN 3.0 {'phone' if vendor.endswith('_phone') else 'tablet'} ({vendor})"
    elif CONF_SESSION not in entry.data:
        method = "local RS-485"
    else:
        method = f"IPARK {hub.cntr_version}"
        if "2.0" in str(hub.cntr_version):
            method += ", ID login" if CONF_V2_ACCOUNT_ID in entry.data else ", UUID"
    LOGGER.info(f"Starting BESTIN {version or '?'}: {method}")


async def _async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the BESTIN integration."""
    _cleanup_stale_doorlock_entities(hass, entry)
    _cleanup_legacy_heatsource_sensors(hass, entry)
    _cleanup_elevator_entities(hass, entry)
    _cleanup_car_entity(hass, entry)
    hub = BestinHub(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = hub
    await _log_startup(hass, entry, hub)

    # iPark 스마트홈 앱 — new gateway type takes precedence when its key is present.
    if CONF_IPARKAPP_SITE in entry.data:
        _register_hub_device(hass, entry, hub)
        await _async_setup_iparkapp(hass, entry, hub)
    elif CONF_UNITE3 in entry.data:
        _register_hub_device(hass, entry, hub)
        await _async_setup_unite3(hass, entry, hub)
    elif CONF_SESSION not in entry.data:
        try:
            connected = await asyncio.wait_for(hub.connect(), timeout=5)
        except asyncio.TimeoutError as ex:
            _remember_failed_gateway(hass, entry.entry_id, hub)
            await hub.async_close()
            hass.data[DOMAIN].pop(entry.entry_id)
            raise ConfigEntryNotReady(f"Connection to {hub.hub_id} timed out.") from ex
        if not connected:
            _remember_failed_gateway(hass, entry.entry_id, hub)
            await hub.async_close()
            hass.data[DOMAIN].pop(entry.entry_id)
            raise ConfigEntryNotReady(f"Could not connect to {hub.hub_id}.")

        try:
            await hub.async_initialize_serial()
        except OSError as ex:
            # 게이트웨이 확인 중에 연결이 끊겼습니다. 나중에 다시 시도합니다.
            # The connection dropped while detecting the gateway; retry later.
            _remember_failed_gateway(hass, entry.entry_id, hub)
            await hub.async_close()
            hass.data[DOMAIN].pop(entry.entry_id)
            raise ConfigEntryNotReady(f"Connection to {hub.hub_id} dropped: {ex!r}") from ex
        _register_hub_device(hass, entry, hub)
    else:
        _register_hub_device(hass, entry, hub)
        await hub.async_initialize_center()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, hub.shutdown)
    )
    # 바뀐 게 옵션일 때만 다시 불러와요 (세션 갱신은 data 만 바꿔요).
    # Reload only when the options change; a session refresh changes data only.
    hub.loaded_options = dict(entry.options)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, config_entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """UI 에서 디바이스를 직접 삭제할 수 있도록 허용합니다.

    월패드에서 사라진 장치나 예전 버전이 남긴 디바이스 항목을, 통합을 다시
    설정하지 않고도 사용자가 삭제할 수 있게 합니다. 아직 살아 있는 장치라면
    다음 폴링에서 다시 나타납니다.

    Let users delete a device from the UI. Without this hook HA greys the
    delete button out, so stale entries left by older versions (or hardware
    that is genuinely gone) can only be cleared by removing and re-adding the
    whole integration. Anything still reported by the wallpad simply comes
    back on the next poll.
    """
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """옵션이 바뀌면 다시 불러와요 / Reload when the options change.

    토큰 갱신은 entry.data 만 바꾸고, 그때 다시 불러오면 듀티 사이클과
    읽기 상태가 모두 처음부터 시작해요.
    A token refresh changes entry.data only; reloading then would restart
    every duty cycle and reset the read state.
    """
    hub = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if hub is not None and getattr(hub, "loaded_options", None) == dict(entry.options):
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the BESTIN integration."""
    if unload_ok := await hass.config_entries.async_unload_platforms(
        entry, PLATFORMS
    ):
        hub: BestinHub = hass.data[DOMAIN].pop(entry.entry_id)
        await hub.async_close()

    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """항목을 지우면 저장한 차량 기록 id 도 지워요.
    Removing the entry also removes its saved car record id."""
    from homeassistant.helpers.storage import Store

    try:
        await Store(hass, 1, f"{DOMAIN}.cars.{entry.entry_id}").async_remove()
    except Exception:  # noqa: BLE001
        pass
