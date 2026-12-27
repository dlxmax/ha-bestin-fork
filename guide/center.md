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

요청이 너무 많으면 서버 관리자가 계정을 차단할 수 있어요. 그래서 기기는 스캔 간격(기본 60분)마다 한 번, 방별 온도조절기는 30분마다 한 번(꺼진 방과 방 센서로 듀티 사이클 중인 방은 2시간마다) 읽어요. 엔티티를 모두 사용 안 함으로 바꾼 기기는 읽지 않아요. 쓰지 않는 엔티티는 사용 안 함으로 바꾸는 것을 권장해요. 조회 간격을 짧게 바꾸면 서버 요청이 늘어나 계정이 차단될 수 있으니 신중하게 정해 주세요. 한 번도 응답하지 않아 엔티티가 없는 기기(예: 클라우드가 연결하지 못하는 가스 밸브)는 옵션의 **읽지 않을 기기**에서 고르면 시작할 때도 읽지 않아요. 더 자주 읽어야 하는 기기는 옵션의 **자주 읽을 기기**에서 고르고 **자주 읽기 간격**(5~60분, 기본 5분)을 정하세요. 5분이면 고른 기기마다 요청이 시간당 12번 늘어나기 때문에 꼭 필요한 기기만 고르세요. 옵션 화면에는 지금 설정으로 시간당 대략 몇 번 요청하는지와 지난 1시간 동안 실제로 보낸 요청 수가 나와요. 서버가 거절하면(401, 403, 429) 모든 읽기와 명령을 5분 동안 멈추고, 다시 거절할 때마다 최대 1시간까지 더 오래 기다려요. 그동안에도 열린 밸브를 닫는 끄기 명령은 보내요.  
*Too many requests can get an account blocked by the server's administrators. So devices are read once per scan interval (60 minutes by default), and room thermostats once every 30 minutes (every 2 hours for a room that is off, or duty-cycled on a room sensor). A device whose entities are all disabled is not read. We recommend disabling the entities you don't use. A shorter polling interval adds server requests and can get the account blocked, so change it carefully. A device that never answers and so has no entity (such as a gas valve the cloud can't reach) can be picked under **Devices not to read** in the options, and then isn't read even at startup. Pick devices that need reading more often under **Devices to read often** in the options, and set the **Frequent read interval** (5 to 60 minutes, 5 by default). At 5 minutes each picked device adds 12 requests an hour, so pick only the ones you need. The options screen shows about how many requests an hour your settings make, and how many went out in the last hour. If the server refuses (401, 403, 429), every read and command stops for 5 minutes, and each refusal after that waits longer, up to an hour. Only an off that closes an open valve still goes out meanwhile.*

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

1.0에서는 도어락이 상태만 보여 주는 센서예요. 2.0에서는 잠금(lock) 엔티티이기 때문에 잠금 상태를 보여 주고, 잠그기를 누르면 공식 앱과 같은 명령을 보내요. 공식 앱처럼 원격으로 열 수는 없어서 열기를 누르면 오류가 나요.  
*On 1.0 the door lock is a status sensor. On 2.0 it is a lock entity: it shows whether the door is locked, and Lock sends the official app's command. As in the app it can't be opened remotely, so Unlock shows an error.*

### 외출 모드 / Away mode

2.0에서는 외출 모드(외출방범)가 경보 패널(alarm_control_panel) 엔티티예요. 해제, 외출방범, 재택방범 상태를 보여 줘요. 공식 앱처럼 외출 설정만 할 수 있고, 해제는 월패드에서 해야 해요. HA에서 해제를 누르면 오류가 나요. 외출 설정은 해제 상태일 때만 명령을 보내요.  
*On 2.0 away mode (외출방범) is an alarm panel entity. It shows Disarmed, Armed away (외출방범) or Armed home (재택방범). As in the official app it can only be armed away; disarming is done at the wallpad, so Disarm in HA shows an error. Arm away sends the command only while it's disarmed.*

### 난방 / Heating

방마다 온도조절기가 있어요. 켜진 방은 30분에 한 번 읽고, 꺼진 방과 방 센서로 듀티 사이클 중인 방은 2시간에 한 번 읽어요. 듀티 사이클 방은 밸브를 닫을 때마다 확인 읽기도 해요. HA에서 바꾼 방은 5분 뒤에 다시 읽어요. 월패드에서 바꾼 내용은 다음 읽기에 반영되기 때문에, 꺼진 방은 최대 2시간 뒤에 보일 수 있어요.  
*Each room has a thermostat. A room that is on is read every 30 minutes; a room that is off, or duty-cycled on a room sensor, every 2 hours. A duty-cycled room also gets a check read each time its valve closes. A room changed from HA is read again 5 minutes later. A change at the wallpad shows up on the next read, so for a room that is off it can take up to 2 hours.*

온도가 HA에 들어오는 길은 두 가지예요.  
*Temperatures reach HA in two ways:*

| 온도 / Temperature | 어디서 오나요 / Source | 언제 바뀌나요 / When it updates |
|---|---|---|
| HA 온도 센서를 고른 방의 현재 온도 / Current temperature, room with an HA sensor | HA 센서. 단지 서버를 거치지 않아요. / The HA sensor, not the complex server | 센서가 보고할 때마다 바로 / As soon as the sensor reports |
| 센서를 고르지 않은 방의 현재 온도 / Current temperature, room without one | 월패드 (정수) / The wallpad, in whole degrees | 서버에서 읽을 때 / On each server read |
| 월패드 온도와 월패드 설정 온도 / The wallpad's own temperature and its set temperature | 월패드 / The wallpad | 서버에서 읽을 때 / On each server read |

서버에서 한 번 읽으면 켜짐/꺼짐, 월패드 설정 온도, 월패드 온도가 함께 와요. 듀티 사이클 방은 펄스가 끝나고 1분쯤 뒤의 확인 읽기가 정기 읽기를 대신해요. 목표 온도에 닿아 펄스가 없거나 방을 꺼 둔 동안에는 확인 읽기도 없어서 정기 읽기만 해요. 그래도 센서를 고른 방의 듀티 사이클은 센서 온도로 제어하기 때문에 서버 읽기 간격의 영향을 받지 않아요. 센서가 없는 방은 월패드 온도로 제어하기 때문에, 듀티 사이클 중에도 30분 간격을 유지해요.  
*One server read brings the on/off state, the wallpad's set temperature and the wallpad's temperature together. In a duty-cycled room, the check read about a minute after each pulse takes the place of the regular read. While the room is warm enough to need no pulses, or is turned off, there is no check read, only the regular ones. A room with a sensor is still controlled on that sensor, so how often the server is read doesn't affect its duty cycle. A room without one is controlled on the wallpad's temperature, so it keeps the 30-minute reads while duty cycling.*

방마다 사용할 온도계는 **설정 > 기기 및 서비스 > BESTIN > BESTIN Heating** 기기 페이지의 구성 항목에서 골라요. HA 온도 센서를 선택하면 온도조절기가 해당 센서 값을 보여 줘요. 2.0 서버에서는 월패드 온도가 정수로 내려와 실제 온도보다 높게 읽힐 때가 많아요. 원래 월패드 값은 `wallpad_temperature` 속성에 남아요. 구성을 바꾸더라도 통합을 다시 불러올 필요 없이 바로 적용돼요.  
*Pick each room's thermometer in the Configuration section of the __Settings > Devices & services > BESTIN > BESTIN Heating__ device page. With an HA temperature sensor picked, the thermostat shows that sensor. Through the 2.0 server the wallpad's temperature arrives rounded down to whole degrees and often reads high. The wallpad's reading stays available as the `wallpad_temperature` attribute. A change applies at once, without reloading the integration.*

방별 온도조절기에는 월패드 제어, 듀티 사이클, 외출, 동파 방지까지 네 가지 프리셋이 있어요. '듀티 사이클'을 선택하면 iPark 스마트홈 앱 방식과 같이 일정한 길이의 펄스를 해당 방에 보내고, 방이 목표 온도보다 얼마나 낮은지에 따라 펄스 사이의 휴지 시간을 바꾸어가며 설정 온도를 맞추어요. 펄스 한 번의 밸브 열림 시간도 같은 기기 페이지에서 방마다 정해요. 듀티 사이클 프리셋인 방에 적용되는 야간 절약도 같은 페이지에 있어요([iPark 스마트홈 앱 가이드](iparkapp.md#야간-절약--night-setback) 참고). 방 온도계를 지정했다면 해당 센서 값으로 제어해요. 프리셋이 작동하는 동안 온도조절기는 계속 '난방' 상태로 표시되고, 펄스 중에는 '난방 중', 쉬는 중에는 '대기'로 표시돼요. 방을 끄면 프리셋은 기억한 채 멈추고, 다시 켜면 이어서 작동해요. '월패드 제어'를 선택해야만 기존 프리셋 설정이 해제돼요. '월패드 제어'를 고르면 22도로 켠 다음, 월패드가 자체 센서로 방 온도를 맞춰요.  
*Per-room thermostats have four presets: Wall unit, Duty cycle, Away and Frost. Pick Duty cycle and the same duty cycle as on the iPark Smarthome App route sends that room fixed-length pulses and varies the rest between them by how far the room is below the target you set. Each room's valve open time, the length of one pulse, is set on the same device page, and so is the night setback for rooms on the Duty cycle preset (see the [iPark Smarthome App guide](iparkapp.md#야간-절약--night-setback)). With a room thermometer picked, it controls on that sensor. While a preset runs the thermostat shows Heat, with Heating during a pulse and Idle during a rest. Turning a room off pauses its preset and turning it back on resumes it. Only picking Wall unit clears the preset. Wall unit turns the room on at 22° and leaves it to the wallpad's own sensor.*

펄스는 방을 켜고 끄기만 하고, 월패드에 있는 설정 온도를 그대로 보내요. 월패드는 그 설정 온도가 자기 센서로 읽은 온도보다 높을 때만 밸브를 열어요. 그래서 듀티 사이클로 구동하는 방은 월패드 설정 온도를 HA가 멈췄을 때 유지할 온도로 맞춰 두세요. HA가 펄스 도중에 멈추면 HA가 다시 켜질 때까지 월패드가 그 온도까지 난방해요. 설정 온도가 월패드 온도보다 높지 않아 밸브가 열리지 않으면 로그에 경고가 남고 `duty_cycle_wall_setpoint_low` 속성이 나타나요. 그때만 올리세요.  
*Pulses only turn the room on and off, and carry the setpoint already on the wallpad. The wallpad opens the valve only while that setpoint is above the temperature its own sensor reads. So set the wallpad of a duty-cycled room to the temperature it should hold if HA stops: if HA stops mid-pulse, the wallpad heats up to that setpoint until HA is back. When the setpoint isn't above the wallpad's reading, so the valve can't open, the log warns and the `duty_cycle_wall_setpoint_low` attribute appears; raise it only then.*

스마트홈 1.0 온도조절기도 동일한 프리셋과 설정을 사용해요. 스마트홈 1.0은 평소에 30분마다 조회하지만, 프리셋이 적용된 방은 5분마다 읽어와요.  
*Smart Home 1.0 thermostats have the same presets and settings. 1.0 is normally polled every 30 minutes, but rooms on a preset are read every 5 minutes.*

프리셋이 작동하는 동안 월패드는 HA의 리모컨처럼 동작해요. 끄면 프리셋이 멈추고, 켜면 다시 작동해요. 난방이 쉬는 중에 켜면 방이 차가울 때 바로 펄스를 보내요. 월패드에서 온도를 바꾸면 펄스를 보낼 때 그 온도를 함께 보내고, HA의 목표 온도는 바뀌지 않아요. 외출, 동파 방지 상태에서 월패드의 온도를 바꾸면 누군가 집에 돌아왔다는 뜻으로 보고 프리셋이 끝나며 월패드가 제어를 맡아요. 동파 방지는 월패드에서 꺼도 지금 펄스만 끝나고 동파 방지는 계속돼요. 월패드에서 바꾼 내용은 다음 읽기에 반영돼요(스마트홈 2.0은 최대 2시간, 1.0과 iPark 스마트홈 앱은 최대 5분 뒤). 보낸 명령은 다시 읽지 않고, 끄기만 1분쯤 뒤에 한 번 읽어 확인해요. 그때도 켜져 있으면 끄기를 한 번 더 보내요. RS-485는 다른 기기처럼 월패드가 응답할 때까지 패킷을 다시 보내요.  
*While a preset runs, the wallpad works as a remote for HA. Off pauses the preset and on resumes it. Turning it on during a rest sends a pulse at once if the room is cold. A temperature set at the wallpad becomes the setpoint the pulses carry; the target in HA stays. On Away and Frost, a new temperature at the wallpad means someone is home, so the preset ends and the wallpad takes over. Frost guards against freezing, so turning it off at the wallpad only ends the current pulse. A change at the wallpad shows up on the next read (at most 2 hours later on Smart Home 2.0, 5 minutes on 1.0 and the iPark Smarthome App). Commands are not read back, except one read about a minute after each off: if the room is still on, the off is sent once more. On RS-485 each packet is sent again until the wallpad acknowledges it, as for every other device.*

### 에너지 / Energy

단지에서 에너지 사용량을 제공하면 전기, 수도, 가스, 온수, 난방마다 센서가 두 개씩 생겨요. 이번 달 우리 집 사용량과 평균값이에요. 전기는 같은 평형 평균(앱의 "동일평균", `neighbor avg`)이고, 나머지는 단지 평균(`complex avg`)이에요. 서버가 같은 평형 평균을 정수로만 보내서, 값이 작은 수도, 가스, 온수, 난방은 0이나 1처럼 정밀하지 않은 값으로 표시되기 때문이에요. 공식 앱의 에너지 화면과 동일한 값이며, 매시 10분에 갱신돼요(단지 서버가 매시 7분쯤 값을 올려요). 옵션의 **에너지 읽기**에서 **하루 한 번**을 고르면 0시 10분에만 읽어요. 이때 값이 전날과 같으면 아직 올라오지 않은 것이라서 한 시간 뒤 다시 읽고, 최대 6번까지 시도해요. 하루 한 번으로 읽으면 오늘 전기 사용량은 '사용할 수 없음'으로 표시돼요. 우리 집 사용량은 HA 에너지 대시보드에 추가할 수 있어요.  
*If your complex provides energy usage, you get two sensors each for electricity, water, gas, hot water and heating: this month's usage for your home and an average. Electricity shows the average of same-size homes (the app's "동일평균", `neighbor avg`); the rest show the complex average (`complex avg`). The server sends the same-size average only as whole numbers, which is too coarse for the small water, gas, hot water and heating figures. The figures match the official app's energy screen and refresh at 10 past each hour (the complex server posts new values about 7 past). Pick **Once a day** under **Energy reads** in the options to read only at 00:10. If the figures are the same as the day before, they haven't been posted yet, so it reads again an hour later, up to 6 times. Read once a day, electricity today shows as unavailable. Your home's usage can be added to the HA Energy dashboard.*

2.0 서버는 하루 단위 사용량 데이터도 제공해요. 에너지 기기에 "Electricity today" 센서(오늘 0시부터 시작해 매시 갱신됨)가 생기고, 날마다의 전기 사용량은 장기 통계 `bestin:electricity_daily`에 저장돼요. 처음 시작할 때 서버에 남아 있는 날들(약 두 달 치)을 채워 넣어요. 서버가 데이터를 누락한 날은 그래프에서 빈 상태로 나와요. 날마다 막대 형태로 확인하는 카드와 난방 밸브 열린 시간은 [iPark 스마트홈 앱 가이드](iparkapp.md#날별-그래프--daily-chart)를 참고해 주세요.  
*The 2.0 server also gives use per day. The energy device gets an "Electricity today" sensor (from midnight, refreshed hourly), and electricity per day is saved as the long-term statistic `bestin:electricity_daily`. The first start fills in the days the server still has (about two months). Days the server left out show as gaps in the chart. For a card with daily bars, and the heating valve open time, see the [iPark Smarthome App guide](iparkapp.md#날별-그래프--daily-chart).*

### 차량 입출차 / Car entries

단지 주차장에 우리 집 차량이나 방문 차량이 들어오거나 나가면 'Parking' 이벤트 엔티티가 기록마다 이벤트를 하나씩 보내요. 이벤트 종류는 공식 앱과 같은 entered(입차), exited(출차), parked(주차)이고, 차량 번호(plate), 위치(location), 시각(time) 정보가 함께 와요. 단지에서 기록하는 종류의 이벤트만 전달되는데, 입차만 기록하는 단지도 있어요.  
*When a resident's or a visitor's car enters or leaves the complex's car park, the "Parking" event entity fires one event per record. The event types follow the official app: entered (입차), exited (출차) and parked (주차), with the plate, location and time. Only what the complex records arrives; some complexes record entries only.*

기록마다 활동(로그북)에도 차량 번호, 위치, 서버 기록 시각이 남아요. 처음 설정하면 공식 앱에 보이는 최근 기록이 모두 채워지고, HA가 꺼져 있던 동안의 기록도 다시 켜면 채워져요. HA는 이벤트 시각을 읽어 온 시각으로 표시하니, 실제 시각은 time 정보를 확인하세요.  
*Each record also shows in Activity (the logbook) with the plate, location and the server's record time. On first setup, the recent records the official app shows are filled in, and records made while HA was off are filled in when it starts again. HA stamps an event with the moment it was read, so use time for when it actually happened.*

활동 기록에는 이벤트 엔티티의 상태를 나타내는 줄도 함께 남아요. '입차'만 적힌 줄과 HA를 다시 시작하거나 통합을 다시 불러올 때 생기는 '사용할 수 없음' 줄이 대표적이에요. 이 줄들을 숨기려면 `configuration.yaml`의 `recorder:` 아래에 있는 `exclude: entities:`에 차량 입출차 이벤트 엔티티(기본 ID는 `event.bestin_parking`)를 추가해 주세요. 차량 번호가 적힌 줄은 그대로 남고, 자동화도 이전처럼 정상적으로 작동해요.  
*Activity also gets the event entity's own state rows: a bare "entered" row, and an "unavailable" row whenever HA restarts or the integration reloads. To hide them, add the car entry event entity (`event.bestin_parking` by default) under `recorder:` > `exclude:` > `entities:` in `configuration.yaml`. The rows with the plate stay, and automations work as before.*

옵션의 **차량 입출차** 항목에서 읽어올 방식을 골라요. 기본값은 정기 조회와 함께 읽는 방식이라 이벤트가 스캔 간격(기본 60분)만큼 늦게 반영될 수 있어요. 차량이 들어올 때 조명을 켜는 자동화처럼 바로 반응해야 한다면 '2분마다'를 고르세요. 다만 요청이 시간당 30번 늘어나서 계정이 차단될 수 있어요. 기능을 쓰지 않는다면 '끄기'를 고르거나 엔티티를 비활성화하세요. 그러면 서버에 따로 요청을 보내지 않아요.  
*Pick how it's read under **Car entries** in the options. The default reads with the regular update, so an event can arrive up to one scan interval (60 min by default) late. For automations that must react right away, such as turning on lights when the car arrives, pick every 2 minutes. That adds 30 requests an hour, which can get the account blocked. If you don't use it, pick off or disable the entity, and the server isn't asked at all.*

채워진 예전 기록에서도 이벤트가 발생하므로, 자동화에서는 time을 이용해 최근 기록인지 확인하세요. 아래 예시는 5분 이내의 기록에만 반응하니, 먼저 **설정 > 기기 및 서비스 > BESTIN > ⚙ > 설정 변경**에서 **차량 입출차**를 **2분마다**로 바꿔 주세요.  
*Filled-in older records fire events too, so in automations check time to make sure the record is recent. The example below only reacts to records from the last 5 minutes, so first set **Car entries** to **Every 2 minutes** under **Settings > Devices & services > BESTIN > ⚙ > Change settings**.*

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

차량 번호는 로그와 문제 신고에 남지 않아요.  
*Plates never appear in the log or in problem reports.*

차량이 들어왔을 때 해가 졌고 켜진 조명이 없으면 조명을 모두 켜는 Blueprint도 있어요. 우리 집 차량 번호에만 반응하게 설정할 수 있고, 서버 시각 기준으로 오래된 기록은 무시해요.  
*A blueprint turns on all lights when a car enters after sunset and no lights are on. It can react to your own plates only, and ignores old records by the server's time.*

[![Open in HA / HA에서 열기](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fdlxmax%2Fha-bestin-fork%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbestin%2Fcar_arrival_lights.yaml)

### Version 1.0

| 필드 / Field | 설명 / Description |
|---|---|
| IP 주소 / IP address | 단지 서버 IP 주소. [i-parklife.com](http://www.i-parklife.com/)에서 본인 아파트를 찾고, 아파트 이름을 클릭하면 서버 원격 주소로 넘어가요. 그 IP를 입력하세요.<br>*Apartment server IP. Visit [i-parklife.com](http://www.i-parklife.com/), find your complex, click its name to be redirected to the remote server, then enter that IP here.* |
| 사용자 이름 / Username | 원격 주소 로그인 아이디(또는 스마트홈 앱 계정).<br>*Login ID for the remote server (same as the smart-home app account).* |
| 비밀번호 / Password | 위 계정의 비밀번호.<br>*Password for that account.* |

> 💡 IP 입력이 번거로우면 단지 이름을 목록에서 고르는 [iPark 스마트홈 앱 (예전)](./iparkapp.md)도 있어요. 예전 iPark 앱 서버를 아직 쓰는 단지에서만 돼요.  
> *Tip: if entering the IP by hand is a bother, [iPark Smarthome App (old)](./iparkapp.md) picks the complex from a list. It only works for complexes still on the old iPark app server.*
