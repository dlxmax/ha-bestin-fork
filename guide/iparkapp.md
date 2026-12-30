# iPark 스마트홈 앱 연동 가이드 / iPark Smarthome App Integration Guide

> 이 옵션은 예전 iPark 앱 서버를 아직 쓰는 단지용이에요. HDC는 이런 서버를 스마트홈 2.0으로 옮기거나 닫고 있어요. 단지가 2.0으로 옮겼다면 [IPARK 스마트홈 연동 가이드](./center.md)의 2.0을 보세요.  
> *This option is for complexes still on the old iPark app server. HDC is moving these servers to Smart Home 2.0 or shutting them down. If your complex has moved to 2.0, see version 2.0 in the [IPARK Smart Home integration guide](./center.md).*

안드로이드 [iPark 스마트홈 앱](https://play.google.com/store/apps/details?id=com.mobiletalk.iparkhomenet)과 같은 방식으로 단지 서버와 통신해요. 하드웨어 없이 앱 아이디와 비밀번호로 로그인해요.  
*Talks to the complex's server the same way the Android [iPark Smarthome app](https://play.google.com/store/apps/details?id=com.mobiletalk.iparkhomenet) does. No hardware; you sign in with your app ID and password.*

난방 프리셋과 듀티 사이클은 모든 연결 방식에서 똑같이 작동해요. [슬로우 듀티 사이클 제어](#슬로우-듀티-사이클-제어--slow-duty-cycle-control)로 바로 가세요.  
*Heating presets and the duty cycle work the same on every connection method. Jump to [Slow duty-cycle control](#슬로우-듀티-사이클-제어--slow-duty-cycle-control).*

## 언제 이 옵션을 선택해야 하나요? / When should I pick this option?

안드로이드 iPark 스마트홈 앱이 지금도 작동하는 단지에서 선택하세요. 앱이 작동하지 않는다면 단지가 2.0으로 옮겼을 가능성이 커요.  
*Pick it if the Android iPark Smarthome app still works at your complex. If the app no longer works, your complex has probably moved to 2.0.*

## 1단계: 통합구성요소 추가 / Step 1: Add the integration

1. **기기 및 서비스 → 통합구성요소 추가하기**에서 **BESTIN**을 검색하세요.  
   ***Devices & Services → Add Integration → search for `BESTIN`.***
2. 메뉴에서 **iPark 스마트홈 앱 / iPark Smarthome App** 항목을 고르세요.  
   *Pick **iPark Smarthome App** from the menu.*

## 2단계: 단지 선택 / Step 2: Pick your complex

i-parklife.com에 등록된 60여 개 단지의 목록에서 단지 이름을 고르세요(예: `서울 예시`). 목록에 없으면 **직접 입력**을 고르고 단지 서버의 IP를 입력하세요. 나머지 항목은 비워 둬도 돼요.  
*Pick your complex from the list of about 60 registered with i-parklife.com (e.g. `서울 예시`). If it isn't there, choose **Enter manually** and type the complex server's IP. The other fields can stay empty.*

## 3단계: 로그인 / Step 3: Sign in

iPark 스마트홈 앱에서 사용하는 아이디와 비밀번호를 입력하세요. 토큰이나 UUID는 필요 없어요.  
*Enter the ID and password you use in the iPark Smarthome app. No token or UUID is needed.*

## 지원되는 기기 / Supported devices

| 기기 / Device | 동작 / Behavior |
|---|---|
| 거실 조명, 각실 조명 / Living-room and per-room lights | 켜기, 끄기 / On, off |
| 콘센트 / Outlets | 켜기, 끄기, 대기전력 자동 차단 / On, off, standby cutoff |
| 난방 / Heating | 방별 켜기, 끄기, 설정 온도(1°C 단위, 듀티 사이클 방은 0.5°C) / Per-room on, off, setpoint (1 °C steps, 0.5 °C on a duty-cycled room) |
| 가스 밸브 / Gas valve | 닫기 전용 / Close only |
| 환기 / Ventilation | 켜기, 끄기, 풍량(약, 중, 강) / On, off, speed (low, mid, high) |
| 외출 모드 / Away mode | 상태만 표시 / Status only |
| 도어락 / Door lock | 상태만 표시. 앱에서도 제어할 수 없어요. / Status only; the app can't control it either. |
| 에너지 사용량 / Energy use | 전기, 가스, 난방, 온수, 수도의 이번 달 사용량과 평균(`neighbor avg`) / This month's electricity, gas, heating, hot water and water, with the average (`neighbor avg`) |

## 의도적으로 제외된 항목 / Intentionally skipped

앱에 있는 공지사항, 게시판, 설문조사, 방문자 확인, 택배 정보, 일기예보는 가져오지 않아요.  
*The app's notices, boards, polls, visitor logs, parcel information and weather forecast are not included.*

## 동작 원리 (요약) / How it works (in brief)

- **읽는 간격**: 조명, 환기, 외출 모드, 도어락은 60초마다(옵션에서 변경 가능), 난방은 켜진 방은 5분, 꺼진 방은 30분마다, 에너지는 매시 10분에 읽어요.  
  ***How often it reads**: lights, ventilation, away mode and door lock every 60 seconds (changeable in the options); heating every 5 minutes for a room that is on and every 30 for one that is off; energy at 10 past each hour.*
- **없는 기기**: 연속으로 5번 응답하지 않은 기기나 방은 약 1시간에 한 번만 다시 확인해요.  
  ***Missing devices**: a device or room that fails 5 times in a row is checked only about once an hour.*
- **서버 장애**: 5분마다 다시 시도하고, HA 알림을 띄워요.  
  ***Server outage**: it retries every 5 minutes and raises an HA notification.*
- **요청 형식**: 앱처럼 `/webapp/data/...` 주소를 사용하고, 모든 요청에 `X-Requested-With: XMLHttpRequest` 헤더를 넣어요. 이 헤더가 없으면 서버가 명령을 처리하지 않고 `result="timeout"`만 돌려줘요.  
  ***Request format**: like the app, it uses `/webapp/data/...` URLs and sends `X-Requested-With: XMLHttpRequest` on every request. Without that header the server ignores the command and just returns `result="timeout"`.*

## 알려진 제한 사항 / Known limitations

단지마다 서버와 월패드 버전이 달라서 일부 기기는 작동하지 않을 수 있어요. 예를 들어 이 방식을 시험한 집에서는 가스 밸브가 응답하지 않았어요(`result="fail"`).  
*Server and wallpad versions differ between complexes, so some devices may not work. In the home where this was tested, for example, the gas valve didn't respond (`result="fail"`).*

## 슬로우 듀티 사이클 제어 / Slow duty-cycle control

바닥난방은 천천히 데워지고 천천히 식어서, 월패드의 켜기/끄기만으로는 온도를 정밀하게 맞추기 어려워요. **듀티 사이클** 프리셋을 선택하면 HA가 방 온도를 확인하면서 밸브를 몇 분씩 열고 쉬기를 반복해 목표 온도를 맞춰요.  
*Floor heating warms and cools slowly, so the wallpad's on/off alone can't hold a temperature closely. With the **Duty cycle** preset, HA watches the room's temperature and opens the valve for a few minutes at a time, with rests in between, to reach the target.*

RS-485, 스마트홈 1.0, iPark 스마트홈 앱, 베스틴 3.0, 스마트홈 2.0의 방별 온도조절기에서 작동해요. 방별 온도조절기가 없는 2.0 단지에서는 프리셋이 온도만 바꿔요.  
*It works on RS-485, Smart Home 1.0, the iPark Smarthome App, BESTIN 3.0 and Smart Home 2.0 per-room thermostats. On 2.0 homes without per-room thermostats, a preset only changes the temperature.*

난방비 절감 효과는 아직 측정하지 않았어요.  
*Savings on the heating bill have not been measured.*

### 프리셋 / Presets

방마다 프리셋과 목표 온도를 따로 정할 수 있어요.  
*Each room has its own preset and target.*

| 프리셋 / Preset | 목표 온도 / Target | 최소 휴지 / Min rest | 용도 / Use case |
|---|---|---|---|
| **월패드 제어 / Wall unit** _(기본 / default)_ | 사용자 지정 / user | 없음 / none | 월패드가 자체 센서로 제어해요. 선택하면 22°C로 켜져요. / The wallpad runs the room on its own sensor. Picking it turns the room on at 22°C. |
| **듀티 사이클 / Duty cycle** | 22°C (바꾼 값을 기억) / 22°C (remembers your change) | 15분 (변경 가능) / 15 min (adjustable) | 낮과 밤 모두 사용하고 온도만 바꾸세요. / Use it day and night and just change the temperature. |
| **외출 / Away** | 16°C | 20분 / min | 출근하거나 여행할 때 사용해요. 월패드에서 온도를 바꾸면 끝나요. / Work day or trip. A temperature change at the wallpad ends it. |
| **동파 방지 / Frost** | 9°C | 30분 / min | 방을 오래 비울 때 사용해요. 월패드에서 꺼도 계속 작동하고, HA에서 끄면 멈춰요. / Long unoccupied. Keeps guarding when turned off at the wallpad; turning it off in HA pauses it. |

- 방을 끄면 프리셋이 멈추고, 다시 켜면 이어서 작동해요. 월패드 제어를 선택해야 프리셋이 해제돼요.  
  *Turning a room off pauses its preset and turning it on resumes it. Only picking Wall unit clears it.*
- 프리셋이 작동하는 동안에는 쉬는 중에도 '난방'으로 표시돼요. 밸브가 열려 있으면 동작(hvac_action)이 '난방 중', 쉬는 중이면 '대기'예요.  
  *While a preset runs, the thermostat shows Heat even during rests. The action (hvac_action) is Heating while the valve is open and Idle during a rest.*
- 예전 프리셋을 사용하던 방은 재시작하면 새 프리셋으로 바뀌어요. Comfort, Eco, Sleep, Boost는 각각 듀티 사이클 22, 20, 17, 23°C로, Vacation은 외출 13°C로 바뀌어요.  
  *A room on an old preset moves to a new one on restart: Comfort, Eco, Sleep and Boost become Duty cycle at 22, 20, 17 and 23°C, and Vacation becomes Away at 13°C.*
- 듀티 사이클이 없는 온도조절기는 예전 프리셋을 그대로 사용하고, 선택하면 해당 온도만 보내요.  
  *Thermostats without a duty cycle keep the old presets, and picking one only sends its temperature.*

### 월패드에서 조작할 때 / Using the wallpad

- **월패드 설정 온도는 HA가 멈췄을 때 유지할 온도로 맞춰 두세요.** 펄스는 이 온도를 바꾸지 않아요. HA가 펄스 도중에 멈추면 월패드가 이 온도까지 난방해요.  
  ***Set the wallpad to the temperature the room should hold if HA stops.** Pulses don't change it. If HA stops mid-pulse, the wallpad heats up to it.*
- 밸브는 월패드 설정 온도가 월패드가 읽은 온도보다 높을 때만 열려요. 그렇지 않으면 로그에 경고가 남고 `duty_cycle_wall_setpoint_low` 속성이 나타나니, 그때 설정 온도를 올리세요.  
  *The valve opens only while the wallpad's setpoint is above the temperature it reads. If it isn't, the log warns and the `duty_cycle_wall_setpoint_low` attribute appears; raise the setpoint then.*
- 월패드에서 끄면 프리셋이 멈추고(동파 방지는 계속돼요), 켜면 다시 작동해요. 온도를 바꿔도 HA의 목표 온도는 바뀌지 않아요. 외출과 동파 방지에서는 온도를 바꾸면 프리셋이 끝나고 월패드가 제어해요.  
  *Off at the wallpad pauses the preset (Frost keeps running) and on resumes it. Changing the temperature there leaves HA's target alone. On Away and Frost, a temperature change ends the preset and the wallpad takes over.*
- 월패드에서 바꾼 내용은 다음 읽기에 반영돼요. 스마트홈 2.0에서는 다음 펄스가 끝난 뒤이고, 펄스가 없으면 최대 2시간이 걸려요. 스마트홈 1.0과 iPark 스마트홈 앱에서는 최대 5분이 걸려요. 베스틴 3.0과 RS-485에서는 바로 반영돼요.  
  *A change at the wallpad shows up on the next read: on Smart Home 2.0 after the next pulse, or within 2 hours if there are none; on Smart Home 1.0 and the iPark Smarthome App within 5 minutes; on BESTIN 3.0 and RS-485 right away.*

### 자동화 / Automations: Blueprints

Blueprint를 가져온 뒤 HA 화면에서 방과 시각을 채우세요. 예전에 가져온 Blueprint는 다시 가져와야 새 프리셋을 사용해요. 자동화 입력은 바꾸지 않아도 돼요.  
*Import a Blueprint, then fill in the rooms and times in HA. One imported earlier has to be imported again to use the new presets; the automations' inputs can stay as they are.*

#### 휴가 일정 / Vacation window

출발할 때 외출 13°C로 바꾸고, 원하면 복귀 몇 시간 전에 23°C로 미리 데워요. `input_datetime` 도우미 두 개(출발, 복귀)가 필요해요.  
*Sets Away at 13°C on departure and can pre-warm to 23°C a few hours before return. Needs two `input_datetime` helpers (depart, return).*

[![Open in HA / HA에서 열기](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdlxmax%2Fha-bestin-fork%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbestin%2Fvacation_window.yaml)

#### 외출 자동 감지 / Away when home is empty

가족이 모두 외출하면 외출 프리셋으로 바꾸고, 누군가 돌아오면 선택한 온도로 바꿔요. HA의 person 또는 device_tracker 엔티티를 사용해요.  
*Switches to Away when everyone has left, and to the temperature you picked when someone returns. Uses HA person or device_tracker entities.*

[![Open in HA / HA에서 열기](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdlxmax%2Fha-bestin-fork%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbestin%2Faway_when_empty.yaml)

원본 / Source YAML: [blueprints/automation/bestin/](https://github.com/dlxmax/ha-bestin-fork/tree/main/blueprints/automation/bestin)

### 방별 설정 / Per-room settings

아래 설정은 모두 **설정 > 기기 및 서비스 > BESTIN > BESTIN Heating** 기기 페이지에 있고, 바꾸면 바로 적용돼요.  
*All the settings below are on the **Settings > Devices & services > BESTIN > BESTIN Heating** device page and apply at once.*

- **온도계**: 월패드나 HA 온도 센서 중에서 선택해요. 월패드는 실제보다 높게 읽을 때가 많고, 앱 연결에서는 값이 정수로만 와요. 그래서 30분 안에 한 번 이상 보고하는 HA 센서를 권장해요. 월패드 값은 `wallpad_temperature` 속성에 남아요.  
  ***Thermometer**: the wallpad or an HA temperature sensor. The wallpad often reads high, and app connections deliver only whole degrees, so we recommend an HA sensor that reports at least every 30 minutes. The wallpad's reading stays in the `wallpad_temperature` attribute.*
- **센서가 끊기면** 마지막 값을 한 시간 동안 사용하고, 그 뒤 12시간에 걸쳐 월패드 온도로 옮겨 가요. 평소에 두 온도가 얼마나 달랐는지도 반영해요.  
  ***If the sensor drops out**, its last value is used for an hour, then control moves over to the wallpad's temperature by the 12-hour mark, corrected for how far apart the two usually read.*
- **밸브 열림 시간**: 펄스 한 번에 밸브를 여는 시간이에요(2~30분, 기본 5분). 배관이 짧은 방은 줄이고, 긴 방은 늘리세요.  
  ***Valve open time**: the length of one pulse (2 to 30 min, default 5). Use less for a room with a short pipe loop and more for a long one.*
- **최소 휴지**: 밸브를 닫은 뒤 다시 열기까지 쉬는 가장 짧은 시간이에요(5~60분, 기본 15분). 듀티 사이클 프리셋을 쓰는 모든 방에 적용되고, 부스트도 이 시간을 지켜요. 최소 휴지만 두고 계속 난방해도 목표 온도에 도달하지 못하는 방이 있으면 줄이세요. 줄이면 펄스와 서버 요청이 늘어나요. 펄스 순서를 정했다면 먼저 휴지를 마친 방을 따라 다른 방도 함께 열리므로, 실제 휴지가 이보다 짧아질 수 있어요.  
  ***Minimum rest**: the shortest time from the valve closing to its next opening (5 to 60 min, default 15). It covers every room on the Duty cycle preset, boost included. Lower it if a room can't reach its target even with only the minimum rest between pulses. A lower value means more pulses and more server requests. With a pulse order set, rooms open along with the first one to finish its rest, so their actual rest can be shorter than this.*
- **펄스 순서**: 방 번호를 쉼표로 적으면(예: 5,3,4,2,1) 그 방들은 동시에 열리지 않고 순서대로 이어서 열려요. 배관이 가장 짧은 방을 맨 앞에 두세요. 분배기에서 식은 물을 빨리 밀어내서 뒤쪽 방이 더 뜨거운 물을 받아요. 비워 두면 방마다 따로 작동해요.  
  ***Pulse order**: list room numbers separated by commas (for example 5,3,4,2,1) and those rooms open one after another, never together. Put the room with the shortest loop first: it clears the cooled water from the manifold fastest, so later rooms get hotter water. Leave it empty to let each room run on its own.*

### 야간 절약 / Night setback

정한 시간대에 듀티 사이클 방의 시간당 펄스 횟수를 제한해요. 기본값은 00:00부터 05:00까지 시간당 1번이에요.  
*Limits how many pulses an hour duty-cycled rooms get during set hours. The default is one an hour from 00:00 to 05:00.*

- 목표 온도는 낮추지 않아요. 시험했을 때 1°C만 낮춰도 밤새 펄스가 없어 바닥이 식었고, 아침에 세 시간 넘게 난방해도 목표 온도에 도달하지 못했어요.  
  *The target is not lowered. In our test, lowering it by just 1°C meant no pulses all night, the floor cooled, and more than three hours of heating in the morning had not reached the target.*
- 방마다 "야간 시간당 펄스"에서 횟수를 따로 정하거나 '야간 한도 없음'으로 제외할 수 있어요. 밤에 빨리 식는 방은 횟수를 늘리세요.  
  *"Night pulses per hour" gives a room its own count, or leaves it out with "No night cap". Give a room that cools fast more pulses.*

### 정상 상태 보정 / Steady-state trim

방이 목표보다 조금 낮은 온도에 오래 머물면 목표 온도를 최대 0.5°C까지 천천히 보정해요(목표보다 높으면 반대로 낮춰요). 값은 `duty_cycle_trim` 속성에 표시돼요.  
*If a room settles slightly below its target, the target is slowly corrected by up to 0.5°C (or lowered, if the room sits above it). The `duty_cycle_trim` attribute shows the value.*

### 부스트 / Boost

방별 "부스트" 스위치를 켜면 정한 시간(기본 60분) 동안 최소 휴지만 두고 난방한 뒤 자동으로 꺼져요. 야간 절약 중에도 작동하고, 목표 온도보다 1°C 이상 따뜻하면 쉬어요. 듀티 사이클이 작동 중인 방에서만 켤 수 있어요.  
*A room's "boost" switch heats it with only the minimum rest between pulses for a set time (60 minutes by default), then turns itself off. It works during the night setback too and holds off once the room is 1°C or more above target. It only turns on for a room the duty cycle is running.*

### 바닥 유지 / Slab upkeep

사람, 컴퓨터, 히터 때문에 공기가 따뜻하면 펄스가 멈추고 바닥이 식어요. 그러면 열원이 사라진 뒤 방이 빠르게 추워져요. 바닥 유지를 켜면 이럴 때도 정한 간격마다 적어도 한 번은 펄스를 보내요. 기본은 꺼져 있어요.  
*When people, a computer or a heater keep the air warm, the pulses stop and the floor cools, so the room gets cold fast once that heat is gone. Slab upkeep still sends at least one pulse per set interval. It is off by default.*

- **최대 펄스 간격**: 최대 240분이고, 0이면 꺼져요. 야간 절약보다 우선해요.  
  ***Max interval**: up to 240 minutes; 0 turns it off. It takes priority over the night setback.*
- **중단 온도차**: 방이 목표 온도보다 이만큼 넘게 따뜻해지면 멈춰요(기본 1°C).  
  ***Stop above target**: it stops once the room is warmer than its target by more than this (1°C by default).*

### 날별 그래프 / Daily chart

"오늘 밸브 열린 시간" 센서는 어느 방이든 밸브가 열려 있던 시간을 보여 줘요. 여러 방이 동시에 열린 시간은 한 번만 세요. 방별 "오늘 밸브 열린 시간"과 "듀티"(지금 필요한 밸브 열림 비율) 센서도 있어요. 월패드 제어 방은 밸브가 언제 열리는지 알 수 없어서 계산에 들어가지 않아요.  
*The "Valve open today" sensor shows how long any room's valve was open today, counting overlaps once. Each room also has its own "valve open today" and "duty" (the share of time the valve should be open now) sensors. Rooms on Wall unit are not counted, because when their valves open is unknown.*

날마다 비교하려면 대시보드에 통계 그래프 카드를 추가하세요. 전기 사용량은 스마트홈 2.0과 베스틴 3.0에서만 나와요. 방별 통계 이름은 `bestin:heating_valve_open_room_N`이에요.  
*To compare days, add a Statistics graph card to a dashboard. Electricity is available on Smart Home 2.0 and BESTIN 3.0 only. The per-room statistic is `bestin:heating_valve_open_room_N`.*

```yaml
type: statistics-graph
title: Heating and electricity per day
chart_type: bar
period: day
days_to_show: 8
stat_types:
  - change
entities:
  - bestin:heating_valve_open
  - bestin:electricity_daily
```

### 알고리즘 / Algorithm (참고 / reference)

```
오차 / error = 목표 온도 / target + 보정값 / trim - 방 온도 / room temperature
duty% = clamp(0, 100, (오차 / error ÷ 비례대 / proportional band) × 100)
펄스 / pulse = 밸브 열림 시간 / valve open time
휴지 / rest = max(최소 휴지 / min rest, 펄스 / pulse × (100 / duty% − 1))
```

- 휴지는 30초마다 다시 계산해요. 목표 온도 이상이면 펄스를 보내지 않아요(바닥 유지는 예외예요).  
  *The rest is recalculated every 30 seconds. At or above target no pulse is sent, except for slab upkeep.*
- 최소 휴지를 두는 이유는 배관에 멈춘 물이 15~20분 동안 바닥을 계속 데우기 때문이에요.  
  *There is a minimum rest because water standing in the pipe keeps heating the floor for 15 to 20 minutes.*
- 밸브를 배관 물이 한 번 바뀌는 시간보다 오래 열면 뜨거운 물이 환수관으로 빠져나가요. 2014년 연구에 실린 아파트의 유량과 배관 길이로 계산하면 방 하나만 열 때 1~2분, 모두 열 때 약 6분이에요. 우리 집의 시간은 방 하나만 켜고 분배기에서 그 방 환수관이 따뜻해질 때까지 재면 알 수 있어요.  
  *Open longer than it takes to replace the water in the pipe, and hot water leaves through the return. Calculated from the flow and pipe lengths of a flat in a 2014 study, that is 1 to 2 minutes for one room alone and about 6 with every room open. To find yours, turn on one room alone and time how long its return pipe at the manifold takes to get warm.*
- 비례대, 최소 휴지, 밸브 열림 시간의 기본값은 출발값이고, 아직 실측으로 조정하지 않았어요.  
  *The default proportional bands, minimum rests and valve open time are starting points, not yet tuned against measurements.*

상태 속성 / Attributes: `duty_cycle_pct`, `duty_cycle_phase`, `duty_cycle_valve_open_s`, `duty_cycle_rest_s`

참고 문헌 / References:

- 짧은 펄스와 가변 휴지 / short pulses with variable rests: Tang et al., *Building and Environment* 127 (2018), [doi:10.1016/j.buildenv.2017.11.004](https://doi.org/10.1016/j.buildenv.2017.11.004), [전문 / full text](https://escholarship.org/uc/item/31s4x6jr)
- 배관에 멈춘 물의 냉각 / standing-water cooling: Danfoss US 9027847 B2, US 6533186 B2
- 온돌 바닥의 승온과 냉각 / ondol floor warm-up and cool-down: 이태강 외 2013, [doi:10.12813/kieae.2013.13.3.061](https://doi.org/10.12813/kieae.2013.13.3.061)
- 배관 길이와 유량 / pipe lengths and flow: 이은주 외, 설비공학논문집 26(12) 2014, [doi:10.6110/KJACR.2014.26.12.572](https://doi.org/10.6110/KJACR.2014.26.12.572)

### 알려진 제한 / Known caveats

- **HA를 다시 시작하면** 프리셋과 목표 온도가 복원되고, 펄스 도중이었다면 이어서 끝내요. HA가 펄스 도중에 멈췄다면 그동안 월패드가 자기 설정 온도까지 난방해요.  
  ***After an HA restart**, presets and targets are restored and an interrupted pulse is finished. While HA is down, a room caught mid-pulse is heated by the wallpad to its own setpoint.*
- **밸브가 더 자주 움직여요.** 분배기 구동기의 수명에 미치는 영향은 측정된 자료가 없어요.  
  ***The valves move more often.** There is no measured data on what that does to the manifold actuators' life.*

## 문제 신고 / Reporting a problem

1. **설정 > 기기 및 서비스 > BESTIN > ⚙ (톱니바퀴) > 문제 신고**를 고르고, 무엇이 안 되는지 적으세요(비워 둬도 돼요).  
   *Settings > Devices & services > BESTIN > ⚙ (gear icon) > Report a problem, and describe what is not working (optional).*
2. 다음 화면에서 **진단 파일 내려받기**를 누른 뒤 **GitHub 이슈 열기**를 여세요. 버전, 연결 방식, 장치별 마지막 응답, 최근 오류가 미리 채워져 있어요.  
   *On the next screen, click **Download the diagnostics file**, then **Open the GitHub issue**. The version, connection type, last reply per device and recent errors are filled in.*
3. 내려받은 파일을 이슈에 끌어다 놓고, 내용을 확인한 뒤 제출해 주세요. 내려받기 링크가 안 되면 **BESTIN > ⋮ (점 세 개) > 진단 다운로드**로 받을 수 있어요.  
   *Drag the downloaded file into the issue, review it, then submit. If the download link fails, use **BESTIN > ⋮ (three dots) > Download diagnostics**.*

비밀번호, 아이디, IP, 좌표, 세션, 동·호수는 가려져요. 단지 코드와 이름은 단지별 서버 차이를 구분하려고 남겨요. BESTIN은 아무것도 자동으로 보내지 않아요.  
*Passwords, IDs, IPs, coordinates, sessions and your unit number are hidden. The complex code and name stay, to tell one complex's server from another. BESTIN never sends anything by itself.*

설정 단계에서 오류가 나면 양식에 실제 오류와 신고 링크가 함께 표시돼요.  
*If setup itself fails, the form shows the actual error with a report link.*

<details>
<summary>디버그 로그를 요청받았을 때 / If you are asked for a debug log</summary>

`configuration.yaml`에 아래를 추가하고 HA를 다시 시작한 뒤, 문제를 다시 일으키고 로그를 이슈에 붙여 주세요.  
*Add this to `configuration.yaml`, restart HA, reproduce the problem and paste the log into the issue.*

```yaml
logger:
  default: info
  logs:
    custom_components.bestin: debug
```

</details>
