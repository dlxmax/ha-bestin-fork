"""Sensor platform for BESTIN"""

from __future__ import annotations

from homeassistant.components.sensor import (
    DOMAIN as DOMAIN_SENSOR,
    SensorEntity,
    SensorDeviceClass
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.const import (
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfVolume,
    UnitOfVolumeFlowRate
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ENERGY_READS_DAILY, NEW_SENSOR, UNITE3_VERSION
from .device import BestinDevice
from .hub import BestinHub

# 검침값이 없을 때 표시하는 문자 / What a sensor shows while it has no reading.
NO_READING = "-"

DEVICE_ICON = {
    "light:dcvalue": "mdi:flash",
    "outlet:powercons": "mdi:flash",
    "electric:powercons": "mdi:flash",
    "electric:realtime": "mdi:home-lightning-bolt",
    "electric:total": "mdi:home-lightning-bolt",
    "gas:realtime": "mdi:gas-burner",
    "gas:total": "mdi:gas-burner",
    "heat:realtime": "mdi:heating-coil",
    "heat:total": "mdi:heating-coil",
    "hotwater:realtime": "mdi:thermometer-water",
    "hotwater:total": "mdi:thermometer-water",
    "water:realtime": "mdi:water",
    "water:total": "mdi:water",
    # 클라우드 에너지 비교 값 (iparkapp.py). "mine_*"는 가구 총 사용량,
    # "avg_*"는 단지 평균치입니다. const.ENERGY_FRIENDLY_LABELS 참고.
    #
    # BESTIN Energy cloud comparison readings (iparkapp.py). "mine_*" is the
    # household meter total, "avg_*" is the complex-wide neighbor average.
    # See const.ENERGY_FRIENDLY_LABELS.
    "energy:mineelec": "mdi:home-lightning-bolt",
    "energy:todayelec": "mdi:lightning-bolt",
    "energy:avgelec": "mdi:home-lightning-bolt",
    "energy:minegas": "mdi:gas-burner",
    "energy:avggas": "mdi:gas-burner",
    "energy:minewater": "mdi:water",
    "energy:avgwater": "mdi:water",
    "energy:minehwater": "mdi:thermometer-water",
    "energy:avghwater": "mdi:thermometer-water",
    "energy:mineheat": "mdi:heating-coil",
    "energy:avgheat": "mdi:heating-coil",
}

DEVICE_CLASS = {
    "heating:outsidetemp": SensorDeviceClass.TEMPERATURE,
    "light:dcvalue": SensorDeviceClass.POWER,
    "outlet:cutvalue": SensorDeviceClass.POWER,
    "outlet:powercons": SensorDeviceClass.POWER,
    "electric:powercons": SensorDeviceClass.POWER,
    "electric:realtime": SensorDeviceClass.POWER,
    "electric:total": SensorDeviceClass.ENERGY,
    "gas:total": SensorDeviceClass.GAS,
    "water:total": SensorDeviceClass.WATER,
    "energy:mineelec": SensorDeviceClass.ENERGY,
    "energy:todayelec": SensorDeviceClass.ENERGY,
    "energy:avgelec": SensorDeviceClass.ENERGY,
    "energy:minegas": SensorDeviceClass.GAS,
    "energy:avggas": SensorDeviceClass.GAS,
    "energy:minewater": SensorDeviceClass.WATER,
    "energy:avgwater": SensorDeviceClass.WATER,
    # 온수는 물 사용량(m³)이므로 water 로 둡니다. 그래야 에너지 대시보드의
    # 물 사용량에 추가할 수 있습니다. "난방" 유량계에 맞는 HA device_class 는
    # 없습니다 (로컬 푸시 방식의 heat:total 항목과 동일).
    #
    # Hot water is water use in m³, so it gets the water class; that lets it
    # be added to the Energy dashboard's water consumption. No HA device class
    # fits the "heating" volume meter (same as the local heat:total).
    "energy:minehwater": SensorDeviceClass.WATER,
    "energy:avghwater": SensorDeviceClass.WATER,
}

DEVICE_UNIT = {
    "heating:outsidetemp": UnitOfTemperature.CELSIUS,
    "light:dcvalue": UnitOfPower.WATT,
    "outlet:cutvalue": UnitOfPower.WATT,
    "outlet:powercons": UnitOfPower.WATT,
    "electric:powercons": UnitOfPower.WATT,
    "electric:realtime": UnitOfPower.WATT,
    "electric:total": UnitOfEnergy.KILO_WATT_HOUR,
    "gas:realtime": UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
    "gas:total": UnitOfVolume.CUBIC_METERS,
    "heat:realtime": UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
    "heat:total": UnitOfVolume.CUBIC_METERS,
    "hotwater:realtime": UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
    "hotwater:total": UnitOfVolume.CUBIC_METERS,
    "water:realtime": UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
    "water:total": UnitOfVolume.CUBIC_METERS,
    # 클라우드 에너지 값은 로컬 푸시 *:total 항목과 동일한 계량기를 가리킵니다
    # (RS485 게이트웨이 대신 iparkapp REST API로 조회할 뿐), 단위도 동일합니다.
    #
    # Cloud energy comparison readings report the same physical meters as
    # their local-push *:total counterparts (just via the iparkapp REST API
    # instead of the RS485 gateway), so the units match those above.
    "energy:mineelec": UnitOfEnergy.KILO_WATT_HOUR,
    "energy:todayelec": UnitOfEnergy.KILO_WATT_HOUR,
    "energy:avgelec": UnitOfEnergy.KILO_WATT_HOUR,
    "energy:minegas": UnitOfVolume.CUBIC_METERS,
    "energy:avggas": UnitOfVolume.CUBIC_METERS,
    "energy:minewater": UnitOfVolume.CUBIC_METERS,
    "energy:avgwater": UnitOfVolume.CUBIC_METERS,
    "energy:minehwater": UnitOfVolume.CUBIC_METERS,
    "energy:avghwater": UnitOfVolume.CUBIC_METERS,
    "energy:mineheat": UnitOfVolume.CUBIC_METERS,
    "energy:avgheat": UnitOfVolume.CUBIC_METERS,
}

VALUE_CONVERSION = {
    "electric:total": lambda val, _: round(val / 100, 2),
    "gas:total": lambda val, _: round(val / 1000, 2),
    "gas:realtime": lambda val, _: val / 10,
    "heat:total": lambda val, _: round(val / 1000, 2),
    "heat:realtime": lambda val, wp_ver: val if wp_ver == "General" else val / 1000,
    "hotwater:total": lambda val, _: round(val / 1000, 2),
    "hotwater:realtime": lambda val, wp_ver: val if wp_ver == "General" else val / 1000,
    "water:total": lambda val, _: round(val / 1000, 2),
    "water:realtime": lambda val, wp_ver: val if wp_ver == "General" else val / 1000,
    # energy:mine*/avg*는 변환하지 않습니다. iparkapp REST 응답은 이미 스케일이
    # 적용된 값입니다 (예: mine_elec은 kWh 실수로 옵니다) — 로컬 푸시 방식처럼
    # 원시 레지스터 값을 나눠줄 필요가 없습니다.
    #
    # No conversion for energy:mine*/avg* — the iparkapp REST payload already
    # reports these pre-scaled (e.g. mine_elec arrives as a plain kWh float),
    # unlike the raw register values the local push path has to descale.
}

# 누적 계량기 값 — 리셋 전까지는 계속 증가하므로, 값이 떨어지면(계량기
# 리셋) 프런트엔드가 이를 음수 변화가 아니라 새 집계 구간으로 처리해야
# 합니다.
#
# Cumulative meter counters: only increase between resets, so the frontend
# should treat dips (meter rollover) as a new counting period rather than a
# negative delta.
TOTAL_INCREASING_TYPES = {
    "electric:total", "gas:total", "heat:total", "hotwater:total", "water:total",
    "energy:mineelec", "energy:minegas", "energy:minewater",
    "energy:minehwater", "energy:mineheat",
    # 오늘 전기는 자정마다 0 으로 돌아가요. / Today's electricity resets at midnight.
    "energy:todayelec",
}

# 순간값 — 갱신마다 오르내릴 수 있습니다.
#
# Instantaneous readings: can go up or down between updates.
MEASUREMENT_TYPES = {
    "heating:outsidetemp",
    "light:dcvalue", "outlet:cutvalue", "outlet:powercons", "electric:powercons",
    "electric:realtime", "gas:realtime", "heat:realtime",
    "hotwater:realtime", "water:realtime",
}

# 이웃 평균 — 우리 집 계량기와 같은 '이번 달 누적' 값이지만, 달이 바뀌면
# 0 부터 다시 시작하므로 'total_increasing' 이 아니라 'total' 입니다.
#
# v1.4.11 수정: 이 센서들은 v1.4.10 까지 'measurement' 로 선언되어 있었는데,
# HA 는 device_class 가 energy/gas/water 인 센서에 'measurement' 를 허용하지
# 않습니다. 매 시작마다 다음 경고를 찍으면서 장기 통계를 아예 만들지 않았습니다:
#   "is using state class 'measurement' which is impossible considering
#    device class ('energy')"
#
# Neighbor averages are the same month-to-date accumulation as the household
# meters, but they reset to zero at each month boundary — hence 'total' rather
# than 'total_increasing'.
#
# v1.4.11 fix: these were declared 'measurement' through v1.4.10, which HA
# rejects for energy/gas/water device classes. It logged a warning on every
# start and, more to the point, recorded no long-term statistics for them at
# all — so the neighbor-average sensors had no history to compare against.
TOTAL_TYPES = {
    "energy:avgelec", "energy:avggas", "energy:avgwater",
    "energy:avghwater", "energy:avgheat",
}

# 표시 소수 자릿수: iparkapp 에너지 값은 소수 첫째 자리까지만 옵니다
# (예: "1.2", "21.4"). 지정하지 않으면 HA 가 단위별 기본값을 골라 수도·가스는
# 1.20 처럼 항상 0 인 둘째 자리를 붙이고, 전기는 21.4 를 21 로 잘라
# 보여줬습니다.
#
# Display precision. The iparkapp energy payload carries one decimal only
# (e.g. "1.2", "21.4"). Left unset, HA picked per-unit defaults: water/gas
# showed a hundredths digit that was always 0 (1.20), and electricity was cut
# to whole kWh (21.4 → 21).
SUGGESTED_PRECISION = {
    f"energy:{scope}{kind}": 1
    for scope in ("mine", "avg")
    for kind in ("elec", "gas", "water", "hwater", "heat")
}
SUGGESTED_PRECISION["energy:todayelec"] = 1
# 2.0 서버는 난방을 소수 둘째 자리로 줘요 (한 달에 0.14 처럼 작아요).
# The 2.0 server reports heating to two decimals (monthly totals like 0.14).


def _lookup_key(device_info) -> str:
    """이 파일의 표들을 조회할 키 / The key into the tables in this file.

    RS-485 계량기의 device_type 은 접미사 없는 "energy" 이고, 종류는 device_id
    (예: "bestin_energy_electric_total") 에만 있습니다. iPark 앱의 에너지 값은
    device_type 이 이미 "energy:mineelec" 형태이므로 device_id 에서 다시 만들면
    안 됩니다 (v1.4.10 에서 고친 "1:mine:elec" 버그).

    An RS-485 meter's device_type is a bare "energy"; which meter it is lives
    only in its device_id (e.g. "bestin_energy_electric_total"). iPark app
    energy readings already carry "energy:mineelec" as their device_type and
    must not be rebuilt from the device_id (the "1:mine:elec" bug fixed in
    v1.4.10). v1.4.10 through v1.4.21 used device_type for both, which left
    RS-485 meters with no scaling, unit, device class or state class.
    """
    if device_info.device_type == "energy":
        return device_info.device_id.split("_", 2)[2].replace("_", ":")
    return device_info.device_type


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup sensor platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[DOMAIN_SENSOR] = set()

    @callback
    def async_add_sensor(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(DOMAIN_SENSOR)

        entities = [
            BestinSensor(device, hub) 
            for device in devices 
            if device.unique_id not in hub.entity_groups[DOMAIN_SENSOR]
        ]

        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_SENSOR), async_add_sensor
        )
    )
    async_add_sensor()

    # 듀티 사이클이 있는 경로만 (밸브 열림 시간 설정과 같은 조건).
    # Only routes with the duty cycle (the same test as the valve open time).
    from .room_settings import setup_room_settings
    from .valve_sensor import HeatingValveOpenToday, RoomDuty, RoomValveOpenToday

    setup_room_settings(
        hass, entry, hub,
        lambda support: support[1], RoomValveOpenToday, async_add_entities,
        whole_device=(HeatingValveOpenToday,),
    )
    setup_room_settings(
        hass, entry, hub,
        lambda support: support[1], RoomDuty, async_add_entities,
    )


class BestinSensor(BestinDevice, SensorEntity):
    """Defined the Sensor."""
    TYPE = DOMAIN_SENSOR

    def __init__(self, device, hub) -> None:
        """Initialize the sensor."""
        super().__init__(device, hub)
        self._key = _lookup_key(self._device_info)
        self._attr_icon = DEVICE_ICON.get(self._key)

    @property
    def available(self) -> bool:
        """하루 한 번 읽기에서는 오늘 전기가 없어요 / No electricity today when energy
        is read once a day: the 00:10 read comes before the server has a row
        for the new day, so the value would sit at 0 all day."""
        if (self._key == "energy:todayelec"
                and getattr(self.hub.api, "energy_reads", None) == ENERGY_READS_DAILY):
            return False
        return super().available

    @property
    def _no_reading(self) -> bool:
        """값이 없는 상태인가 / Is the meter publishing nothing right now?"""
        return self._device_info.state is None

    @property
    def native_value(self):
        """Return the state of the sensor.

        ``None`` 은 '값 없음' 을 뜻합니다. 단지 검침 서버가 값을 올리지 않는
        동안 에너지 센서가 이 경로를 타며 (iparkapp.latest_energy_reading
        참고), 이때는 '알 수 없음' 대신 대시 ``-`` 를 보여줍니다. 숫자 센서는
        문자열 상태를 가질 수 없으므로 값이 없는 동안에는 device_class, 단위,
        state_class, 표시 자릿수도 함께 비웁니다. 그러면 HA 는 통계를 만들지
        않아 0 으로 기록되는 일이 없고, 값이 돌아오면 모두 제자리로 돌아옵니다.
        스케일 변환 함수에 None 을 넘기면 TypeError 가 나므로 먼저 걸러냅니다.

        ``None`` means "no reading". The energy sensors take this path while
        the complex's metering backend publishes nothing (see
        ``iparkapp.latest_energy_reading``), and then show a dash ``-``
        instead of Unknown. A numeric sensor cannot hold a string state, so
        while there is no reading the device class, unit, state class and
        display precision are dropped too. HA then compiles no statistics, so
        nothing is recorded as 0, and everything comes back with the reading.
        Filter it out before the scaling conversions, which would raise
        TypeError on None.
        """
        if self._no_reading:
            return NO_READING
        factor = VALUE_CONVERSION.get(self._key)
        if callable(factor):
            return factor(self._device_info.state, self.hub.wp_version)
        return self._device_info.state

    @property
    def device_class(self):
        """Return the class of the sensor."""
        if self._no_reading:
            return None
        return DEVICE_CLASS.get(self._key)

    @property
    def native_unit_of_measurement(self):
        """Return the unit of measurement of this sensor."""
        if self._no_reading:
            return None
        return DEVICE_UNIT.get(self._key)

    @property
    def state_class(self):
        """Type of this sensor state."""
        if self._no_reading:
            return None
        if self._key in TOTAL_INCREASING_TYPES:
            return "total_increasing"
        if self._key in TOTAL_TYPES:
            return "total"
        if self._key in MEASUREMENT_TYPES:
            return "measurement"
        return None

    @property
    def suggested_display_precision(self):
        """Number of decimals HA should show by default."""
        if self._no_reading:
            return None
        precision = SUGGESTED_PRECISION.get(self._key)
        if precision and self._key.endswith("heat") and getattr(self.hub.api, "site_energy", 0):
            # 2.0 난방은 소수 둘째 자리예요. iPark 앱 방식은 그대로 한 자리예요.
            # 2.0 heating has two decimals; the iPark app route keeps one.
            return 2
        if (precision and self._key.endswith(("water", "gas"))
                and getattr(self.hub.api, "version", None) == UNITE3_VERSION):
            # 3.0 의 수도·가스·온수도 소수 둘째 자리예요 (평균도 같게).
            # 3.0 water, gas and hot water have two decimals (averages shown alike).
            return 2
        return precision

