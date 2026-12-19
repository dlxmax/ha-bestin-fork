"""Climate platform for BESTIN"""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN, ClimateEntity
from homeassistant.components.climate.const import (
    ATTR_HVAC_MODE,
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    ATTR_PRESET_MODE,
    SERVICE_SET_TEMPERATURE,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    STATE_ON,
    STATE_OFF,
    ATTR_TEMPERATURE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import (
    ExtraStoredData,
    RestoredExtraData,
    RestoreEntity,
)

from .const import CONF_VERSION, LOGGER, NEW_CLIMATE
from .aircon import BestinAircon
from .device import BestinDevice
from .hub import BestinHub
from .duty_cycle import PRESET_DUTY_CYCLE, PRESET_NONE, TARGET_STEP_C
from .iparkapp_const import SMART_HOME_APP


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup climate platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[CLIMATE_DOMAIN] = set()

    @callback
    def async_add_climate(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(CLIMATE_DOMAIN)

        # 베스틴 3.0 의 시스템 에어컨은 따로예요. / The 3.0 system AC has its own entity.
        entities = [
            (BestinAircon if device.info.device_type == "sysaircon" else BestinClimate)(device, hub)
            for device in devices 
            if device.unique_id not in hub.entity_groups[CLIMATE_DOMAIN]
        ]

        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_CLIMATE), async_add_climate
        )
    )
    async_add_climate()


class BestinClimate(BestinDevice, RestoreEntity, ClimateEntity):
    """Defined the Climate.

    ``RestoreEntity`` 는 슬로우 듀티 사이클 프리셋을 HA 재시작 후 되살리기
    위한 것입니다 (v1.4.11). 컨트롤러 상태는 메모리에만 있으므로, 복원이
    없으면 재시작할 때마다 모든 객실이 조용히 'none' 으로 떨어져 사용자가
    설정해 둔 난방 스케줄이 사라집니다.

    ``RestoreEntity`` is what brings the slow duty-cycle preset back after a
    restart (v1.4.11). The controller keeps its state in memory only, so
    without this every restart silently dropped every room to 'none' — the
    user's heating profile just disappeared, with nothing in the UI to say so.
    """

    TYPE = CLIMATE_DOMAIN

    # icons.json 의 climate.thermostat.state_attributes.preset_mode 에 매핑.
    # Maps preset_mode dropdown options to mdi icons (vacation→airplane,
    # frost→snowflake, etc.) via icons.json.
    _attr_translation_key = "thermostat"
    # HA 2026.11 부터는 단위와 온도를 native_ 이름으로 읽습니다. 옛 이름은
    # 2027.11 에 없어지므로, 새 이름이 없는 옛 HA 에서만 옛 이름을 씁니다.
    # HA 2026.11 reads the unit and temperatures under native_ names; the old
    # names go away in 2027.11, so they are set only on older HA.
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    if not hasattr(ClimateEntity, "native_temperature_unit"):
        _attr_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, device, hub: BestinHub):
        """Initialize the climate."""
        super().__init__(device, hub)
        # preset_modes 가 device state 에 있으면 PRESET_MODE 기능을 광고합니다.
        # If preset_modes is exposed in the device state, advertise the
        # PRESET_MODE feature so HA shows the standard preset dropdown.
        feats = (
            ClimateEntityFeature.TARGET_TEMPERATURE |
            ClimateEntityFeature.TURN_ON |
            ClimateEntityFeature.TURN_OFF
        )
        if isinstance(self._device_info.state, dict) and self._device_info.state.get(
            "preset_modes"
        ):
            feats |= ClimateEntityFeature.PRESET_MODE
        self._supported_features = feats
        self._hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
        self._version_exists = getattr(hub.api, CONF_VERSION, False)

    async def async_added_to_hass(self) -> None:
        """등록 시 마지막 상태를 복원합니다 — Restore last state on add."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            extra = await self.async_get_last_extra_data()
            data = extra.as_dict() if extra else None
            self.async_restore_last_state(last_state, _pulse_at(data))
            controller = getattr(self.hub.api, "duty_cycle", None)
            restore_extras = getattr(controller, "restore_extras", None)
            if data and callable(restore_extras):
                restore_extras(
                    self._device_info.room,
                    data.get("duty_cycle_trim"),
                    _pulse_at(data, "duty_cycle_boost_until"),
                )

    @property
    def extra_restore_state_data(self) -> ExtraStoredData | None:
        """마지막 펄스 시각을 저장해요 / Save when the last pulse opened, so a
        restart carries on its rest instead of opening another pulse."""
        controller = getattr(self.hub.api, "duty_cycle", None)
        get_room = getattr(controller, "get_room", None)
        st = get_room(self._device_info.room) if callable(get_room) else None
        if st is None:
            return None
        data: dict = {}
        at = getattr(st, "pulse_at", None)
        if isinstance(at, datetime):
            data["duty_cycle_pulse_at"] = at.astimezone().isoformat()
        # 정상 상태 보정과 부스트도 재시작 뒤에 이어 가요.
        # The steady-state trim and a running boost carry on after a restart.
        trim = getattr(st, "trim_c", 0.0)
        if isinstance(trim, (int, float)) and trim:
            data["duty_cycle_trim"] = round(float(trim), 4)
        until = getattr(st, "boost_until", None)
        if isinstance(until, datetime):
            data["duty_cycle_boost_until"] = until.astimezone().isoformat()
        return RestoredExtraData(data) if data else None

    @callback
    def async_restore_last_state(
        self, last_state: State, pulse_at: datetime | None = None
    ) -> None:
        """듀티 사이클 프리셋 / setpoint 복원 — Re-arm the duty cycle.

        HA 는 마지막 상태를 최대 7일간 보관하므로, 재시작뿐 아니라 짧은 정전
        후에도 복원됩니다. 복원 대상은 두 가지 뿐입니다:

          - ``preset_mode`` — 사용자가 고른 프로파일. 이것이 핵심입니다.
          - ``temperature`` — 사용자가 프리셋 표준값 대신 직접 지정한 온도.
            듀티 사이클 활성 시 이 값이 곧 컨트롤러의 ``user_setpoint`` 입니다
            (iparkapp._dispatch_status 참고).

        마지막 펄스 시각을 따로 저장해 두어, 재시작할 때마다 새로운 펄스를
        열지 않고 펄스와 휴지를 이어 나가요. 나머지 정보(현재 온도, 듀티 %)는
        다음 폴링과 첫 번째 tick이 30초 안에 다시 계산해요.

        HA keeps last states for up to 7 days, so this survives brief outages
        as well as ordinary restarts. Only two things are worth restoring:

          - ``preset_mode`` — the profile the user chose. This is the one that
            matters.
          - ``temperature`` — a setpoint the user picked instead of the
            preset's canonical value. While duty cycling, this *is* the
            controller's ``user_setpoint`` (see iparkapp._dispatch_status).

        The last pulse's start time, saved as extra restore data, lets the
        room carry on its pulse and rest instead of opening a new pulse on
        every restart. Everything else (measured temperature, duty %) is
        recomputed from the next poll and first tick within 30 s.
        """
        # 듀티 사이클은 모든 방식에 있어요 (2.0 은 방별 온도조절기만).
        # Duty cycling exists on every gateway (2.0: per-room
        # thermostats only); without one there is nothing to restore.
        restore = getattr(self.hub.api, "restore_duty_cycle_state", None)
        if not callable(restore):
            return

        preset = last_state.attributes.get(ATTR_PRESET_MODE)
        if not preset:
            return

        # 저장된 setpoint 는 사용자 데이터입니다 — 범위를 벗어나거나 숫자가
        # 아니면 무시하고 프리셋 표준값을 쓰게 둡니다.
        # The stored setpoint is user data: ignore anything non-numeric or out
        # of range and let the preset's canonical value stand.
        setpoint: float | None = None
        raw_setpoint = last_state.attributes.get(ATTR_TEMPERATURE)
        if isinstance(raw_setpoint, (int, float)) and not isinstance(
            raw_setpoint, bool
        ):
            if self.min_temp <= raw_setpoint <= self.max_temp:
                setpoint = float(raw_setpoint)
            else:
                LOGGER.warning(
                    "복원된 setpoint %.1f°C 가 범위(%d–%d)를 벗어나 무시합니다 — "
                    "restored setpoint for %s is out of range; using the "
                    "preset's canonical value instead",
                    raw_setpoint, self.min_temp, self.max_temp, self.entity_id,
                )

        # 꺼져 있던 방은 프리셋을 기억한 채 쉬도록 난방 중이었는지 넘겨요.
        # Pass whether it was heating: a room that was off keeps its preset,
        # paused.
        heating = last_state.state == HVACMode.HEAT
        if restore(self._device_info.room, preset, setpoint, heating, pulse_at=pulse_at):
            LOGGER.info(
                "%s: 재시작 전 프리셋 '%s' 복원 — restored preset '%s' from "
                "before the restart",
                self.entity_id, preset, preset,
            )

    @property
    def supported_features(self) -> ClimateEntityFeature:
        """Return the list of supported features."""
        return self._supported_features

    @property
    def hvac_mode(self) -> HVACMode:
        """Return hvac operation ie. heat, cool mode.

        Need to be one of HVAC_MODE_*.

        듀티 사이클 프리셋이 도는 동안은 쉬는 중에도 난방이에요. 밸브가 지금
        열렸는지는 hvac_action 이 알려 줘요.
        While a duty-cycle preset runs, the mode is heat even during rests;
        hvac_action tells whether the valve is open right now.
        """
        if self._duty_cycling():
            return HVACMode.HEAT
        return self._device_info.state[ATTR_HVAC_MODE]

    def _duty_cycling(self) -> bool:
        """듀티 사이클이 도는 방 / A room the duty cycle drives.

        쉬지 않는 프리셋이에요. 쉬거나 'none' 이면 게이트웨이가
        duty_cycle_ 키를 지워요.
        A preset that isn't paused. The gateways drop the duty_cycle_ keys
        when the room is paused or on 'none'.
        """
        state = self._device_info.state
        return isinstance(state, dict) and state.get("duty_cycle_pct") is not None

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the list of available hvac operation modes."""
        return self._hvac_modes

    # TURN_ON / TURN_OFF 를 지원한다고 알리면서 아무것도 하지 않았습니다.
    # 난방 켜기와 끄기로 보냅니다 (laz- 의 포크).
    # These were advertised via TURN_ON / TURN_OFF but did nothing; they now
    # set heat or off (from laz-'s fork).
    async def async_turn_on(self) -> None:
        """Turn the entity on."""
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        """Turn the entity off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_hvac_mode(self, hvac_mode: str) -> None:
        """Set new target hvac mode."""
        if hvac_mode not in self.hvac_modes:
            raise ValueError(f"Unsupported HVAC mode {hvac_mode}")
        
        if self._version_exists:
            state = STATE_ON if hvac_mode == HVACMode.HEAT else STATE_OFF
            temp_payload = "{}/{}".format(state, self.native_target_temperature)
            await self.enqueue_command(room=temp_payload)
        else:
            await self.enqueue_command(mode=hvac_mode == HVACMode.HEAT)

    @property
    def preset_mode(self) -> str | None:
        """Return the current preset mode (e.g., comfort, eco, sleep)."""
        if isinstance(self._device_info.state, dict):
            return self._device_info.state.get("preset_mode")
        return None

    @property
    def preset_modes(self) -> list[str] | None:
        """Return the list of available preset modes (or None if unsupported)."""
        if isinstance(self._device_info.state, dict):
            return self._device_info.state.get("preset_modes")
        return None

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new target preset mode (forwarded to the gateway)."""
        await self.enqueue_command(preset_mode=preset_mode)

    @property
    def hvac_action(self):
        """Return the current action.

        로컬 RS-485 는 월패드가 알려 줘요. 듀티 사이클 프리셋이 도는 방은
        펄스 중이면 난방 중, 쉬는 중이면 대기예요. 그 밖에는 None.
        Local RS-485 reports it from the wallpad. A room running a duty-cycle
        preset is heating during a pulse and idle during a rest. Otherwise None.
        """
        if self._duty_cycling():
            phase = self._device_info.state.get("duty_cycle_phase")
            return HVACAction.HEATING if phase == "on" else HVACAction.IDLE
        return self._device_info.state.get(ATTR_HVAC_ACTION)

    @property
    def extra_state_attributes(self) -> dict:
        """Surface duty-cycle controller telemetry alongside device attrs.

        iparkapp 게이트웨이에서 슬로우 듀티 사이클이 활성화된 객실은 컨트롤러의
        결정 상태 (``duty_cycle_pct`` / ``duty_cycle_phase`` /
        ``duty_cycle_valve_open_s`` / ``duty_cycle_rest_s``) 를 climate 엔티티
        속성으로 노출합니다.
        프리셋이 'none' 이거나 다른 게이트웨이에서는 키 자체가 없습니다.
        사용자가 별도 환수 온도 센서를 추가했을 때 동일 그래프 위에 컨트롤러
        의도값을 겹쳐 볼 수 있도록 v1.4.9 에서 추가됩니다.

        On the iparkapp gateway, surface the duty-cycle controller's decision
        state as climate attributes (``duty_cycle_pct`` /
        ``duty_cycle_phase`` / ``duty_cycle_valve_open_s`` /
        ``duty_cycle_rest_s``). On other gateways
        and on the 'none' preset, the keys are simply absent. Added in v1.4.9
        so users adding an optional return-water temperature probe can graph
        controller intent and actual heat absorption on the same chart.
        """
        attrs = super().extra_state_attributes
        if isinstance(self._device_info.state, dict):
            for key in (
                "duty_cycle_pct",
                "duty_cycle_phase",
                "duty_cycle_valve_open_s",
                "duty_cycle_rest_s",
                # 야간 setback 이 펄스를 줄이는 중 / The night setback is
                # capping the pulses.
                "duty_cycle_night_setback",
                # 목표 이상인데 바닥 유지 펄스만 도는 중 / Above target,
                # pulsing only for slab upkeep.
                "duty_cycle_upkeep",
                # 정상 상태 보정 (°C) 과 부스트 끝 시각 / The steady-state
                # trim (C) and when a running boost ends.
                "duty_cycle_trim",
                "duty_cycle_boost_until",
                # 월패드가 방 센서보다 높게 읽는 정도, 그리고 센서가 조용할
                # 때 몇 분째인지와 제어에 쓰는 온도.
                # How much higher the wallpad reads than the room sensor, and
                # while the sensor is quiet, for how long and the temperature
                # control uses.
                "duty_cycle_wallpad_offset",
                "duty_cycle_sensor_quiet_min",
                "duty_cycle_control_temp",
                # 월패드 설정 온도 (펄스가 그대로 실어 보내요), 그리고 그게
                # 월패드 온도보다 높지 않아 밸브가 안 열리는지.
                # The wall setpoint pulses carry, and whether it is too low
                # (not above the wallpad reading) for the valve to open.
                "duty_cycle_wall_setpoint",
                "duty_cycle_wall_setpoint_low",
                # v1.4.16: 객실 센서를 매핑한 방에만 있습니다.
                # v1.4.16: only on rooms with a mapped room sensor.
                "temperature_sensor",
                "wallpad_temperature",
            ):
                val = self._device_info.state.get(key)
                if val is not None:
                    attrs[key] = val
        return attrs

    @property
    def native_current_temperature(self) -> float:
        """Return the current temperature."""
        return self._device_info.state[ATTR_CURRENT_TEMPERATURE]

    @property
    def native_target_temperature(self) -> float:
        """Return the target temperature."""
        return self._device_info.state[SERVICE_SET_TEMPERATURE]

    # 옛 HA (2026.11 이전) 는 native_ 이름을 모르므로 옛 이름으로도 줍니다.
    # Older HA (before 2026.11) has no native_ names, so give the old ones too.
    if not hasattr(ClimateEntity, "native_current_temperature"):
        current_temperature = native_current_temperature
        target_temperature = native_target_temperature

    async def async_set_temperature(self, **kwargs) -> None:
        """Set new target temperature."""
        if ATTR_TEMPERATURE not in kwargs:
            raise ValueError(f"Expected attribute {ATTR_TEMPERATURE}")
        temperature = float(kwargs[ATTR_TEMPERATURE])
        
        if self._version_exists:
            temp_payload = "{}/{}/{}".format(STATE_ON, temperature, self.native_current_temperature)
            await self.enqueue_command(room=temp_payload)
        else:
            await self.enqueue_command(set_temperature=temperature)

    @property
    def max_temp(self) -> int:
        """Max tempreature (the heating controller's own limit when it has reported one)."""
        return self._heating_limit("max_temp", 40)

    @property
    def min_temp(self) -> int:
        """Min tempreature (the heating controller's own limit when it has reported one)."""
        return self._heating_limit("min_temp", 5)

    def _heating_limit(self, key: str, default: int) -> int:
        """Read a limit from the RS-485 0x81 device info.

        The controller reports it every 5 minutes; until then (and on gateways that
        never do) the old fixed 5-40 C range stands.
        """
        info = getattr(getattr(self.hub, "api", None), "heating_info", None)
        value = info.get(key) if isinstance(info, dict) else None
        return value if isinstance(value, int) and not isinstance(value, bool) else default

    @property
    def target_temperature_step(self) -> float:
        """Step temperature.

        iparkapp 게이트웨이의 클라우드 서버는 정수 setpoint 만 받습니다 (live
        probe 로 확인됨: 22.5 를 보내도 22 로 echo). 사용자에게 사용할 수 없는
        해상도를 노출하지 않도록 1.0 으로 고정합니다. RS-485/HDC 경로는 영향
        없습니다.
        The iparkapp cloud server stores integer setpoints only (verified by
        live probe — sending 22.5 echoes back as 22). Advertising 1.0 here
        keeps the HA UI honest. RS-485 / HDC paths are unaffected. The HDC API
        also has a ``version``, so ``_version_exists`` cannot tell them apart.
        """
        # 듀티 사이클 방은 실내 센서로 판단하니 0.5 도 단위로 골라요. 월패드로는
        # 그대로 가고 반올림은 월패드가 해요. 'Wall unit' 은 월패드 단위예요.
        # A duty-cycle room is judged on the room sensor, so its target takes
        # 0.5 degree steps; the wallpad rounds what it gets.
        # 'Wall unit' keeps the wallpad's step.
        state = self._device_info.state
        if (
            isinstance(state, dict)
            and PRESET_DUTY_CYCLE in (state.get("preset_modes") or ())
            and state.get("preset_mode") not in (None, PRESET_NONE)
        ):
            return TARGET_STEP_C
        # 2.0 은 단지가 알려 준 단위를 따라요 (center.py thermostat_step).
        # 2.0 follows the step the complex reports (center.py thermostat_step).
        step = getattr(getattr(self.hub, "api", None), "thermostat_step", None)
        if isinstance(step, (int, float)) and not isinstance(step, bool) and step > 0:
            return float(step)
        return 1.0 if self.hub.cntr_version == SMART_HOME_APP else 0.5


def _pulse_at(data: dict | None, key: str = "duty_cycle_pulse_at") -> datetime | None:
    """저장된 시각이에요 / A saved time (the last pulse by default) as naive
    local time, or None."""
    raw = (data or {}).get(key)
    try:
        at = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    if at.tzinfo is not None:
        at = at.astimezone().replace(tzinfo=None)
    return at
