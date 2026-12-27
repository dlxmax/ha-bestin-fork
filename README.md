# BESTIN

> 한국 BESTIN / 현대 IPARK 월패드용 Home Assistant 커스텀 컴포넌트.  
> *Home Assistant custom component for Korean BESTIN / Hyundai IPARK wallpads.*

이 저장소는 [원본 `lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin)을 포크해서 유지보수를 이어 가고 있어요. 자세한 프로젝트 소개는 [ABOUT.md](./ABOUT.md)를 보세요.  
*This repo forks [the upstream `lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin) and carries on its maintenance. See [ABOUT.md](./ABOUT.md) for the full project overview.*

## 목차 / Contents

- [프로젝트 소개 / About](#프로젝트-소개--about)
- [유지보수 현황 / Maintenance status](#유지보수-현황--maintenance-status)
- [어떤 방식을 선택해야 하나요? / Which method should I pick?](#어떤-방식을-선택해야-하나요--which-method-should-i-pick)
- [설치 / Installation](#설치--installation)
- [준비 / Prerequisites (RS-485 only)](#준비--prerequisites-rs-485-only)
- [기능 / Features](#기능--features)
- [문제 신고 / Reporting a problem](#문제-신고--reporting-a-problem)
- [기여 / Contributing](#기여--contributing)

## 프로젝트 소개 / About

BESTIN / HDC IPARK 월패드를 Home Assistant에 연결해요. 연결 방식은 네 가지예요. IPARK 스마트홈 연동(1.0 / 2.0, 2.0은 앱 아이디와 비밀번호로 로그인), 베스틴 3.0 / 아이파크홈 앱, 로컬 RS-485, 예전 iPark 스마트홈 앱 중에서 단지와 환경에 맞는 것을 고르세요. 통합과 모든 문서는 한국어와 영어를 함께 지원해요.  
*Connects BESTIN / HDC IPARK wallpads to Home Assistant. There are four connection methods: the IPARK Smart Home integration (1.0 / 2.0; 2.0 logs in with your app ID and password), the BESTIN 3.0 / 아이파크홈 app, local RS-485, and the old iPark Smarthome app. Pick the one that fits your complex and setup. The integration and all docs are bilingual (Korean first, English second).*

## 유지보수 현황 / Maintenance status

원본 [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin)의 작업이 v1.1.9 이후로 중단되어, 이 포크 [`dlxmax/ha-bestin-fork`](https://github.com/dlxmax/ha-bestin-fork)가 유지보수를 이어받았어요. 버전별 변경 내용은 [Releases](https://github.com/dlxmax/ha-bestin-fork/releases)에서 볼 수 있어요.  
*Upstream [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin) development stopped after v1.1.9. This fork [`dlxmax/ha-bestin-fork`](https://github.com/dlxmax/ha-bestin-fork) has taken over maintenance. See [Releases](https://github.com/dlxmax/ha-bestin-fork/releases) for what changed in each version.*

관리자 집에서도 이제 IPARK 스마트홈 2.0을 사용하고 있어요. 그래서 새로운 기능은 2.0에 먼저 반영돼요. 다른 연결 방식도 계속 수정하고 있으니, 잘 안 되는 부분이 있다면 [문제 신고](#문제-신고--reporting-a-problem)를 통해 알려 주세요.  
*The maintainer's home is now on IPARK Smart Home 2.0, so new features land on 2.0 first. The other connection methods still get fixes; if something isn't working, please follow [Reporting a problem](#문제-신고--reporting-a-problem).*

## 어떤 방식을 선택해야 하나요? / Which method should I pick?

| 방식 / Method | 적합한 환경 / Best for | 가이드 / Guide |
|---|---|---|
| **IPARK 스마트홈 연동 / IPARK Smart Home integration** | 대부분의 단지. 아이파크 스마트홈 2.0 앱(또는 1.0 앱)을 쓰는 단지라면 이걸 고르세요. 2.0은 앱 아이디와 비밀번호로 로그인돼요.<br>*Most complexes. Pick this if your complex uses the iPark Smart Home 2.0 app (or the 1.0 app). Version 2.0 logs in with your app ID and password.* | [guide/center.md](./guide/center.md) |
| **베스틴 3.0 / 아이파크홈 앱 / BESTIN 3.0 / 아이파크홈 app** | 베스틴스마트홈3.0 앱이나 아이파크홈 앱을 쓰는 단지에서 사용해요. 태블릿 방식으로 로그인해서 휴대폰 앱은 로그아웃되지 않아요. 태블릿을 받지 않는 단지는 휴대폰 방식으로 로그인하기 때문에, 앱을 쓰지 않는 가족의 아이디가 필요해요.<br>*Complexes that use the 베스틴스마트홈3.0 or 아이파크홈 app. Signs in as a tablet, so the phone app stays logged in. Where the complex takes no tablets, it signs in as a phone, so it needs the ID of a household member who doesn't use the app.* | [guide/bestin3.md](./guide/bestin3.md) |
| **로컬 RS-485 / Local RS-485** | 월패드 라인에 직접 연결할 하드웨어가 있고, 인터넷·서버에 기대지 않는 구성을 원할 때.<br>*You have RS-485 hardware and prefer a server-free setup.* | [guide/install.md](./guide/install.md) |
| **iPark 스마트홈 앱 (예전) / iPark Smarthome App (old)** | 예전 안드로이드 iPark 스마트홈 앱 서버를 아직 쓰는 구형 단지. HDC가 이런 서버를 2.0으로 옮기거나 닫고 있어요.<br>*Older complexes still on the old Android iPark Smarthome app server. HDC is moving these servers to 2.0 or shutting them down.* | [guide/iparkapp.md](./guide/iparkapp.md) |

잘 모르겠으면 **IPARK 스마트홈 연동**의 2.0부터 해 보세요. 하드웨어 없이 앱 아이디와 비밀번호만 있으면 돼요.  
*If unsure, start with version 2.0 of the **IPARK Smart Home integration**: no hardware, just your app ID and password.*

## 설치 / Installation

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=dlxmax&repository=ha-bestin-fork&category=integration)

위 배지를 누르면 Home Assistant의 Marketplace에서 이 저장소가 열려요. 직접 추가하려면 Marketplace의 **Custom repositories**에 이 GitHub 저장소 주소를 넣으세요. 설치한 뒤 Home Assistant를 다시 시작하세요.  
*Click the badge above to open this repository in Home Assistant's Marketplace. To add it by hand, enter this GitHub repo's address under __Custom repositories__ in the Marketplace. Restart Home Assistant after install.*

1. **기기 및 서비스** 메뉴에서 **통합구성요소 추가하기**를 클릭하세요.  
   *In the **Devices & Services** menu, click **Add Integration**.*
2. **브랜드 이름 검색** 탭에 `BESTIN`을 입력하고 검색 결과에서 클릭하세요.  
   *Search for `BESTIN` and pick it from the results.*
3. 아래 네 옵션 중 본인 환경에 맞는 것을 고르세요 / *Then pick the option that matches your setup:*

   #### 1. IPARK 스마트홈 연동 / IPARK Smart Home integration
   - 버전을 고르세요. 2.0은 지역과 단지를 고른 뒤 앱 아이디와 비밀번호로 로그인해요. 월패드 등록이나 UUID로도 할 수 있어요. / *Pick the version. For 2.0, pick your region and complex, then log in with your app ID and password; wallpad registration or a UUID also work.*
   - 자세한 절차는 [guide/center.md](./guide/center.md)를 보세요. / *Full instructions in [guide/center.md](./guide/center.md).*

   #### 2. 베스틴 3.0 / 아이파크홈 앱 / BESTIN 3.0 / 아이파크홈 app
   - 사용하는 앱과 단지를 고른 뒤 아이디와 비밀번호로 로그인하세요. 처음 한 번은 월패드에 표시되는 6자리 번호를 입력해서 등록해야 해요. / *Pick the app you use and your complex, then log in with your ID and password. The first time, register with the 6-digit code shown on the wallpad.*
   - 자세한 절차는 [guide/bestin3.md](./guide/bestin3.md)를 보세요. / *Full instructions in [guide/bestin3.md](./guide/bestin3.md).*

   #### 3. 로컬 통신 / Local communication (RS-485)
   - **IP 주소 / IP address**:
     - **EW11** 사용 시: `192.168.x.x` 형식의 IP 주소를 입력하세요 / *EW11: enter an IP such as `192.168.x.x`*
     - **USB to 485** 사용 시: `/dev/ttyXXX` 경로를 입력하세요 / *USB-to-485: enter a `/dev/ttyXXX` path*
   - **포트 / Port**: EW11의 포트 번호 (기본값 8899). USB-to-485는 비워 두세요. / *EW11 port (default 8899). Leave empty for USB-to-485.*
   - 어댑터 설치는 [guide/install.md](./guide/install.md)를 보세요. / *See [install guide](./guide/install.md) for adapter setup.*

   #### 4. iPark 스마트홈 앱 (예전) / iPark Smarthome App (old)
   - 자동 조회된 단지 목록에서 자신의 단지를 고르고, 안드로이드 앱과 같은 아이디·비밀번호로 로그인하세요. IP나 토큰은 입력할 필요 없어요. / *Pick your complex from the auto-fetched directory, then sign in with the same credentials you use in the Android app. No IP entry, no token copy-paste.*
   - 예전 iPark 앱 서버를 아직 쓰는 단지에서만 돼요. 자세한 내용은 [guide/iparkapp.md](./guide/iparkapp.md)를 보세요. / *Only for complexes still on the old iPark app server. See [guide/iparkapp.md](./guide/iparkapp.md) for details.*

4. 설정을 마치고 통합이 로드되면 기기가 자동으로 나타나요.  
   *Once the integration finishes loading, the new devices will appear automatically.*

5. 아이디나 비밀번호가 바뀌어도 항목을 삭제하지 마시고, 설정 > 기기 및 서비스 > BESTIN에서 항목의 ⋮ 메뉴를 열어 **재구성**을 선택해 주세요. 기기, 엔티티, 옵션, 기록은 그대로 남아 있어요.  
   *If your ID or password changes, don't delete the entry: open its ⋮ menu under Settings > Devices & services > BESTIN and pick **Reconfigure**. Devices, entities, options and history stay.*

## 준비 / Prerequisites (RS-485 only)

iPark 스마트홈 앱 / 클라우드 옵션은 따로 하드웨어가 필요 없어요. 아래 항목은 **로컬 RS-485** 옵션에만 해당해요.  
*The iPark Smarthome App and cloud options need no extra hardware. The list below applies only to the **local RS-485** option.*

- EW11 또는 USB-to-485 컨버터 2개 (게이트웨이 없는 일체형 세대는 1개면 돼요). / *2× EW11 or USB-to-485 converters (1× is enough for gateway-less units).*
- 라인을 확보하고 게이트웨이 타입을 확인하세요 (게이트웨이가 있는 세대인지, 월패드 뒤쪽 라인에 직접 꽂는지). / *Confirm wiring and gateway type (with-gateway vs. plug into the line behind the wallpad).*
- 어댑터 설치는 [guide/install.md](./guide/install.md)를 보세요. / *Adapter setup in [install guide](./guide/install.md).*
  - 연결이 잘 됐는지는 시리얼 포트 모니터로 확인하세요. BESTIN 월패드의 프레임은 `02`로 시작해요. [예시](./guide/packet_dump.txt). / *Verify the link with a serial port monitor. BESTIN frames start with `02`. See [sample data](./guide/packet_dump.txt).*
  - 디밍 세대는 [디밍 예시](./guide/dimming_packet_dump.txt)를 보세요. / *For dimming-light households, see the [dimming sample](./guide/dimming_packet_dump.txt).*
  - 패킷을 직접 읽어야 한다면 [RS-485 프로토콜 안내서](./guide/rs485-protocol.md)를 보세요. / *To read packets yourself, see the [RS-485 protocol primer](./guide/rs485-protocol.en.md).*

## 기능 / Features

![추가된 기기](./images/added_devices.png)

| 기기 / Device | 지원 / Supported | 비고 / Notes |
|---|---|---|
| 콘센트 / Outlet | O | 실시간 사용량, 대기전력 자동차단 / Live usage, standby auto-cutoff |
| 조명 / Light | O | 디밍, 색온도 / Dimming, color temperature |
| 엘리베이터 / Elevator | O | IPARK 스마트홈 2.0과 베스틴 3.0에서만 지원해요. 하향 호출 버튼과 상향 호출 버튼이 생겨요. / IPARK Smart Home 2.0 and BESTIN 3.0 only. Call down and call up buttons |
| HEMS | O | 실시간 + 총합 사용량 / Live + total usage |
| 환기 / Ventilation | O | 프리셋 (자연풍) / Presets (natural ventilation) |
| 가스 / Gas valve | O | 닫기 전용 (앱 동일) / Close-only (matches the app) |
| 도어락 / Door lock | O | RS-485: 스위치, 켜기와 끄기가 같은 RS-485 패킷을 보내요. 클라우드 1.0: 상태 센서. 2.0: 잠금 엔티티(앱처럼 잠그기만 되고 원격으로 열 수 없어요). iPark 스마트홈 앱: 상태 표시만 해요(앱과 같아요) / RS-485: switch; on and off send the same RS-485 packet. Cloud 1.0: status sensor. 2.0: a lock entity (lock only; can't be opened remotely, as in the app). iPark Smarthome App: status only (matches the app) |
| 난방 / Heating | O | 객실 + 추가 비제어 난방 온도 센서 (있는 경우, 정확한 의미는 단지마다 상이). 설정 단위는 0.5°이고, iPark 스마트홈 앱 옵션은 1°예요(단지 서버가 정수만 받아요). IPARK 스마트홈 2.0은 단지가 허용하는 단위를 따라요. 로컬 RS-485는 난방 중 / 대기 상태도 보여 줘요. / Per-room + an extra uncontrollable heat-temperature sensor where the wallpad reports more 'rooms' than it has thermostats (exact meaning varies by complex). Setpoints in 0.5° steps, 1° on the iPark Smarthome App option (the complex server only takes whole degrees). IPARK Smart Home 2.0 uses the step the complex accepts. Local RS-485 also shows heating or idle. |
| 난방 컨트롤러 사양 / Heating controller device info | O | RS-485 한정. 월패드가 5분마다 묻는 장치 정보(`0x81`)를 읽어 온도조절기의 최소/최대 설정 온도로 쓰고, 진단 정보에 방 수·지원 기능·제조사·펌웨어 날짜를 보여 줘요. 한 대의 월패드(방 5개)에서만 확인했어요. 필드 표: [guide/rs485-protocol.md](./guide/rs485-protocol.md) / RS-485 only. Reads the device info the wallpad requests every 5 minutes (`0x81`): used as the thermostats' min/max setpoint, and room count, supported features, vendor and firmware date appear in the diagnostics. Confirmed on one wallpad (5 rooms) only. Field table: [guide/rs485-protocol.en.md](./guide/rs485-protocol.en.md) |
| 대기전력 차단 장치 / Standby cut-off units | O | RS-485 에너지 버스 한정 (`0x41`–`0x43`). 장치·회로마다 읽기 전용 binary sensor 네 개(mode, cut, cutvalue, overload). 한 대의 월패드에서만 확인했고 `mode`·`cutvalue`는 뜻을 확인하지 못해 기본으로 꺼져 있어요. 필드 표: [guide/rs485-protocol.md](./guide/rs485-protocol.md) / RS-485 energy bus only (`0x41`–`0x43`). Four read-only binary sensors per unit and circuit (mode, cut, cutvalue, overload). Confirmed on one wallpad only; what `mode` and `cutvalue` mean is not confirmed, so those two are disabled by default. Field table: [guide/rs485-protocol.en.md](./guide/rs485-protocol.en.md) |
| 외기 온도와 AI 모드 / Outside temperature and AI mode | O | RS-485 한정. 월패드가 가끔 난방 컨트롤러에 알려 주는 외기 온도(`0x42` 요청, `0xC2` 답)를 온도 센서로 보여 줘요 (AI 모드는 진단 정보에만 담아요). 한 대의 월패드에서만 확인했어요 (월패드가 보내는 값이라 날씨 센서와 몇 도 차이가 날 수 있어요). 자세한 내용: [guide/rs485-protocol.md](./guide/rs485-protocol.md) / RS-485 only. The outside temperature the wallpad now and then tells the heating controller (`0x42` request, `0xC2` reply) appears as a temperature sensor (the AI mode is kept in the diagnostics only). Confirmed on one wallpad only (the value is whatever the wallpad sends, so it can differ a little from a weather sensor). Details: [guide/rs485-protocol.en.md](./guide/rs485-protocol.en.md) |
| 객실별 온도계와 밸브 열림 시간 / Per-room thermometer and valve open time | O | 모든 연결 방식에서 사용해요(IPARK 스마트홈 2.0은 방별 온도조절기만 해당돼요). BESTIN Heating 기기 페이지에서 방마다 HA 온도 센서를 고르면 표시 온도와 듀티 사이클 제어가 월패드 대신 그 센서를 써요 (앱 경로는 월패드 온도를 정수로 내려요). 펄스 한 번의 밸브 열림 시간도 같은 페이지에서 방마다 정해요. 바꾸면 다시 불러오지 않고 바로 적용돼요. / Every connection type (on IPARK Smart Home 2.0, per-room thermostats only). Pick an HA temperature sensor per room on the BESTIN Heating device page and the displayed temperature and duty-cycle control use it instead of the wallpad (the app path floors wallpad readings to whole degrees). Each room's valve open time, the length of one pulse, is set on the same page. Changes apply at once, without a reload. |
| 외출 모드 / Away mode | O | iPark 스마트홈 앱(예전) 옵션은 상태 센서예요. IPARK 스마트홈 2.0은 경보 패널 엔티티로, 외출 설정만 할 수 있고 해제는 월패드에서 해야 해요. 베스틴 3.0은 상태만 보여 줘요. / A status sensor on the iPark Smarthome App (old) option and on BESTIN 3.0. On IPARK Smart Home 2.0 an alarm panel that can arm away; disarming is done at the wallpad. |
| 차량 입출차 / Car entries | O | IPARK 스마트홈 2.0의 차량 입출차 이벤트예요. 옵션에서 '정기 조회와 함께', '2분마다(자동화용)', '끄기' 중에서 고를 수 있어요. / Car entry events on IPARK Smart Home 2.0. In the options, read them with the regular update, every 2 minutes (for automations), or turn them off. |
| 에너지 모니터링 / Energy monitoring | O | 전기 / 가스 / 난방 / 온수 / 수도 항목에 적용돼요. iPark 스마트홈 앱 (예전) 옵션, IPARK 스마트홈 2.0, 베스틴 3.0에서 사용할 수 있어요. 항목마다 이번 달 우리 집 사용량과 단지 평균값이 생겨요. 매시 10분에 갱신되고, IPARK 스마트홈 2.0은 옵션에서 하루 한 번(0시 10분)으로 바꿀 수 있어요. 앱 옵션은 검침값이 없으면 0 대신 '-'로 표시돼요. 누적 사용량은 HA 에너지 대시보드에 추가할 수 있어요. / Electric / Gas / Heat / Hot water / Water, on the iPark Smarthome App (old) option, IPARK Smart Home 2.0 and BESTIN 3.0. Each gets this month's usage for your home and the complex average. Refreshed at 10 minutes past each hour; on IPARK Smart Home 2.0 the options can switch it to once a day (00:10). On the app option, a dash instead of a false 0 when no reading is published. Cumulative totals can be added to the HA Energy dashboard. |
| 난방 프리셋 / Heating presets | O | 모든 연결 방식의 온도조절기(IPARK 스마트홈 2.0은 방별 온도조절기만 해당)는 월패드 제어, 듀티 사이클, 외출, 동파 방지 기능이 객실별로 적용돼요. 듀티 사이클은 정한 목표 온도까지 슬로우 듀티 사이클(시간 비례 제어)로 데워요. 펄스는 난방을 켜고 끄기만 하니까, 듀티 사이클을 사용하는 방은 월패드 설정 온도를 HA가 멈췄을 때 유지할 온도로 맞춰 두세요. 방별 온도조절기가 없는 2.0 단지는 표준 프리셋(Comfort / Eco / Sleep / Away / Vacation / Frost / Boost)이 설정 온도만 변경해요. / On every connection type (on IPARK Smart Home 2.0, per-room thermostats only): Wall unit / Duty cycle / Away / Frost, per room. Duty cycle heats to the target you set with a software slow duty cycle (time-proportional control). Pulses send only on and off, so set a duty-cycled room's wallpad to the temperature it should hold if HA stops. 2.0 homes without per-room thermostats keep the standard presets (Comfort / Eco / Sleep / Away / Vacation / Frost / Boost), which just change the setpoint. |
| RS-485 연결 복구 / RS-485 connection recovery | O | 연결이 끊기면 다시 연결하고, 어긋난 데이터 뒤에는 다음 패킷을 다시 찾아요. / Reconnects after a drop, and finds the next packet after bad data. |
| 야간 절약 / Night setback | O | 모든 연결 방식에서 사용해요(IPARK 스마트홈 2.0은 방별 온도조절기만 해당돼요). BESTIN Heating 기기 페이지에서 기능을 켜고 시간당 펄스 횟수와 시작 및 종료 시각(기본 시간당 1번, 00:00~05:00)을 설정해요. 설정한 시간 동안 듀티 사이클 프리셋인 모든 방은 펄스를 해당 횟수까지만 보내요. 목표 온도는 그대로 유지돼요. 월패드 제어, 외출, 동파 방지 프리셋인 방은 바뀌지 않아요. / Every connection type (on IPARK Smart Home 2.0, per-room thermostats only). Turn it on and set the pulses per hour, start and stop (default once an hour, 00:00 to 05:00) on the BESTIN Heating device page. During that time every room on the Duty cycle preset pulses at most that many times an hour; the target stays as it is. Rooms on Wall unit, Away or Frost are not changed. 방마다 다른 횟수를 주거나 야간 절약에서 뺄 수도 있어요(온도조절기 기기 페이지). / Each room can also get its own count or be left out (thermostat device page). |
| 부스트 / Boost | O | 듀티 사이클 방마다 부스트 스위치가 있어요. 정해 둔 시간(기본 60분) 동안 방을 가장 빠르게 데운 뒤 자동으로 꺼져요. / Each duty-cycle room has a boost switch: the fastest heating for a set time (60 min by default), then it turns itself off. |
| 바닥 유지 / Slab upkeep | O | 방이 목표 온도보다 조금 따뜻해도 정한 간격마다 펄스를 한 번 보내서 바닥이 식지 않게 해요. 기본은 꺼져 있고, BESTIN Heating 기기 페이지에서 켜요. / Sends a pulse at least once per set interval even while a room is slightly above its target, so the floor doesn't go cold. Off by default; turn it on on the BESTIN Heating device page. |
| 에어컨, 전동커튼, 전동루버, 각방 환기 / Air conditioners, curtains, louver, multi-room ventilation | O | 베스틴 3.0에서만 지원해요. 기기마다 사용할 수 있는 기능은 [guide/bestin3.md](./guide/bestin3.md)를 보세요. / BESTIN 3.0 only. See [guide/bestin3.md](./guide/bestin3.md) for what works on each. |
| HA 자동화 Blueprints | O | 휴가 일정 / 외출 자동 감지 / 차량 귀가 조명. `blueprints/automation/bestin/`의 YAML을 한 번 임포트하면 HA UI에서 객실·시각·조명 등을 채워 쓸 수 있어요. / Importable blueprints (vacation window, away-when-empty, lights on when the car comes home) under `blueprints/automation/bestin/`. |
| 단지 서버 부하 감소·장애 대응 / Server load and outages | O | iPark 스마트홈 앱 옵션: 난방은 방마다 켜진 방은 5분, 꺼진 방은 30분, 그 외 장치는 60초마다 조회하고, 세대에 없는 장치는 조회 빈도를 줄여요. 서버 장애 때는 5분마다 다시 시도하고 HA 알림을 띄워요. IPARK 스마트홈 2.0은 요청이 너무 많으면 서버 관리자가 계정을 차단할 수 있어서, 난방은 켜진 방은 30분, 꺼진 방과 방 센서로 듀티 사이클 중인 방은 2시간마다 조회해요. 그 외 장치는 스캔 간격(기본 60분)마다 조회하고, 옵션에서 고른 기기만 더 자주 읽어요. 엔티티를 모두 사용 안 함으로 바꾼 기기는 읽지 않아요. 쓰지 않는 엔티티는 사용 안 함으로 바꾸는 것을 권장해요. 조회 간격을 짧게 바꾸면 서버 요청이 늘어나 계정이 차단될 수 있으니 신중하게 정해 주세요. '지금 새로 읽기' 버튼을 누르면 기기를 바로 한 번씩 읽어요(5분에 한 번). 서버가 거절하면 잠시 모든 요청을 멈춰요. 한 번도 응답하지 않은 장치는 1시간에 한 번만 다시 조회해요. / iPark Smarthome App option: thermostats are polled room by room, every 5 min for a room that is on and every 30 min for one that is off, other devices every 60 s, and devices the home doesn't have are backed off. During a server outage it retries every 5 min and raises an HA notification. IPARK Smart Home 2.0: too many requests can get an account blocked by the server's administrators, so thermostats are read every 30 min for a room that is on and every 2 hours for one that is off or duty-cycled on a room sensor, other devices once per scan interval (60 min by default), and only devices picked in the options more often. A device whose entities are all disabled is not read. We recommend disabling the entities you don't use. A shorter polling interval adds server requests and can get the account blocked, so change it carefully. The "Refresh now" button reads the devices once right away (at most every 5 minutes). If the server refuses, every request pauses for a while. A device that has never answered is retried only once an hour. |

- 추가 기기·속성이 필요하면 [이슈](https://github.com/dlxmax/ha-bestin-fork/issues)를 등록해 주세요. / *Open an [issue](https://github.com/dlxmax/ha-bestin-fork/issues) if your household has devices not in the table above.*

## 문제 신고 / Reporting a problem

1. **설정 > 기기 및 서비스 > BESTIN > ⚙ (톱니바퀴) > 문제 신고**를 고르고, 무엇이 안 되는지 적으세요 (비워 둬도 돼요).  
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

## 기여 / Contributing

- 베스틴 3.0은 한 단지에서 기본 동작을 확인했어요. 휴대폰 방식 로그인과 전동커튼, 전동루버, 공동현관은 아직 실제 단지에서 확인하지 못했어요. 시리얼 (USB-to-485) 통신도 아직 시험해 보지 않았어요. / *BESTIN 3.0's basic functions are confirmed in one complex. Phone-style login, curtains, the louver and lobby doors are not yet confirmed in a real one. Serial (USB-to-485) communication is not tested yet either.*
- 로컬 RS-485 수정 중 일부는 다른 포크에서 가져온 것이라 ([ABOUT.md](./ABOUT.md#감사의-말--acknowledgments) 참고), 이 포크 작성자의 월패드 (RS-422)에서는 시험할 수 없어요. RS-485를 쓰시는 분들이 결과를 알려 주시면 정말 도움이 돼요. / *Some local RS-485 fixes come from other forks (see [ABOUT.md](./ABOUT.md#감사의-말--acknowledgments)) and can't be tested on this fork author's RS-422 wallpad. Reports from RS-485 users are welcome.*
- **[Pull request](https://github.com/dlxmax/ha-bestin-fork/pulls) 환영해요.** 버그 수정, 새 기기, 다른 단지에서 시험한 결과 모두 좋아요. / ***[Pull requests](https://github.com/dlxmax/ha-bestin-fork/pulls) welcome.** Bug fixes, new devices and test results from other complexes are all useful.*
- Pull request를 보내면, 그 변경을 이 프로젝트에 넣어 배포하는 데 동의한 것으로 봐요. / *By opening a pull request, you agree that your change may be included and distributed in this project.*
- 이 통합을 쓰다가 생긴 문제는 책임지지 않아요. / *Use at your own risk; no warranty is provided.*
