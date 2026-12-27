# iPark 스마트홈 앱 연동 가이드 / iPark Smarthome App Integration Guide

> 이 옵션은 예전 iPark 앱 서버를 아직 쓰는 단지용이에요. HDC는 이런 서버를 스마트홈 2.0으로 옮기거나 닫고 있어요. 단지가 2.0으로 옮겼다면 [IPARK 스마트홈 연동 가이드](./center.md)의 2.0을 보세요.  
> *This option is for complexes still on the old iPark app server. HDC is moving these servers to Smart Home 2.0 or shutting them down. If your complex has moved to 2.0, see version 2.0 in the [IPARK Smart Home integration guide](./center.md).*

이 옵션은 안드로이드 [iPark 스마트홈 앱](https://play.google.com/store/apps/details?id=com.mobiletalk.iparkhomenet)과 같은 방식으로 단지의 중앙 PHP 서버(예: `203.0.113.10`)와 직접 통신해요. 월패드 펌웨어가 RS-485 연결을 거부하거나, 클라우드(`center.hdc-smart.com`)가 동작하지 않는 구형 단지에서 가장 잘 맞아요.  
*This option talks directly to the apartment complex's central PHP server (e.g. `203.0.113.10`) using the same protocol as the official Android [iPark Smarthome app](https://play.google.com/store/apps/details?id=com.mobiletalk.iparkhomenet). It works best for older complexes whose wallpads do not accept RS-485 from third-party adapters and where the official cloud (`center.hdc-smart.com`) does not respond.*

## 만들게 된 이유 / Why this option was added

이 포크 작성자의 집에서는 기존 두 방식이 모두 동작하지 않았어요. 월패드가 RS-422 라인을 사용해 RS-485 어댑터로 신호 해석이 어려웠고, 같은 단지 서버 IP(예: `http://203.0.113.10/`)의 웹사이트는 로그인은 되지만 모든 제어 명령이 응답 없이 사라졌어요. 반면 안드로이드 iPark 스마트홈 앱은 같은 서버에서 조명을 잘 켜고 끌 수 있었어요. 앱을 분석해 보니, 앱은 웹사이트와 거의 같은 호출을 보내지만 두 가지 차이가 있었어요.  
*Both existing methods failed in this fork author's home. The wallpad uses RS-422 (not 485), so off-the-shelf RS-485 adapters could not parse the wallpad's frames; and the apartment-complex website (e.g. `http://203.0.113.10/`) accepted login but every control command vanished silently. The Android iPark Smarthome app worked fine against the same server. Static analysis of the APK revealed the app makes near-identical calls but with two critical differences:*

1. URL 경로가 `/webapp/data/...`로 끝나야 해요(웹사이트 코드의 `/mobilehome/data/...`가 아니에요).  
   *URLs use `/webapp/data/...` (not `/mobilehome/data/...` like some website code paths).*
2. 모든 요청에 `X-Requested-With: XMLHttpRequest` 헤더가 꼭 들어가야 해요. 이 헤더가 없으면 서버는 바로 `result="timeout"` 더미 응답을 돌려보내요. 웹사이트가 무반응이었던 이유가 바로 이거였어요.  
   *Every request must carry `X-Requested-With: XMLHttpRequest`. Without it the server short-circuits with a stub `result="timeout"` — that is exactly why the website's controls silently dropped every command.*

이 두 차이를 그대로 반영한 것이 'iPark 스마트홈 앱' 옵션이에요.  
*The "iPark Smarthome App (old)" option mirrors both differences faithfully, which is what makes it work in homes where the website-based methods don't.*

## 언제 이 옵션을 선택해야 하나요? / When should I pick this option?

- 안드로이드 iPark 스마트홈 앱은 정상 동작하지만, RS-485 어댑터로는 신호를 읽을 수 없거나(예: RS-422 등 구형 라인) 클라우드 연동이 동작하지 않는 경우.  
  *The Android iPark Smarthome app works but RS-485 (or RS-422) adapters can't read your wallpad, or the cloud method doesn't connect.*
- 토큰 / UUID 복사·붙여넣기 없이 평소 사용하는 아이디·비밀번호로 연동하고 싶은 경우.  
  *You want to log in with the username/password you already use in the app — no UUID copy-paste.*
- 단지 중앙 서버 IP를 직접 알 필요 없이 단지 이름만으로 설정하고 싶은 경우.  
  *You want to pick your apartment by name instead of looking up an IP.*

## 1단계: 통합구성요소 추가 / Step 1: Add the integration

1. **기기 및 서비스 → 통합구성요소 추가하기**에서 **BESTIN**을 검색하세요.  
   ***Devices & Services → Add Integration → search for `BESTIN`.***
2. 메뉴에서 **iPark 스마트홈 앱 / iPark Smarthome App** 항목을 고르세요.  
   *Pick **iPark Smarthome App** from the menu.*

## 2단계: 단지 선택 / Step 2: Pick your complex

i-parklife.com 디렉터리에서 60여 개 단지를 자동으로 가져와요.  
*The integration auto-fetches the ~60 complexes registered with i-parklife.com.*

- 드롭다운에서 단지 이름을 고르세요(예: `서울 예시`).  
  *Pick your complex from the dropdown (e.g. `서울 예시`).*
- 목록에 없거나 디렉터리 조회가 실패하면 **직접 입력 / Enter manually** 항목을 골라 IP 주소를 직접 입력할 수 있어요.  
  *If your complex isn't listed or the directory fetch fails, choose **Enter manually** and supply the server IP yourself.*

| 필드 / Field | 필수 / Required | 설명 / Description |
|---|---|---|
| `ip` | O | 단지 중앙 서버 IP. 보통은 단지 목록에서 자동으로 채워져요.<br>*Central server IP — auto-filled from the directory normally.* |
| `sitename` | × | 자유롭게 입력하세요. 통합 이름에 표시돼요.<br>*Free-form — used in the integration title.* |
| `sitecode` / `weather` / `lat` / `lng` | × | 디렉터리에 있는 값(있으면 그대로 사용).<br>*Pass-through directory values, optional.* |

## 3단계: 로그인 / Step 3: Sign in

| 필드 / Field | 설명 / Description |
|---|---|
| `username` | iPark 스마트홈 앱에서 사용하는 아이디.<br>*Same username as in the iPark Smarthome app.* |
| `password` | iPark 스마트홈 앱에서 사용하는 비밀번호.<br>*Same password as in the iPark Smarthome app.* |

토큰 / UUID를 복사해 붙여 넣을 필요는 없어요. 통합이 안드로이드 앱과 같은 2단계 로그인을 자동으로 해요.  
*No token or UUID copy-paste is required — the integration runs the same two-step login the Android app does.*

## 지원되는 기기 / Supported devices

| 기기 / Device | 동작 / Behavior |
|---|---|
| 거실 조명 / Living-room lights | 개별 ON/OFF (`switch1` ~ `switch6`)<br>*Per-switch ON/OFF for `switch1`..`switch6`.* |
| 각실 조명 / Per-room lights | 객실별 ON/OFF(단지에서 활성화된 경우)<br>*Per-room ON/OFF where the wallpad supports it.* |
| 콘센트 / Outlets | ON/OFF + 대기전력 자동차단 (`set` / `unset`)<br>*ON/OFF plus standby-cutoff (`set` / `unset`).* |
| 난방 / Thermostat | 객실별 ON/OFF + 목표온도. `unit_cnt`가 알려주는 객실만 climate로 보여 줘요<br>*Per-room ON/OFF + setpoint, only for rooms reported in `unit_cnt`.* |
| 추가 비제어 난방 값 / Extra uncontrollable heat reading | `unit_cnt`를 초과한 'room' 응답은 **보여 주지 않아요**. 실제 기기에서 63 °C에 고정된 채 전혀 움직이지 않아서 뜻을 알 수 없는 값이에요. 값은 디버그 로그에만 남아요.<br>*A 'room' response beyond `unit_cnt` is **not exposed**. On real hardware it stays pinned at a constant 63 °C, so what it means is unknown. It is debug-logged only.* |
| 가스밸브 / Gas valve | 닫기 전용(앱과 같아요)<br>*Close only — matches the official app.* |
| 환기 / Ventilation | ON/OFF + 풍량(low / mid / high)<br>*ON/OFF + speed (low / mid / high).* |
| 외출 모드 / Away mode | 'unoccupied' 설정(앱과 동일)<br>*Sets `unoccupied` — matches the app.* |
| 도어락 / Door lock | 상태 표시만(앱과 같아요. 앱에서도 제어할 수 없어요)<br>*Status only — the app itself doesn't expose remote control.* |
| 에너지 모니터링 / Energy monitoring | 월별 평균 사용량: 전기 / 가스 / 난방 / 온수 / 수도, 본 세대와 단지 평균 각각. 항목명이 먼저 오고 단지 평균에 `(neighbor avg)`가 붙어서(`Gas` / `Gas (neighbor avg)`), 기기 카드에서 두 값이 항상 나란히 놓여요.<br>*Monthly average usage — Electric / Gas / Heat / Hot water / Water, for your household and the complex average. Names lead with the commodity and suffix the average with `(neighbor avg)` (`Gas` / `Gas (neighbor avg)`) so each pair sorts side by side on the device card.* |

## 의도적으로 제외된 항목 / Intentionally skipped

다음 항목은 앱에 있지만 통합에서는 뺐어요(필요하면 이슈를 올려 주세요).  
*The following are present in the app but intentionally not exposed (open an issue if you want them):*

- 공지사항 / 자유게시판 / 설문조사 / 방문자 확인 / 택배 정보  
  *Notices / boards / polls / visitor logs / parcel logs.*
- 앱 안의 일기예보: 일부 단지에서는 데이터가 오래됐어요.  
  *In-app weather forecast — stale on some complexes.*

## 동작 원리 (요약) / How it works (in brief)

1. 단지 디렉터리(`http://www.i-parklife.com/service/getSiteIPARKList.php?is_utf=1`)에서 단지 IP와 SITE 메타데이터를 가져와요.  
   *Fetches the complex IP and SITE metadata from the i-parklife.com directory.*
2. 2단계 로그인으로 `PHPSESSID` 쿠키를 받아요.  
   *Performs the 2-step login to obtain the `PHPSESSID` cookie.*
3. `index.php`를 한 번 로드해 월패드 IPC 채널을 깨워요.  
   *Loads `index.php` once to prime the wallpad's IPC channel.*
4. 모든 장치 클래스를 조회해요(`getHomeDevice.php`, 난방은 `getHomeDevice_heat.php`).  
   *Polls every device class via `getHomeDevice.php` (heat uses the separate `getHomeDevice_heat.php`).*
   폴링 주기: 조명·환기·외출·도어락은 60초(옵션에서 변경), 난방은 방마다 켜진 방은 5분(꺼진 방은 30분), 에너지는 HA 시작 시 한 번 그리고 매시 10분. 세대에 없는 장치나 객실은 연속 5회 실패하면 약 1시간에 한 번만 다시 물어요.  
   *Poll schedule: lights, ventilation, away mode and door lock every 60 s (changeable in the options), thermostats room by room, every 5 min for a room that is on (every 30 min for one that is off), energy once at HA start and then at 10 minutes past each hour. A device or room the home doesn't have is asked about only about once an hour after 5 failures in a row.*
5. 모든 요청에 `X-Requested-With: XMLHttpRequest` 헤더를 넣어요. 이 헤더가 없으면 서버는 바로 `result="timeout"` 더미 응답을 돌려줘요.  
   *Sends `X-Requested-With: XMLHttpRequest` on every request — without it the server short-circuits with a stub `result="timeout"`.*

## 알려진 제한 사항 / Known limitations

- 단지 중앙 서버는 PHP 4.4.9 / IIS 7.0 등 아주 오래된 환경에서 돌아가요. 단지마다 펌웨어가 달라서 일부 기기 클래스는 동작하지 않을 수 있어요(예: 이 테스트 세대에서는 가스밸브가 `result="fail"`을 돌려줘요).  
  *The central server runs ancient PHP 4.4.9 on IIS 7.0; firmware varies between complexes so some device classes may be unavailable on certain households (e.g. gas valve returned `result="fail"` on the test household).*
- 단지 디렉터리의 일부 항목에서 `LAT` / `LNG` 필드가 서로 뒤바뀌어 있어요. 통합은 앱과 똑같이 그 값을 그대로 넘겨요.  
  *Some directory entries have their `LAT` and `LNG` fields swapped. The integration passes them through verbatim, exactly like the app.*
- 도어락은 상태만 보여 줘요. 앱 자체가 원격 잠금/해제를 지원하지 않아서 통합도 같아요.  
  *Door locks are status-only because the app itself does not expose remote lock/unlock.*

## 슬로우 듀티 사이클 제어 / Slow duty-cycle control

> 명명 노트 / naming note: 우리가 적용하는 것은 분 단위 주기의 **시간 비례(time-proportional) 슬로우 듀티 사이클**이에요. 빠른 PWM이 아니에요.  
> *What we apply is a **minutes-scale time-proportional duty cycle**, not the high-frequency PWM the word usually evokes.*

월패드의 객실별 이진 on/off + setpoint만으로는 열관성이 큰 바닥난방을 정밀하게 제어하기 어려워요. 모든 연결 방식(RS-485, 스마트홈 1.0, iPark 스마트홈 앱 옵션, 베스틴 3.0, 스마트홈 2.0의 방별 온도조절기)에서 **듀티 사이클** 프리셋을 선택하면 HA가 방 온도계를 확인하며 밸브를 짧게 열고 쉬기를 반복해 목표 온도를 맞춰요. 방별 온도조절기가 없는 2.0 단지의 프리셋은 온도만 변경해요.  
*The wallpad's per-room binary on/off + setpoint is too coarse for high-thermal-mass radiant floors. On every connection type (RS-485, Smart Home 1.0, the iPark Smarthome App option, BESTIN 3.0, and Smart Home 2.0 per-room thermostats), the **Duty cycle** preset has HA watch the room's thermometer and open the valve in short pulses with rests in between until the room reaches its target. On 2.0 homes without per-room thermostats a preset only changes the temperature.*

RS-485에서는 켜기/끄기를 월패드 버스로 바로 보내고, 다른 기기와 마찬가지로 월패드가 응답할 때까지 패킷을 다시 보내요. 끝내 응답이 없으면 1분, 2분, 5분 뒤에 다시 시도해요. 스마트홈 1.0은 평소에 30분마다 조회하지만, 프리셋이 설정된 방은 5분마다 읽어와요.  
*On RS-485 the on/off goes straight onto the wallpad bus, and as for every other device each packet is sent again until the wallpad acknowledges it. If it never does, the pulse is tried again after 1, 2, then 5 minutes. Smart Home 1.0 is normally polled every 30 minutes, but rooms on a preset are read every 5 minutes.*

### 핵심 결론 / Key takeaways

1. **프리셋은 표준 HA 인터페이스예요.** Climate 카드의 프리셋 드롭다운, `climate.set_preset_mode` 서비스, 음성 명령("거실을 외출 모드로") 모두 사용할 수 있어요.  
   *Presets are standard HA: the climate card's preset dropdown, the `climate.set_preset_mode` service, and voice commands ("set the living room to away mode") all work.*
2. **방마다 다른 프리셋과 목표 온도를 쓸 수 있어요.** 침실은 듀티 사이클 17°C, 거실은 듀티 사이클 22°C 처럼요.  
   *Each room has its own preset and target, for example the bedroom on Duty cycle at 17°C while the living room is on Duty cycle at 22°C.*
3. **휴가 일정은 Blueprint로 해요.** 아래 휴가 일정 Blueprint가 출발·복귀 시각에 맞춰 프리셋과 온도를 바꿔요.  
   *Vacation scheduling is a Blueprint: the vacation window Blueprint below changes the preset and temperature at the depart and return times.*
4. **절감 효과는 아직 측정하지 않았어요.** 확실한 건 물리 법칙뿐이에요: 실내 평균 온도를 낮추면(야간 절약 포함) 항상 열이 덜 들어요. 바닥 축열이 크면 절감 폭이 줄고 회복이 느릴 뿐, 회복 난방이 절감을 "상쇄" 하지는 않아요. 난방비가 유량(m³)으로 나오는 세대는 HA의 난방 검침 센서로 직접 비교해 보는 게 가장 확실해요.  
   *Savings have not been measured. What is certain is physics: a lower average indoor temperature, night setback included, always uses less heat. A heavy floor makes the saving smaller and recovery slower; recovery does not "cancel" the saving. If your heating is billed by volume (m³), compare with the heating meter sensor in HA.*

### 프리셋 / Presets

듀티 사이클이 있는 온도조절기는 프리셋이 네 가지예요. 목표 온도는 직접 정하니까 온도만 다른 프리셋은 없어요. 듀티 사이클이 없는 온도조절기는 예전 프리셋(Comfort / Eco / Sleep / Away / Vacation / Frost / Boost)을 그대로 쓰고, 고르면 그 온도를 보내기만 해요.  
*Thermostats with the duty cycle have four presets. You set the target yourself, so there are no presets that only differ by temperature. Thermostats without a duty cycle keep the old presets (Comfort / Eco / Sleep / Away / Vacation / Frost / Boost), and picking one only sends its temperature.*

| 프리셋 / Preset | 목표 온도 / Target | 최소 휴지 / Min rest | 용도 / Use case |
|---|---|---|---|
| **월패드 제어 / Wall unit** _(기본 / default)_ | 사용자 지정 / user | 없음 (월패드가 판단) / none (the wallpad decides) | 월패드가 자체 센서로 방 온도를 제어해요. 듀티 사이클은 사용하지 않아요. / The wall unit runs the room on its own sensor; no duty cycling. |
| **듀티 사이클 / Duty cycle** | 22°C (바꾼 값을 기억) / 22°C (remembers your change) | 15 분 / min | HA가 방 온도계를 확인하며 펄스로 방을 데워요. 낮과 밤 모두 이 프리셋을 사용하고 온도만 바꿔 주세요. / HA heats the room in pulses on its thermometer. Use it day and night and just change the temperature. |
| **외출 / Away** | 16°C | 20 분 / min | 출근하거나 여행할 때 사용해요. 월패드에서 온도를 바꾸면 프리셋이 끝나요. / Work day or trip. A temperature change at the wallpad ends it. |
| **동파 방지 / Frost** | 9°C | 30 분 / min | 방을 오래 비울 때 사용해요. 월패드에서 꺼도 동파 방지는 계속돼요. HA에서 끄면 멈춰요. / Long unoccupied. Keeps guarding when turned off at the wallpad; turning it off in HA pauses it. |

> **밤새 끄기 vs 야간 온도 / Off overnight vs a lower night target:** 완전히 끄는 쪽이 열은 가장 적게 써요. 대신 바닥이 많이 식어서 아침에 회복하는 데 몇 시간 걸려요. 듀티 사이클에 17°C를 두면 열을 조금 더 쓰는 대신 아침에 덜 추워요. 어느 쪽이 나은지는 비용이 아니라 쾌적함의 문제예요.  
> *Turning the heat fully off overnight uses the least heat, but the floor cools further and takes hours to recover. Duty cycle at 17°C uses a little more heat and leaves the morning less cold. Which is better is a comfort question, not a cost one.*
>
> 매일 밤 난방을 조금 줄이려면 아래 [야간 절약](#야간-절약--night-setback)을 사용해 보세요.  
> *For a little less heating every night, use the [night setback](#야간-절약--night-setback) below.*

예전 프리셋을 사용하던 방은 재시작하면 새 프리셋과 그에 맞는 온도로 전환돼요. Comfort, Eco, Sleep, Boost는 각각 듀티 사이클 22, 20, 17, 23°C로 바뀌고, Vacation은 외출 13°C로 바뀌어요.  
*A room left on an old preset moves to the new preset at that preset's temperature on restart: Comfort, Eco, Sleep and Boost become Duty cycle at 22, 20, 17 and 23°C, and Vacation becomes Away at 13°C.*

### 자동화 / Automations: Blueprints

외출과 휴가 일정은 HA Blueprint로 제공해요. 한 번 가져온 뒤 HA UI에서 객실·시각·도우미를 채우면 돼요. 야간 절약은 Blueprint가 아니라 기기 페이지 설정이에요(아래 [야간 절약](#야간-절약--night-setback) 참고).  
*Away and vacation schedules are shipped as HA Blueprints. Import once, then fill in entity IDs, times and helpers in HA's standard UI. The night setback is a device page setting, not a Blueprint (see [Night setback](#야간-절약--night-setback) below).*

#### 휴가 일정 / Vacation window

`input_datetime` helper 두 개(출발 시각 · 복귀 시각)를 만든 뒤 가져오세요. 출발 때 외출 13°C, 복귀 N 시간 전에 23°C로 미리 데울 수도 있어요.  
*Create two `input_datetime` helpers (depart, return), then import. Away at 13°C on departure, with optional pre-warming to 23°C N hours before return.*

[![Open in HA / HA에서 열기](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdlxmax%2Fha-bestin-fork%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbestin%2Fvacation_window.yaml)

#### 외출 자동 감지 / Away when home is empty

가족이 모두 not_home이 되면 외출로 바꾸고, 누군가 home이 되면 선택한 복귀 온도로 바꿔요. HA의 person/device_tracker 엔티티를 써요.  
*Triggers on HA presence entities: all not_home → Away; any home → the return temperature you picked.*

[![Open in HA / HA에서 열기](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdlxmax%2Fha-bestin-fork%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbestin%2Faway_when_empty.yaml)

두 blueprint 모두 듀티 사이클 온도조절기에는 새 프리셋과 온도를 보내고, 다른 온도조절기에는 예전 프리셋을 그대로 보내요. 가져온 Blueprint는 HA에 복사본으로 저장되기 때문에, 예전에 가져왔다면 다시 가져와야 새 프리셋을 써요. 자동화의 입력은 바꾸지 않아도 돼요.  
*Both blueprints send duty-cycle thermostats the new preset and a temperature, and send other thermostats the old preset as before. HA keeps its own copy of an imported blueprint, so one imported earlier has to be imported again to use the new presets. The automations' inputs can stay as they are.*

원본 YAML: [blueprints/automation/bestin/](https://github.com/dlxmax/ha-bestin-fork/tree/main/blueprints/automation/bestin)  
*Raw YAML files: [blueprints/automation/bestin/](https://github.com/dlxmax/ha-bestin-fork/tree/main/blueprints/automation/bestin)*

### 방별 설정 / Per-room settings

방마다 온도계와 밸브 열림 시간은 **설정 > 기기 및 서비스 > BESTIN > BESTIN Heating** 기기 페이지의 구성 항목에 있어요. 바꾸면 통합을 다시 불러오지 않고 바로 적용돼요.  
*Each room's thermometer and valve open time are in the Configuration section of the **Settings > Devices & services > BESTIN > BESTIN Heating** device page. A change applies at once, without reloading the integration.*

- **온도계**: 월패드, 또는 HA 온도 센서 중에서 골라요. 앱을 통해 받는 월패드 온도는 정수로 내려서 오고(월패드 화면은 0.5 단위, RS-485 경로는 해당 없어요), 월패드 센서는 실제보다 높게 읽을 때도 많아요.  
  *Thermometer: the wallpad, or any HA temperature sensor. Through the app the wallpad temperature arrives as whole degrees, rounded down (the wall unit itself shows halves; RS-485 is not affected), and the wall unit often reads high.*
- 센서를 고르면 온도조절기의 현재 온도가 그 센서 값으로 바뀌고, 듀티 사이클도 그 값으로 제어해요. 센서 값은 바뀌는 즉시 반영되고 단지 서버 요청은 늘지 않아요.  
  *With a sensor picked, the thermostat's current temperature shows that sensor, and the duty cycle controls on it. Changes apply as they happen, with no extra requests to the complex server.*
- 월패드 값은 `wallpad_temperature` 속성에 남아요. 밸브는 여전히 월패드가 자기 센서로 열기 때문에, 펄스는 월패드 설정 온도가 이 값보다 높을 때만 밸브를 열어요.  
  *The wallpad's reading stays available as the `wallpad_temperature` attribute. The wallpad still opens the valve by its own sensor, so a pulse opens it only while the wall setpoint is above this reading.*
- 센서가 응답하지 않거나 unavailable 상태가 되면, 마지막 값을 한 시간 동안 그대로 써요. 그 뒤로는 월패드 추정값을 점점 더 섞어서, 3시간째에는 절반, 8시간째에는 약 4분의 3을 쓰고, 12시간이 지나면 추정값만 써요. 추정값은 월패드의 30분 평균에서, 센서가 작동하던 지난 24시간 동안 월패드가 센서보다 높게 읽은 만큼을 뺀 값이에요(`duty_cycle_wallpad_offset` 속성). 스마트홈 2.0에서는 다시 시작할 때 HA 기록에서 이 차이를 배우고, iPark 스마트홈 앱에서는 센서가 한 시간쯤 보고한 뒤부터 배워요. 아직 차이를 학습하지 못했으면 같은 방식으로 월패드 값 쪽으로 넘어가요. 월패드는 높게 읽으니 방이 더워지기보다 덜 데워지는 쪽으로 치우쳐요. 센서가 보고하지 않는 동안에는 `duty_cycle_sensor_quiet_min` 속성에 마지막 보고 이후 지난 시간이, `duty_cycle_control_temp` 속성에 제어에 사용하는 온도가 표시돼요. 월패드 제어 프리셋에서는 월패드가 자기 센서로 판단하니까 표시만 바뀌어요.  
  *If the sensor goes quiet or unavailable, its last value is used for an hour. After that a wallpad estimate gets a growing share: half at 3 hours, about three quarters at 8 hours, and all of it after 12 hours. The estimate is the wallpad's 30 min mean minus how much higher it read than the sensor over the last 24 h while the sensor was working (the `duty_cycle_wallpad_offset` attribute). On Smart Home 2.0 that difference is learned from HA's history at a restart; on the iPark Smarthome App it is learned once the sensor has reported for about an hour. With nothing learned yet, control moves the same way toward the wallpad reading itself, which reads high, so the room errs cool rather than warm. While the sensor is quiet, the `duty_cycle_sensor_quiet_min` and `duty_cycle_control_temp` attributes show how long and the temperature used. On the Wall unit preset the wallpad still decides with its own sensor, so only the display changes.*
- 센서는 평소에 30분 안쪽으로 보고하는 게 좋아요. 바뀔 때만 보고하거나 한 시간마다 보고하는 센서라면, 평소 보고 간격을 배워서 그만큼 오래 기다려요.  
  *A sensor that reports at least every 30 minutes works best. For one that reports only on change or hourly, its usual report gap is learned and the waits stretch to match.*
- **밸브 열림 시간**: 펄스 한 번에 밸브를 여는 시간이에요(2~30분, 0.5분 단위, 기본 3분). 아래 알고리즘을 보세요.  
  *Valve open time: how long each pulse holds the valve open (2 to 30 min in 0.5 min steps, default 3). See the algorithm below.*

### 야간 절약 / Night setback

같은 기기 페이지에 야간 절약 설정이 있어요. 켜 두면 시작 시각부터 종료 시각까지 듀티 사이클 프리셋인 방은 시간당 정해진 펄스 횟수까지만 작동해요. 목표 온도는 그대로 유지돼요. 월패드 제어, 외출, 동파 방지 프리셋인 방과 꺼진 방은 변경되지 않아요. 기본값은 00:00부터 05:00까지 시간당 1번이에요.  
*The same device page has the night setback. While it is on, rooms on the Duty cycle preset pulse at most the set number of times an hour, from the start time to the stop time. The target stays as it is. Rooms on Wall unit, Away or Frost, and rooms that are off, are not changed. The default is once an hour from 00:00 to 05:00.*

- 낮에 온도를 그대로 유지하려면 시간당 2번 정도의 펄스가 필요해요. 밤에 1번으로 줄이면 바닥이 천천히 식지만 완전히 식지는 않아서, 아침에 다시 데우는 시간이 짧아요.  
  *Holding a room steady by day takes about two pulses an hour. One an hour at night lets the floor cool slowly without going cold, so warming up again in the morning is short.*
- 목표 온도보다 따뜻한 방은 낮과 마찬가지로 펄스가 작동하지 않아요. 이 설정은 펄스 횟수를 늘리지 않고 줄이기만 해요.  
  *A room above its target gets no pulse, as by day. The setting only ever lowers the pulse count, never raises it.*
- 적용되는 동안에는 `duty_cycle_night_setback` 속성이 나타나고, `duty_cycle_rest_s`에 늘어난 휴지 시간이 표시돼요. 시작 시각이 종료 시각보다 늦으면 자정을 넘겨서 적용돼요.  
  *While it applies, the `duty_cycle_night_setback` attribute appears and `duty_cycle_rest_s` shows the longer rest. A start time later than the stop time runs past midnight.*
- 목표 온도를 낮추는 방식은 쓰지 않아요. 1°C만 낮춰도 밤새 펄스가 한 번도 없어서 바닥이 식었고, 아침에 최대로 난방해도 세 시간 넘게 목표에 닿지 못했어요.  
  *The target is not lowered: a 1°C drop meant not a single pulse all night, the floor cooled, and even full heating in the morning had not reached the target three hours later.*
- 방마다 다르게 정할 수도 있어요. 온도조절기 기기 페이지의 "야간 시간당 펄스"에서 '난방 설정 따르기'를 고르면 위의 값을 쓰고, 특정 횟수를 고르면 그 방만 그 횟수를 써요. '야간 한도 없음'을 고르면 그 방은 야간 절약에서 제외되어 밤에도 낮처럼 작동해요. 밤사이 잘 식는 방은 횟수를 늘리고, 잘 식지 않는 방은 그대로 두면 돼요.  
  *It can differ per room. On the thermostat device page, "night pulses per hour" set to "Heating setting" uses the value above, a number gives that room its own count, and "No night cap" leaves the room out of the night setback, so it runs as by day. Give a room that cools fast overnight more pulses and leave the others.*

### 정상 상태 보정 / Steady-state trim

비례 제어만으로는 방이 목표 온도보다 조금 낮은 상태로 머물러요. 열 손실을 메울 만큼 펄스가 나오려면 어느 정도 오차가 있어야 하기 때문이에요. 그래서 듀티 사이클 프리셋이 적용된 방은 오차를 아주 천천히 누적하여 목표 온도에 더해줘요. 목표보다 0.2°C 낮은 상태가 8시간 동안 이어지면 약 0.2°C를 보정하며, 최대 ±0.5°C까지만 보정해요. 다만 목표 온도와 0.75°C 넘게 차이가 날 때(환기 중이거나 방을 데우는 중), 야간 절약이 적용되는 동안, 그리고 부스트가 작동 중일 때는 오차를 누적하지 않아요. 보정값은 `duty_cycle_trim` 속성에 표시되며, 재시작해도 유지돼요.  
*Proportional control alone leaves a room a little under its target: the pulses that cover the heat loss only come with some error. So rooms on the Duty cycle preset sum the error very slowly and add it to the target. 0.2°C under for 8 hours gives about 0.2°C of trim, and it never goes past ±0.5°C. Nothing is summed while the room is more than 0.75°C off target (an airing or a warm-up), while the night setback applies, or during a boost. The trim shows as the `duty_cycle_trim` attribute and survives a restart.*

### 부스트 / Boost

방마다 온도조절기 기기 페이지에 "부스트" 스위치가 있어요. 스위치를 켜면 정해 둔 시간 동안 해당 방을 가장 빠르게(펄스 사이에 최소한의 휴지만 두고) 난방하고, 설정된 시간이 지나면 자동으로 꺼져서 원래 상태로 돌아가요. 야간 절약 한도와 관계없이 작동하지만, 목표 온도보다 1°C 이상 따뜻해지면 잠시 멈춰요. 스위치를 끄면 즉시 중단돼요. 부스트 시간은 BESTIN Heating 기기 페이지의 "듀티 사이클 부스트 시간"에서 설정하며, 기본값은 60분이에요. 듀티 사이클 프리셋이 작동 중인 방에서만 켤 수 있으며, 프리셋을 변경하거나 방을 끄면 부스트도 함께 종료돼요. 재시작해도 남은 시간 동안 이어서 작동해요.  
*Each room has a "boost" switch on the thermostat device page. On heats the room at the fastest rate (a pulse, then only the minimum rest) for the boost length, then it turns itself off and the room carries on as before. It ignores the night cap but holds off once the room is 1°C or more above target. Off stops it at once. The length is "Duty cycle boost length" on the BESTIN Heating device page, 60 minutes by default. It only turns on for a room the duty cycle is running; changing the preset or turning the room off ends it. A boost carries on for its remaining time after a restart.*

### 바닥 유지 / Slab upkeep

바닥은 공기보다 몇 시간 늦게 식고 데워져요. 사람이나 컴퓨터, 히터 때문에 공기가 목표 온도보다 따뜻하면 펄스가 멈추고, 그동안 바닥이 식어서 열원이 사라진 뒤 방이 빠르게 추워져요. 바닥 유지를 켜면 듀티 사이클 프리셋인 방은 목표 온도보다 조금 따뜻해도 정한 간격마다 적어도 한 번은 펄스를 보내요. 기본은 꺼져 있어요.  
*The floor cools and warms hours behind the air. When people, a computer or a heater keep the air above target, the pulses stop and the floor cools meanwhile, so the room gets cold fast once that heat is gone. With slab upkeep on, rooms on the Duty cycle preset pulse at least once per set interval even while slightly above target. It is off by default.*

- BESTIN Heating 기기 페이지의 "듀티 사이클 바닥 유지 최대 펄스 간격"에서 간격을 정해요(최대 240분, 0이면 꺼짐).  
  *Set the interval under "Duty cycle slab upkeep max interval" on the BESTIN Heating device page (up to 240 minutes; 0 turns it off).*
- 방이 목표 온도보다 "듀티 사이클 바닥 유지 중단 온도차"(기본 1°C)를 넘게 따뜻해지면 멈춰요.  
  *It stops once a room is warmer than its target by more than "Duty cycle slab upkeep stop above target" (1°C by default).*
- 야간 절약보다 우선해요. 간격을 60분보다 짧게 정하면 밤에도 시간당 1번보다 자주 펄스를 보낼 수 있어요. 이 펄스만 작동하는 동안에는 `duty_cycle_upkeep` 속성이 나타나요.  
  *It takes priority over the night setback: with an interval under 60 minutes, a room can pulse more than once an hour at night. While only these pulses run, the `duty_cycle_upkeep` attribute appears.*

### 날별 그래프 / Daily chart

같은 기기 페이지에 "오늘 밸브 열린 시간" 센서가 있어요. 오늘 어느 방이든 난방 밸브가 열려 있던 시간을 분 단위로 보여 주고, 자정이 되면 0으로 초기화돼요. 세대마다 정유량 밸브가 하나뿐이라 방 루프가 몇 개 열리든 흐르는 난방수 양은 똑같아요. 그래서 시간이 겹치는 구간은 한 번만 세고, 이 시간이 난방수 사용량을 따라가게 돼요. 다만 단지 서버의 난방 사용량은 하루 0.01 m³ 단위라서 날마다 비교할 만큼 정밀하지 않아요.  
*The same device page has a "Valve open today" sensor: the minutes today that any room's heating valve was open, back to 0 at midnight. A flat has one constant-flow valve, so the same heating water flows however many room loops are open. Overlaps are therefore counted once, and this time follows the heating water used. The complex server's heating use comes in 0.01 m³ steps a day, too coarse to compare days.*

- 밸브가 열린 시간은 HA 기록에 남은 온도조절기의 '난방 중' 상태를 바탕으로 세어요. 그래서 듀티 사이클 프리셋을 사용하는 방만 계산에 들어가요. 월패드로 제어하는 방은 밸브가 언제 열리는지 알 수 없거든요. 처음 시작할 때 HA 기록에 남아 있는 날들을 채우고, 그 뒤로는 5분마다 다시 계산해요.  
  *The valve time is counted from the thermostats' Heating state in HA's history, so only rooms on the Duty cycle preset count: for a room on Wall unit, when its valve opens is unknown. The first start fills in the days HA's history still holds; after that it is recounted every 5 minutes.*
- 방마다 "오늘 밸브 열린 시간"과 "듀티" 센서도 있어요. 밸브 열린 시간은 위와 같은 방식으로 측정되며, 장기 통계인 `bestin:heating_valve_open_room_N`에도 기록돼요. 듀티 센서는 제어기가 현재 요구하는 밸브 열림 비율(%)을 나타내요. 월패드로 제어하는 방은 값이 표시되지 않으며, 난방이 꺼져서 대기 중인 방은 0이에요.  
  *Each room also has "valve open today" and "duty" sensors. The valve time is counted the same way and also goes to the long-term statistic `bestin:heating_valve_open_room_N`. Duty is the share of time (%) the controller wants the valve open right now. A room on Wall unit shows no value; a room turned off (paused) shows 0.*
- 시간대별 값은 장기 통계 `bestin:heating_valve_open`에도 저장돼요. 스마트홈 2.0과 베스틴 3.0에서는 하루 전기 사용량도 `bestin:electricity_daily`에 저장돼요. 대시보드에 통계 그래프 카드를 추가하고 아래처럼 설정하면 지난 8일간의 데이터를 날마다 막대그래프로 볼 수 있어요. 단위가 서로 달라서 축이 두 개 생겨요.  
  *The hourly figures are also saved as the long-term statistic `bestin:heating_valve_open`. On Smart Home 2.0 and BESTIN 3.0, electricity per day is saved as `bestin:electricity_daily` too. Add a Statistics graph card to a dashboard as below to see the last 8 days as daily bars. The units differ, so the card gets two axes.*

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

듀티 사이클, 외출, 동파 방지 프리셋이 작동하는 방은 아래처럼 계산해요. 보정값은 듀티 사이클 프리셋에만 더해요.  
*A room running the Duty cycle, Away or Frost preset is calculated as below. The trim is added on the Duty cycle preset only.*

```
temp = 매핑된 객실 센서 값 (조용하면 위의 추정값), 없으면 월패드 값 / mapped room sensor (the estimate above when quiet), else the wallpad reading
temp_error = user_setpoint + 보정값 / trim - temp
duty% = clamp(0, 100, (temp_error / proportional_band) × 100)
펄스 = 방의 밸브 열림 시간 / pulse = the room's valve open time
휴지 = max(최소 휴지, 펄스 × (100 / duty% − 1)) / rest = max(min rest, pulse × (100 / duty% − 1))
```

펄스는 항상 끝까지 열어 두고, 끝나면 방이 아무리 차가워도(duty 100 %) 최소 휴지만큼은 꼭 쉬어요. 배관 물이 한 번 바뀐 뒤에도 계속 열어 두면 뜨거운 물이 환수관으로 빠져나가 물값만 나가요. 목표 온도 이상이면 펄스를 보내지 않아요([바닥 유지](#바닥-유지--slab-upkeep)를 켠 경우는 예외예요). 휴지는 30초마다 다시 계산하니까, 쉬는 동안 방이 식으면 다음 펄스가 앞당겨져요.  
*A pulse always runs its full length and is always followed by at least the minimum rest, however cold the room (duty 100 %). Holding the valve open past one flush only sends hot water out the return, and you pay for it. At or above target no pulse is sent, unless [slab upkeep](#바닥-유지--slab-upkeep) is on. The rest is recalculated every 30 s, so if the room cools during a rest the next pulse comes sooner.*

**밸브 열림 시간**은 새 물이 방 배관 속 물을 한 번 밀어내는 시간보다 길지 않게 정하세요. 그보다 길면 뜨거운 물이 환수관으로 빠져나가고 그 물값도 내요. 더 짧아도 효과는 비슷해요. 배관에 남은 뜨거운 물이 쉬는 동안 바닥을 계속 데우니까요. 실측한 지역난방 아파트(세대 유량 10.2 L/min, 방 배관 39~97 m)에서는 방 하나만 열면 1~2분, 모두 열면 약 6분 걸려요. 기본 3분은 그 사이 값이에요. 직접 확인하려면 방 하나만 켜고, 분배기에서 그 방 환수관이 따뜻해질 때까지 걸린 시간을 재 보세요. 배관이 긴 방은 더 길게 주세요.  
*Keep the **valve open time** no longer than the time new water takes to push the old water out of the room loop. Past that, hot water leaves through the return and you pay for it. Shorter pulses work about as well, because the hot water left in the pipe keeps heating the floor during the rest. In a measured district-heated flat (10.2 L/min household flow, 39 to 97 m room loops) that takes 1 to 2 minutes for one room alone and about 6 minutes with every room open; the 3 min default sits between. To check yours, turn on one room alone and time how long until that room's return pipe at the manifold gets warm. Give rooms with long loops a longer time.*

**펄스 순서**는 BESTIN Heating 기기 페이지의 **듀티 사이클 펄스 순서**에서 설정해요. 방 번호를 쉼표로 적으면(예: 5,3,4,2,1) 그 방들은 동시에 펄스하지 않고 이 순서대로 이어서 펄스해요. 한 방이 휴지를 모두 마치면, 휴지가 절반 이상 지난 방들도 모두 이번 차례에 포함돼요. 앞당겨진 방은 한 번만 휴지가 짧아지고, 그다음부터는 휴지가 대개 같은 최소 휴지라 계속 함께 돌아요. 오래 멈춰 있던 분배기 안의 물은 식어 있어서 첫 펄스는 그 물을 먼저 밀어내야 해요. 바닥 배관이 가장 작은 방을 맨 앞에 두면 짧은 배관이 식은 물을 가장 빨리 밀어내고, 가장 긴 배관은 맨 끝에 가장 뜨거운 물을 받아요. 빈칸으로 비워 두면 방마다 따로 작동해요. 프리셋을 방금 고른 방, 다시 켠 방, 재시작 직후의 방은 이전처럼 바로 판단해요.  
***Pulse order** is set on the BESTIN Heating device page (**Duty cycle pulse order**). List room numbers separated by commas (for example 5,3,4,2,1) and those rooms never pulse together; they pulse back to back in that order. When one has finished its rest, every listed room at least halfway through its rest lines up. A room pulled forward has its rest cut short once; after that the rests are usually the same minimum rest, so the rooms stay in step. Water left standing in the manifold cools, so the first pulse has to push it out first. With the smallest floor coil first, its short loop pushes the cooled water out fastest, and the longest coil gets the hottest water at the end. Leave it empty to let each room run on its own. A room that just picked a preset, was turned on, or came back after a restart decides at once as before.*

최소 휴지는 프리셋마다 달라요(듀티 사이클 15분, 외출 20분, 동파 방지 30분). 배관에 멈춘 물이 15~20분 동안 바닥에 열을 계속 내주기 때문이에요. 수치는 `duty_cycle.py`의 `PRESET_PROFILES`를 보세요.  
*The minimum rest differs per preset (Duty cycle 15 min, Away 20, Frost 30), because water standing in the loop keeps giving heat to the floor for 15 to 20 minutes. See `PRESET_PROFILES` in `duty_cycle.py` for the numbers.*

프리셋이 작동하는 동안 온도조절기는 쉬는 중에도 계속 '난방'으로 표시돼요. 지금 밸브가 열렸는지는 동작(hvac_action)으로 알 수 있어요. 펄스 중이면 '난방 중', 쉬는 중이면 '대기'예요.  
*While a preset runs, the thermostat shows Heat even during rests. Whether the valve is open right now shows as the action (hvac_action): Heating during a pulse, Idle during a rest.*

방을 끄면 프리셋이 유지된 채 멈추고, 방을 다시 켜면 이어서 작동해요. 월패드 제어를 선택해야만 프리셋이 해제돼요. 월패드 제어를 고르면 22도로 켜고, 그다음은 월패드가 자체 센서로 방 온도를 맞춰요.  
*Turning a room off pauses its preset and turning it back on resumes it. Only picking Wall unit clears the preset. Wall unit turns the room on at 22° and leaves it to the wallpad's own sensor.*

프리셋이 작동하는 동안 월패드는 HA의 리모컨처럼 동작해요. 끄면 프리셋이 멈추고, 켜면 다시 작동해요. 난방이 쉬는 중에 켜면 방이 차가울 때 바로 펄스를 보내요. 월패드에서 온도를 바꾸면 펄스를 보낼 때 그 온도를 함께 보내고, HA의 목표 온도는 바뀌지 않아요. 외출, 동파 방지 상태에서 월패드의 온도를 바꾸면 누군가 집에 돌아왔다는 뜻으로 보고 프리셋이 끝나며 월패드가 제어를 맡아요. 동파 방지는 월패드에서 꺼도 지금 펄스만 끝나고 동파 방지는 계속돼요. 월패드에서 바꾼 내용은 다음 읽기에 반영돼요(스마트홈 2.0은 최대 2시간, 1.0과 iPark 스마트홈 앱은 최대 5분 뒤). 보낸 명령은 다시 읽지 않고, 끄기만 1분쯤 뒤에 한 번 읽어 확인해요. 그때도 켜져 있으면 끄기를 한 번 더 보내요. RS-485는 다른 기기처럼 월패드가 응답할 때까지 패킷을 다시 보내요.  
*While a preset runs, the wallpad works as a remote for HA. Off pauses the preset and on resumes it. Turning it on during a rest sends a pulse at once if the room is cold. A temperature set at the wallpad becomes the setpoint the pulses carry; the target in HA stays. On Away and Frost, a new temperature at the wallpad means someone is home, so the preset ends and the wallpad takes over. Frost guards against freezing, so turning it off at the wallpad only ends the current pulse. A change at the wallpad shows up on the next read (at most 2 hours later on Smart Home 2.0, 5 minutes on 1.0 and the iPark Smarthome App). Commands are not read back, except one read about a minute after each off: if the room is still on, the off is sent once more. On RS-485 each packet is sent again until the wallpad acknowledges it, as for every other device.*

엔티티 속성 / Entity attributes: `duty_cycle_pct`, `duty_cycle_phase`, `duty_cycle_valve_open_s` (밸브 열림 시간 / valve open time), `duty_cycle_rest_s` (지금 duty에 필요한 휴지 / the rest the current duty calls for).

참고 문헌(직접 확인한 것만) / References (checked): 짧은 고정 펄스 + 가변 휴지 / short fixed pulse with variable off-time (펄스는 배관 물이 한 번 바뀌는 시간 이하, 보통 4분 / pulse no longer than one loop flush, typically 4 min): Tang et al., *Building and Environment* 127 (2018), doi:10.1016/j.buildenv.2017.11.004, [전문 / full text](https://escholarship.org/uc/item/31s4x6jr). 배관 속 정체수 냉각과 공급·환수 온도 기반 제어 / standing-water cooling and supply/return based control: Danfoss US 9027847 B2, US 6533186 B2. 온돌 바닥 승온·냉각 시간 / ondol floor warm-up and cool-down times: 이태강 외 2013, doi:10.12813/kieae.2013.13.3.061. 방 배관 길이와 세대 유량 / loop lengths and household flow: 이은주 외, 설비공학논문집 26(12) 2014, doi:10.6110/KJACR.2014.26.12.572.  
*Only sources that were actually opened are listed.*

비례대, 최소 휴지, 기본 밸브 열림 시간은 출발값이에요. 아직 실측으로 조정하지 않았어요.  
*The proportional bands, minimum rests and default valve open time are starting guesses. None of them have been tuned against measurements.*

### 알려진 제한 / Known caveats

- **듀티 사이클 방은 월패드 설정 온도를 HA가 멈췄을 때 유지할 온도로 맞춰 두세요.** 펄스는 난방을 켜고 끄기만 하고, 월패드 설정 온도는 바꾸지 않고 그대로 보내요. 월패드는 설정 온도가 자기 센서 온도보다 높을 때만 밸브를 열어요. HA가 펄스 도중에 멈추면 다시 켜질 때까지 월패드가 그 온도까지 난방해요. `duty_cycle_wall_setpoint` 속성에 그 값이 나오고, 월패드 온도보다 높지 않으면 로그 경고와 함께 `duty_cycle_wall_setpoint_low` 속성이 나타나요. 그때만 올리세요. HA UI는 항상 사용자가 정한 목표 온도를 보여 줘요.  
  *Set the wallpad of a duty-cycled room to the temperature it should hold if HA stops. Pulses send only on and off and carry the wall setpoint unchanged, and the wallpad opens the valve only while its setpoint is above its own sensor's reading. If HA stops mid-pulse, the wallpad heats up to it until HA is back. The `duty_cycle_wall_setpoint` attribute shows it; when it isn't above the wallpad's reading, the log warns and the `duty_cycle_wall_setpoint_low` attribute appears; raise it only then. HA always shows your real target.*
- **HA를 다시 시작해도 자동으로 복원돼요.** 온도조절기 엔티티가 HA 표준 `RestoreEntity`로 마지막 프리셋과 setpoint를 되살려요(HA는 최대 7일간 보관해서 짧은 정전도 괜찮아요). 펄스 도중에 멈췄다면 그 펄스를 이어서 닫고, 아니면 첫 tick (≤30 s)에서 바로 다시 판단해요.  
  *HA restart: restored automatically. The thermostat entities recover their last preset and setpoint through HA's standard `RestoreEntity` (HA keeps these for up to 7 days, so brief outages survive too). A pulse cut off by the restart carries on and is closed; otherwise the first tick (≤30 s) decides at once.*
- **HA를 멈출 때는 아무것도 보내지 않아요.** 펄스 중이던 방은 월패드가 자기 설정 온도까지 데우고, HA가 다시 켜지면 그 펄스를 이어서 닫아요. 끄기를 보내면 HA가 돌아오지 않을 때 방이 계속 식어요.  
  *Stopping HA sends nothing. A room mid-pulse is heated by the wallpad up to its own setpoint, and when HA starts again it carries on and closes that pulse. Sending off instead would leave the room cold if HA never came back.*
- **밸브가 더 자주 움직여요.** 듀티 사이클은 분배기 구동기를 펄스마다 열고 닫아요. 수명에 미치는 영향은 측정된 자료가 없어요. 기본값(월패드 제어)은 듀티 사이클을 쓰지 않아요.  
  *More valve operations. Duty cycling opens and closes the manifold actuators every pulse. There is no measured data on what that does to their life. The default (Wall unit) does not duty cycle.*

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
