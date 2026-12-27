# IPARK 스마트홈 연동 가이드 / IPARK Smart Home Integration Guide

대부분의 세대는 이 방식을 써요. 공식 앱처럼 단지 서버를 통해 통신해요. 설정에서 **IPARK 스마트홈 연동**을 고르고 버전을 선택하세요. 'iPark 스마트홈 앱 (예전)'은 예전 iPark 앱 서버를 아직 쓰는 단지만 해당돼요. [iPark 스마트홈 앱 가이드](./iparkapp.md)를 참고하세요.  
*Most homes use this option. It talks to the complex's server, like the official app. In setup, pick __IPARK Smart Home Integration__, then the version. "iPark Smarthome App (old)" is only for complexes still on the old iPark app server; see the [iPark Smarthome App guide](./iparkapp.md).*

## Step 1: 버전 식별 / Identify your version

**앱으로 구분 / By app**

지금 쓰는 앱 이름을 보세요. [아이파크 스마트홈 2.0](https://apps.apple.com/kr/app/%EC%95%84%EC%9D%B4%ED%8C%8C%ED%81%AC-%EC%8A%A4%EB%A7%88%ED%8A%B8%ED%99%882-0/id1435034391)을 쓰면 2.0이에요. 1.0 앱은 버전 없이 `IPARK 스마트홈` 같은 이름이에요.  
*Look at the app you use. If it's [iPark Smart Home 2.0](https://apps.apple.com/kr/app/%EC%95%84%EC%9D%B4%ED%8C%8C%ED%81%AC-%EC%8A%A4%EB%A7%88%ED%8A%B8%ED%99%882-0/id1435034391), pick 2.0. Version 1.0 apps have no version in the name, such as `IPARK 스마트홈`.*

HDC는 예전 단지 서버를 하나씩 2.0으로 옮기고 있어요. 예전 앱이 갑자기 안 되거나 2.0으로 가입하라는 공지를 받았다면 2.0을 고르세요. 예전 아이디와 비밀번호가 그대로 되는 단지도 있어요.  
*HDC is moving complexes from their old servers to 2.0. If the old app suddenly stopped working, or you got a notice to sign up for 2.0, pick 2.0. Some complexes accept your old ID and password as is.*

**월패드로 구분 / By wallpad model**

보통 서버 버전은 월패드 버전을 따라가요. 월패드나 게이트웨이를 바꿨다면 지금 설치된 월패드를 기준으로 하세요. 베스틴스마트홈3.0 앱이나 아이파크홈 앱을 쓰는 단지라면 이 방식 대신 [베스틴 3.0 / 아이파크홈 가이드](./bestin3.md)를 보세요.  
*The server version normally matches your wallpad. If the wallpad or gateway was replaced, go by the one installed now. If your complex uses the 베스틴스마트홈3.0 or 아이파크홈 app, see the [BESTIN 3.0 / 아이파크홈 guide](./bestin3.md) instead.*

## Step 2: 버전별 설정 / Per-version configuration

### Version 2.0

2.0을 고르면 세 가지 방식이 나와요. 위에서부터 차례로 시도해 보세요.  
*Picking 2.0 offers three ways in. Try them from the top.*

- **아이디/비밀번호로 로그인**: 아이파크 스마트홈 2.0 앱의 아이디와 비밀번호로 로그인해요. 월패드에 모바일 기기 등록 메뉴가 없어도 돼요.  
  *__Log in with ID and password__: log in with your iPark Smart Home 2.0 app ID and password. Works even if your wallpad has no mobile device registration menu.*
- **이 Home Assistant 새로 등록**: 계정이 없고 월패드에 **모바일 기기 등록** 메뉴가 있다면 이걸 고르세요. 월패드 앞에서 진행해요.  
  *__Register this Home Assistant (new)__: pick this if you have no account and your wallpad has a __Register mobile device__ menu. Do it at the wallpad.*
- **UUID가 이미 있어요**: 예전에 등록한 UUID가 있다면 바로 입력하세요.  
  *__I already have a UUID__: enter a UUID you registered before.*

단지는 지역을 먼저 고르고, 그 지역의 단지 목록에서 골라요. 공식 앱과 같은 순서예요.  
*Complexes are picked by region first, then from that region's list, the same as in the official app.*

#### 아이디/비밀번호로 로그인 / Logging in with an ID and password

1. 지역과 단지를 고르세요. / *Pick your region and complex.*
2. 앱 아이디와 비밀번호를 입력하세요. 먼저 예전 앱 계정으로 해 보세요. / *Enter your app ID and password. Try your old app account first.*
3. 끝이에요. UUID, 월패드 IP, 엘리베이터 수는 묻지 않아요. / *That's it. No UUID, wallpad IP or elevator count is needed.*

계정이 없다면 아이파크 스마트홈 2.0 앱에서 회원가입하세요. 관리자나 관리사무소가 승인해야 쓸 수 있고, 승인은 하루 이상 걸릴 수 있어요.  
*No account? Sign up in the iPark Smart Home 2.0 app. It works once the admin or management office approves it, which can take a day or more.*

로그인은 60분마다 만료돼서 Home Assistant가 50분마다 다시 로그인해요. 비밀번호는 항상 https로 보내요.  
*Logins expire after 60 minutes, so Home Assistant logs in again every 50 minutes. The password always goes over https.*

#### 새로 등록 / Registering a new device

1. 월패드에서 **모바일 기기 등록** 화면을 여세요. 관리자 모드에서만 열린다면 아래 순서로 들어가세요. / *On the wallpad, open __Register mobile device__. If it is behind admin mode, enter it as shown below.*
2. Home Assistant에서 지역과 단지를 고르고 동과 호수를 입력한 뒤 제출하세요. / *In Home Assistant, pick your region and complex, enter your dong and ho, then submit.*
3. 월패드에 6자리 번호가 표시돼요. 그 번호를 Home Assistant에 입력하세요. / *The wallpad shows a 6-digit code. Enter it in Home Assistant.*
4. UUID가 채워진 마지막 화면에서 아래 항목을 확인하고 제출하면 끝나요. / *The last screen opens with the UUID filled in. Check the fields below and submit.*

월패드 관리자 모드 진입:  
*To enter wallpad admin mode:*

```
설정 5초 누르기 / Hold Settings for 5 seconds
인증번호: 70375968 또는 73075968 / Auth code: 70375968 or 73075968
설정 페이지: 5968 / Settings page: 5968
```

| 필드 / Field | 설명 / Description |
|---|---|
| UUID | 월패드에 등록된 기기 ID. 새로 등록했다면 이미 채워져 있어요.<br>*The device ID registered with your wallpad. Already filled in if you just registered.* |

### 무엇이 생기나요 / What you get

단지 서버가 알려 주는 기기가 자동으로 생겨요. 조명, 난방(방마다 하나), 환기, 도어락, 외출 모드, 가스 밸브 등이에요. 서버가 읽지 못하는 기기는 공식 앱에서도 안 보이거나 오류가 나요.  
*Devices come from what the complex's server reports: lights, heating (one per room), ventilation, doorlock, away mode, gas valve and so on. A device the server can't read fails in the official app too.*

### 조회와 요청 수 / Reads and requests

**요청이 너무 많으면 서버 관리자가 계정을 차단할 수 있어요.** 쓰지 않는 엔티티는 사용 안 함으로 바꾸고, 조회 간격을 줄일 때는 신중하게 정하세요.  
***Too many requests can get an account blocked by the server's administrators.** Disable the entities you don't use, and be careful about shortening the polling interval.*

- 기기는 스캔 간격(기본 60분)마다 읽어요. 난방은 [따로 정해진 간격](#난방--heating)으로 읽어요.  
  *Devices are read once per scan interval (60 minutes by default). Heating has [its own intervals](#난방--heating).*
- 엔티티를 모두 사용 안 함으로 바꾼 기기는 읽지 않아요. 응답하지 않아 엔티티가 없는 기기는 옵션의 **읽지 않을 기기**에서 선택하세요.  
  *A device whose entities are all disabled is not read. For one that never answers and so has no entity, use **Devices not to read** in the options.*
- 더 자주 읽어야 하는 기기만 옵션의 **자주 읽을 기기**에서 선택하세요. 기본 간격인 5분이면 기기마다 요청이 시간당 12번 늘어나요. 옵션 화면에서 시간당 요청 수를 확인할 수 있어요.  
  *Pick only devices that need it under **Devices to read often** in the options. At the default 5 minutes, each adds 12 requests an hour. The options screen shows your requests per hour.*
- 서버가 거절하면(401, 403, 429) 5분에서 최대 1시간까지 요청을 멈춰요. 열린 밸브를 닫는 명령만 보내요.  
  *If the server refuses (401, 403, 429), requests pause for 5 minutes, up to an hour if it keeps refusing. Only a command that closes an open valve still goes out.*
- 한 번도 응답하지 않은 기기는 5번 실패하면 HA를 다시 시작할 때까지 읽지 않아요. 난방은 약 1시간마다 다시 확인해요.  
  *A device that has never answered is not read again after 5 failed tries, until HA restarts. Heating is still checked about once an hour.*
- 서버가 5분 넘게 응답하지 않으면 HA 알림이 뜨고 엔티티가 '사용할 수 없음'으로 바뀌어요. 서버가 다시 응답하면 자동으로 복구돼요.  
  *If the server doesn't answer for more than 5 minutes, HA shows a notification and entities become unavailable. They recover on their own once it answers.*

지금 상태를 바로 보고 싶으면 BESTIN 기기의 **지금 새로 읽기** 버튼을 누르세요. 조명, 난방, 도어락, 환기 같은 기기를 한 번씩 읽어요. 자동화에서도 쓸 수 있어서, 예를 들어 집에 도착했을 때 누르게 할 수 있어요. 버튼은 5분에 한 번만 작동하고, 서버가 거절해서 멈춘 동안에는 요청을 보내지 않고 이유를 알려 줘요. 에너지와 차량 기록, 읽지 않기로 한 기기는 읽지 않아요.  
*To see the current state right away, press **Refresh now** on the BESTIN device. It reads devices such as lights, heating, door lock and ventilation once each. It works in automations too, for example when you get home. It works once every 5 minutes; while reads are paused after a refusal it sends nothing and says why. It doesn't read energy, car entries or devices set not to be read.*

### 엘리베이터 / Elevator

단지가 엘리베이터 호출을 지원하면 'Elevator down'과 'Elevator up' 버튼이 생겨요. 공식 앱의 '하향 호출', '상향 호출'과 같아요. 지원하지 않는 단지에는 생기지 않아요.  
*If your complex supports elevator calls, you get "Elevator down" and "Elevator up" buttons, the same as "call down" and "call up" in the official app. Complexes without it get none.*

층수와 방향 센서는 없어요. 서버에서 엘리베이터 위치를 알려 주지 않고, 공식 앱에도 층수와 방향은 나오지 않기 때문이에요.  
*There are no floor or direction sensors: the server doesn't give the elevator's position, and the official app doesn't show floor or direction either.*

### 공동현관 / Lobby doors

단지가 공동현관 문열기를 지원하면 문마다 버튼이 하나씩 생겨요. 이름은 로비폰에 보이는 이름 그대로예요(예: '101동 지하1층 21번'). 누르면 그 문이 한 번 열려요.  
*If your complex supports opening lobby doors, each door gets a button, named as its lobby phone shows it (for example "101동 지하1층 21번"). Pressing it opens that door once.*

### 도어락 / Door lock

2.0에서는 잠금(lock) 엔티티예요. 공식 앱처럼 잠글 수만 있고, 원격으로 열려고 하면 오류가 나요. 1.0에서는 상태만 보여 주는 센서예요.  
*On 2.0 it is a lock entity. As in the official app it can only be locked; unlocking remotely shows an error. On 1.0 it is a status sensor.*

### 외출 모드 / Away mode

2.0에서는 경보 패널(alarm_control_panel) 엔티티로, 해제, 외출방범, 재택방범 상태를 보여 줘요. 공식 앱처럼 해제 상태에서 외출 설정만 할 수 있고, 해제는 월패드에서 해야 해요.  
*On 2.0 it is an alarm panel entity that shows Disarmed, Armed away (외출방범) or Armed home (재택방범). As in the official app, it can only be armed away, and only while disarmed. Disarm at the wallpad.*

### 난방 / Heating

방마다 온도조절기가 있고, 읽는 간격은 방의 상태에 따라 달라요. HA에서 바꾼 방은 5분 뒤에도 한 번 더 읽어요.  
*Each room has a thermostat, and how often it is read depends on the room's state. A room changed from HA is also read again 5 minutes later.*

| 방의 상태 / Room | 읽는 간격 / Read |
|---|---|
| 켜짐 / On | 30분마다 / every 30 min |
| 꺼짐 / Off | 2시간마다 / every 2 hours |
| 듀티 사이클, 펄스를 보내는 중 / Duty cycle, sending pulses | 펄스가 끝나고 1분쯤 뒤 / about 1 min after each pulse |
| 듀티 사이클, 펄스 없음(목표 온도 도달) / Duty cycle, no pulses (at target) | 2시간마다, 방 센서가 없으면 30분마다 / every 2 hours, or 30 min without a room sensor |

방마다 사용할 온도계는 **설정 > 기기 및 서비스 > BESTIN > BESTIN Heating** 기기 페이지에서 선택해요. 2.0 서버는 월패드 온도를 정수로만 보내고 실제보다 높을 때가 많아서, HA 온도 센서를 권장해요. 센서 값은 단지 서버를 거치지 않고 바로 반영돼요.  
*Pick each room's thermometer on the **Settings > Devices & services > BESTIN > BESTIN Heating** device page. The 2.0 server sends the wallpad's temperature only in whole degrees and it often reads high, so we recommend an HA temperature sensor. Its readings apply at once, without going through the complex server.*

프리셋은 월패드 제어, 듀티 사이클, 외출, 동파 방지 네 가지예요. 듀티 사이클은 밸브를 짧게 열고 쉬기를 반복해 목표 온도를 맞춰요. 프리셋, 월패드 조작, 밸브 열림 시간, 야간 절약은 [듀티 사이클 가이드](iparkapp.md#슬로우-듀티-사이클-제어--slow-duty-cycle-control)에 정리되어 있어요. 스마트홈 1.0도 똑같이 작동하고, 프리셋을 사용하는 방은 30분이 아니라 5분마다 읽어요.  
*There are four presets: Wall unit, Duty cycle, Away and Frost. Duty cycle opens the valve in short pulses with rests in between to reach the target. The [duty cycle guide](iparkapp.md#슬로우-듀티-사이클-제어--slow-duty-cycle-control) covers the presets, using the wallpad, valve open time and night setback. Smart Home 1.0 works the same way, and reads rooms on a preset every 5 minutes instead of every 30.*

### 에너지 / Energy

단지에서 에너지 사용량을 제공하면 공식 앱의 에너지 화면과 같은 값이 센서로 생겨요. 매시 10분에 갱신돼요.  
*If your complex provides energy usage, you get the figures from the official app's energy screen as sensors, refreshed at 10 past each hour.*

- **이번 달 사용량과 평균**: 전기, 수도, 가스, 온수, 난방마다 두 개씩 생겨요. 전기는 같은 평형의 평균(`neighbor avg`)이고, 나머지는 단지 평균(`complex avg`)이에요. 같은 평형의 평균은 서버가 정수로만 보내서, 값이 작은 항목에는 쓰기 어려워요.  
  ***This month and the average**: two sensors each for electricity, water, gas, hot water and heating. Electricity uses the average of same-size homes (`neighbor avg`), the rest the complex average (`complex avg`). The server sends the same-size average only in whole numbers, too coarse for the smaller figures.*
- **오늘 전기 사용량(Electricity today)**: 0시부터 쓴 양이에요. 날짜별 사용량은 장기 통계 `bestin:electricity_daily`에 저장되고, 처음에는 서버에 남아 있는 약 두 달 치를 채워 넣어요. 막대그래프로 보려면 [날별 그래프](iparkapp.md#날별-그래프--daily-chart)를 참고하세요.  
  ***Electricity today**: use since midnight. Daily totals are saved as the long-term statistic `bestin:electricity_daily`, starting with the two months or so the server still has. See [Daily chart](iparkapp.md#날별-그래프--daily-chart) to show them as bars.*
- **하루 한 번만 읽기**: 옵션의 **에너지 읽기**에서 **하루 한 번**을 고르면 0시 10분에만 읽어서 요청이 줄어요. 대신 오늘 전기 사용량은 '사용할 수 없음'으로 표시돼요. 전날 값이 아직 올라오지 않았다면 한 시간 간격으로 최대 6번까지 다시 읽어요.  
  ***Read once a day**: pick **Once a day** under **Energy reads** in the options to read only at 00:10, which makes fewer requests. Electricity today is then unavailable. If new figures haven't been posted yet, it reads again hourly, up to 6 times.*

우리 집 사용량은 HA 에너지 대시보드에 추가할 수 있어요.  
*Your home's usage can be added to the HA Energy dashboard.*

### 차량 입출차 / Car entries

우리 집 차량이나 방문 차량이 단지에 드나들면 'Parking' 이벤트 엔티티가 기록마다 이벤트를 하나씩 보내요. 종류는 entered(입차), exited(출차), parked(주차)이고, 차량 번호(plate), 위치(location), 시각(time)이 함께 와요. 입차만 기록하는 단지도 있어요.  
*When your car or a visitor's enters or leaves the complex, the "Parking" event entity fires one event per record: entered (입차), exited (출차) or parked (주차), with the plate, location and time. Some complexes record entries only.*

옵션의 **차량 입출차**에서 읽는 방식을 골라요.  
*Pick how it's read under **Car entries** in the options.*

- **정기 조회와 함께(기본값)**: 이벤트가 스캔 간격(기본 60분)만큼 늦을 수 있어요.  
  ***With the regular update (default)**: events can be up to one scan interval (60 minutes by default) late.*
- **2분마다**: 차가 들어올 때 조명을 켜는 자동화처럼 바로 반응해야 할 때 고르세요. 요청이 시간당 30번 늘어나서 계정이 차단될 위험이 커져요.  
  ***Every 2 minutes**: for automations that must react right away, such as lights when the car arrives. It adds 30 requests an hour, which raises the risk of a blocked account.*
- **끄기**: 서버에 요청을 보내지 않아요. 엔티티를 사용 안 함으로 바꿔도 같아요.  
  ***Off**: the server isn't asked at all. Disabling the entity does the same.*

기록은 활동(로그북)에도 차량 번호와 함께 남아요. 처음 설정할 때와 HA가 꺼져 있던 동안의 기록도 나중에 채워지는데, 이때도 이벤트가 발생해요. 그래서 자동화에서는 time으로 최근 기록인지 확인해야 해요. 아래 예시는 5분 이내의 기록에만 반응하니, **2분마다**로 설정하고 사용하세요.  
*Records also show in Activity (the logbook) with the plate. Older records are filled in on first setup and after HA has been off, and those fire events too, so automations should check time to make sure the record is recent. The example below only reacts to records from the last 5 minutes, so use it with **Every 2 minutes**.*

엔티티 ID는 `event.bestin_car`처럼 다를 수 있으니, 아래 예시에는 내 엔티티 ID를 넣으세요.  
*Your entity ID may differ (for example `event.bestin_car`), so put your own in the example.*

```yaml
triggers:
  - trigger: state
    entity_id: event.bestin_parking
conditions:
  - condition: template
    value_template: >
      {% set t = as_datetime(trigger.to_state.attributes.time, none) %}
      {{ trigger.to_state.attributes.event_type == 'entered'
         and trigger.to_state.attributes.plate == '12가3456'
         and t is not none and now() - t < timedelta(minutes=5) }}
```

차량이 들어왔을 때 해가 졌고 켜진 조명이 없으면 조명을 모두 켜는 Blueprint도 있어요. 우리 집 차량 번호에만 반응하게 설정할 수 있고, 서버 시각 기준으로 오래된 기록은 무시해요.  
*A blueprint turns on all lights when a car enters after sunset and no lights are on. It can react to your own plates only, and ignores old records by the server's time.*

[![Open in HA / HA에서 열기](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdlxmax%2Fha-bestin-fork%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbestin%2Fcar_arrival_lights.yaml)

활동에 차량 번호 없이 '입차'나 '사용할 수 없음'만 적힌 줄을 숨기려면, `configuration.yaml`의 `recorder:` > `exclude:` > `entities:`에 차량 이벤트 엔티티(예: `event.bestin_parking`)를 추가하세요. 차량 번호는 로그와 문제 신고에 남지 않아요.  
*To hide the Activity rows that only say "entered" or "unavailable", add your car event entity (such as `event.bestin_parking`) under `recorder:` > `exclude:` > `entities:` in `configuration.yaml`. Plates never appear in the log or in problem reports.*

### Version 1.0

| 필드 / Field | 설명 / Description |
|---|---|
| IP 주소 / IP address | 단지 서버 IP 주소. [i-parklife.com](http://www.i-parklife.com/)에서 본인 아파트를 찾고, 아파트 이름을 클릭하면 서버 원격 주소로 넘어가요. 그 IP를 입력하세요.<br>*Apartment server IP. Visit [i-parklife.com](http://www.i-parklife.com/), find your complex, click its name to be redirected to the remote server, then enter that IP here.* |
| 사용자 이름 / Username | 원격 주소 로그인 아이디(또는 스마트홈 앱 계정).<br>*Login ID for the remote server (same as the smart-home app account).* |
| 비밀번호 / Password | 위 계정의 비밀번호.<br>*Password for that account.* |

> 💡 IP 입력이 번거로우면 단지 이름을 목록에서 고르는 [iPark 스마트홈 앱 (예전)](./iparkapp.md)도 있어요. 예전 iPark 앱 서버를 아직 쓰는 단지에서만 돼요.  
> *Tip: if entering the IP by hand is a bother, [iPark Smarthome App (old)](./iparkapp.md) picks the complex from a list. It only works for complexes still on the old iPark app server.*
