# BESTIN

> 한국 BESTIN / 현대 IPARK 월패드용 Home Assistant 커스텀 컴포넌트.  
> *Home Assistant custom component for Korean BESTIN / Hyundai IPARK wallpads.*

이 저장소는 [원본 `lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin)을 포크해서 새 기능을 추가하고 버그를 고치며 계속 개발하고 있어요. 자세한 프로젝트 소개는 [ABOUT.md](./ABOUT.md)를 보세요.  
*This repo forks [the upstream `lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin) and keeps developing it, with new features and fixes. See [ABOUT.md](./ABOUT.md) for the full project overview.*

## 목차 / Contents

- [프로젝트 소개 / About](#프로젝트-소개--about)
- [개발 현황 / Development status](#개발-현황--development-status)
- [어떤 방식을 선택해야 하나요? / Which method should I pick?](#어떤-방식을-선택해야-하나요--which-method-should-i-pick)
- [설치 / Installation](#설치--installation)
- [준비 / Prerequisites (RS-485 only)](#준비--prerequisites-rs-485-only)
- [기능 / Features](#기능--features)
- [문제 신고 / Reporting a problem](#문제-신고--reporting-a-problem)
- [기여 / Contributing](#기여--contributing)

## 프로젝트 소개 / About

BESTIN / HDC IPARK 월패드를 Home Assistant에 연결해요. 스마트홈 1.0과 2.0, 베스틴 3.0(아이파크홈), 로컬 RS-485, 예전 iPark 스마트홈 앱을 지원해요.  
*Connects BESTIN / HDC IPARK wallpads to Home Assistant. Supports Smart Home 1.0 and 2.0, BESTIN 3.0 (아이파크홈), local RS-485 and the old iPark Smarthome app.*

## 개발 현황 / Development status

원본 [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin)의 개발이 v1.1.9 이후로 중단되어, 이 포크 [`dlxmax/ha-bestin-fork`](https://github.com/dlxmax/ha-bestin-fork)가 이어서 개발하고 있어요. 버그를 고칠 뿐만 아니라 새 기능도 계속 추가해요. 베스틴 3.0과 예전 iPark 앱 연결, 난방 듀티 사이클이 이 포크에서 추가한 기능이에요. 버전별 변경 내용은 [Releases](https://github.com/dlxmax/ha-bestin-fork/releases)에서 볼 수 있어요.  
*Upstream [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin) development stopped after v1.1.9. This fork [`dlxmax/ha-bestin-fork`](https://github.com/dlxmax/ha-bestin-fork) carries on development, adding new features as well as fixing bugs. BESTIN 3.0, the old iPark app connection and the heating duty cycle were all added here. See [Releases](https://github.com/dlxmax/ha-bestin-fork/releases) for what changed in each version.*

- **스마트홈 2.0**: 이 통합을 관리하는 개발자의 집에서 사용하고 있어서, 새 기능이 가장 먼저 추가돼요.  
  ***Smart Home 2.0**: used in the maintainer's own home, so new features land here first.*
- **베스틴 3.0**: 한 단지에서 기본 동작을 확인했어요. 휴대폰 방식 로그인과 전동커튼, 전동루버, 공동현관은 아직 실제 단지에서 확인하지 못했어요. 사용해 보셨다면 결과를 [이슈](https://github.com/dlxmax/ha-bestin-fork/issues)로 알려 주세요.  
  ***BESTIN 3.0**: the basic functions are confirmed in one complex. Phone-style login, curtains, the louver and lobby doors are not yet confirmed in a real one. If you try them, please [tell us](https://github.com/dlxmax/ha-bestin-fork/issues) how it went.*
- **RS-485, 예전 iPark 앱**: 개발자가 직접 시험할 수 없어서, 사용자가 알려 주신 내용을 바탕으로 수정해요.  
  ***RS-485 and the old iPark app**: the maintainer can't test these directly, so fixes rely on user reports.*

## 어떤 방식을 선택해야 하나요? / Which method should I pick?

지금 사용하는 앱의 이름을 보고 고르세요.  
*Go by the name of the app you use now.*

| 사용하는 앱 / Your app | 방식 / Method | 가이드 / Guide |
|---|---|---|
| 아이파크 스마트홈 2.0, 또는 1.0 앱<br>*iPark Smart Home 2.0, or the 1.0 app* | **IPARK 스마트홈 연동 / IPARK Smart Home integration**<br>2.0은 앱 아이디와 비밀번호로 로그인해요.<br>*2.0 logs in with your app ID and password.* | [center.md](./guide/center.md) |
| 베스틴스마트홈3.0, 아이파크홈 | **베스틴 3.0 / 아이파크홈 앱 / BESTIN 3.0 / 아이파크홈 app**<br>기기의 상태가 바뀌면 바로 반영돼요. 단지에 따라서는 앱을 쓰지 않는 가족의 아이디가 필요해요.<br>*Device changes arrive right away. Some complexes need the ID of a household member who doesn't use the app.* | [bestin3.md](./guide/bestin3.md) |
| 예전 iPark 스마트홈 (안드로이드)<br>*Old iPark Smarthome (Android)* | **iPark 스마트홈 앱 (예전) / iPark Smarthome App (old)**<br>HDC가 이 서버를 2.0으로 옮기거나 닫고 있어요.<br>*HDC is moving these servers to 2.0 or shutting them down.* | [iparkapp.md](./guide/iparkapp.md) |
| 앱 없이 직접 연결<br>*No app, wired directly* | **로컬 RS-485 / Local RS-485**<br>인터넷과 서버가 필요 없는 대신, 월패드 선에 연결할 어댑터가 필요해요.<br>*No internet or server, but you need an adapter wired to the wallpad line.* | [install.md](./guide/install.md) |

잘 모르겠으면 **IPARK 스마트홈 연동**의 2.0부터 시도해 보세요.  
*If unsure, try version 2.0 of the **IPARK Smart Home integration** first.*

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

아래 준비물은 **로컬 RS-485** 방식에만 필요해요. 스마트홈 1.0과 2.0, 베스틴 3.0, 예전 iPark 앱 방식은 하드웨어가 필요 없어요.  
*Only the **local RS-485** method needs the items below. Smart Home 1.0 and 2.0, BESTIN 3.0 and the old iPark app need no hardware.*

- EW11 또는 USB-to-485 컨버터 2개 (게이트웨이 없는 일체형 세대는 1개면 돼요). / *2× EW11 or USB-to-485 converters (1× is enough for gateway-less units).*
- 라인을 확보하고 게이트웨이 타입을 확인하세요 (게이트웨이가 있는 세대인지, 월패드 뒤쪽 라인에 직접 꽂는지). / *Confirm wiring and gateway type (with-gateway vs. plug into the line behind the wallpad).*
- 어댑터 설치는 [guide/install.md](./guide/install.md)를 보세요. / *Adapter setup in [install guide](./guide/install.md).*
  - 연결이 잘 됐는지는 시리얼 포트 모니터로 확인하세요. BESTIN 월패드의 프레임은 `02`로 시작해요. [예시](./guide/packet_dump.txt). / *Verify the link with a serial port monitor. BESTIN frames start with `02`. See [sample data](./guide/packet_dump.txt).*
  - 디밍 세대는 [디밍 예시](./guide/dimming_packet_dump.txt)를 보세요. / *For dimming-light households, see the [dimming sample](./guide/dimming_packet_dump.txt).*
  - 패킷을 직접 읽어야 한다면 [RS-485 프로토콜 안내서](./guide/rs485-protocol.md)를 보세요. / *To read packets yourself, see the [RS-485 protocol primer](./guide/rs485-protocol.en.md).*

## 기능 / Features

![추가된 기기](./images/added_devices.png)

단지와 연결 방식에 따라 지원하는 기기가 달라요. 월패드나 단지 서버가 알려 주는 기기만 생겨요.  
*What you get depends on your complex and connection method. Only devices the wallpad or complex server reports appear.*

### 기기 / Devices

| 기기 / Device | 지원 내용 / What works |
|---|---|
| 조명 / Lights | 켜기, 끄기, 디밍, 색온도 / On, off, dimming, color temperature |
| 콘센트 / Outlets | 켜기, 끄기, 실시간 사용량, 대기전력 자동 차단 / On, off, live usage, standby auto-cutoff |
| 난방 / Heating | 방별 온도조절기. 설정 온도는 0.5°C 단위이고, 예전 iPark 앱은 1°C 단위, 스마트홈 2.0은 단지가 허용하는 단위예요. 듀티 사이클을 쓰는 방은 모두 0.5°C 단위예요. / A thermostat per room. Setpoints move in 0.5 °C steps, 1 °C on the old iPark app, or whatever step the complex accepts on Smart Home 2.0. Duty-cycled rooms always use 0.5 °C steps. |
| 환기 / Ventilation | 풍량 조절, 자연 환기(RS-485) / Fan speeds, natural ventilation (RS-485) |
| 가스 밸브 / Gas valve | 닫기 전용 / Close only |
| 도어락 / Door lock | 스마트홈 2.0은 잠그기만 할 수 있고, 1.0과 예전 iPark 앱은 상태만 보여 줘요. RS-485는 스위치예요. 베스틴 3.0은 지원하지 않아요. / Lock only on Smart Home 2.0, status only on 1.0 and the old iPark app, a switch on RS-485. Not on BESTIN 3.0. |
| 외출 모드 / Away mode | 스마트홈 2.0은 외출 설정만 할 수 있고, 해제는 월패드에서 해요. 베스틴 3.0과 예전 iPark 앱은 상태만 보여 줘요. / Smart Home 2.0 can arm away; disarm at the wallpad. Status only on BESTIN 3.0 and the old iPark app. |
| 엘리베이터 호출, 공동현관 / Elevator call, lobby doors | 스마트홈 2.0, 베스틴 3.0 / Smart Home 2.0 and BESTIN 3.0 |
| 차량 입출차 / Car entries | 스마트홈 2.0 / Smart Home 2.0 |
| 에너지 사용량 / Energy use | 전기, 가스, 난방, 온수, 수도의 이번 달 사용량과 평균(스마트홈 2.0, 베스틴 3.0, 예전 iPark 앱). RS-485는 HEMS의 실시간 사용량과 누적 사용량을 보여 줘요. 우리 집 사용량은 HA 에너지 대시보드에 추가할 수 있어요. / This month's electricity, gas, heating, hot water and water, with averages (Smart Home 2.0, BESTIN 3.0, old iPark app). RS-485 shows live and total use from HEMS. Your home's use can be added to the HA Energy dashboard. |
| 시스템 에어컨, 전동커튼, 전동루버, 각방 환기 / Air conditioners, curtains, louver, multi-room ventilation | [베스틴 3.0](./guide/bestin3.md#지원하는-기기--supported-devices) / [BESTIN 3.0](./guide/bestin3.md#지원하는-기기--supported-devices) |
| 난방 컨트롤러 사양, 외기 온도, 대기전력 차단 장치 / Heating controller info, outside temperature, standby cut-off units | RS-485. 월패드 한 대에서만 확인했어요. 자세한 내용은 [프로토콜 안내서](./guide/rs485-protocol.md)에 있어요. / RS-485. Confirmed on one wallpad only; details in the [protocol primer](./guide/rs485-protocol.en.md). |

### 난방 제어 / Heating control

모든 연결 방식에서 사용할 수 있어요(스마트홈 2.0은 방별 온도조절기만 해당돼요). 설정은 **BESTIN Heating** 기기 페이지에 있고, 자세한 설명은 [듀티 사이클 가이드](./guide/iparkapp.md#슬로우-듀티-사이클-제어--slow-duty-cycle-control)에 있어요.  
*Works on every connection method (on Smart Home 2.0, per-room thermostats only). The settings are on the **BESTIN Heating** device page; the [duty cycle guide](./guide/iparkapp.md#슬로우-듀티-사이클-제어--slow-duty-cycle-control) explains them.*

- **듀티 사이클**: 밸브를 짧게 열고 쉬기를 반복해서 방을 목표 온도로 맞춰요. 월패드 제어, 외출, 동파 방지 프리셋도 있어요.  
  ***Duty cycle**: opens the valve in short pulses with rests in between to reach the target. There are also Wall unit, Away and Frost presets.*
- **방별 온도계**: 월패드 대신 HA 온도 센서를 방마다 선택할 수 있어요.  
  ***Room thermometers**: pick an HA temperature sensor per room to use instead of the wallpad's.*
- **야간 절약**: 정해 둔 시간대에 펄스 횟수를 줄여요.  
  ***Night setback**: fewer pulses during the hours you set.*
- **부스트**: 정해 둔 시간 동안 방을 가장 빠르게 데워요.  
  ***Boost**: heats a room as fast as it can for a set time.*
- **바닥 유지**: 방이 따뜻해도 가끔 펄스를 보내서 바닥이 식지 않게 해요. 기본은 꺼져 있어요.  
  ***Slab upkeep**: an occasional pulse even while the room is warm, so the floor doesn't go cold. Off by default.*

### 자동화 Blueprint / Automation blueprints

[휴가 일정, 외출 자동 감지](./guide/iparkapp.md#자동화--automations-blueprints)와 [차량 귀가 조명](./guide/center.md#차량-입출차--car-entries) Blueprint가 있어요.  
*There are blueprints for [a vacation window, away when the home is empty](./guide/iparkapp.md#자동화--automations-blueprints) and [lights on when the car comes home](./guide/center.md#차량-입출차--car-entries).*

### 스마트홈 2.0의 요청 수 / Requests on Smart Home 2.0

**요청이 너무 많으면 서버 관리자가 계정을 차단할 수 있어요.** 쓰지 않는 엔티티는 사용 안 함으로 바꾸고, 조회 간격을 줄일 때는 신중하게 정하세요. 읽는 간격은 [스마트홈 가이드](./guide/center.md#조회와-요청-수--reads-and-requests)에 정리되어 있어요.  
***Too many requests can get an account blocked by the server's administrators.** Disable the entities you don't use, and be careful about shortening the polling interval. The [Smart Home guide](./guide/center.md#조회와-요청-수--reads-and-requests) lists how often things are read.*

표에 없는 기기가 있다면 [이슈](https://github.com/dlxmax/ha-bestin-fork/issues)를 등록해 주세요.  
*If your home has a device not in the table, open an [issue](https://github.com/dlxmax/ha-bestin-fork/issues).*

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

- **[Pull request](https://github.com/dlxmax/ha-bestin-fork/pulls)를 환영해요.** 버그 수정, 새 기기, 다른 단지에서 시험한 결과가 모두 도움이 돼요. / ***[Pull requests](https://github.com/dlxmax/ha-bestin-fork/pulls) welcome.** Bug fixes, new devices and test results from other complexes all help.*
- RS-485 수정 중 일부는 [다른 포크](./ABOUT.md#감사의-말--acknowledgments)에서 가져왔어요. 시리얼(USB-to-485) 연결은 아직 시험하지 못했으니, 사용해 보셨다면 결과를 알려 주세요. / *Some RS-485 fixes come from [other forks](./ABOUT.md#감사의-말--acknowledgments). Serial (USB-to-485) connections are untested, so reports are welcome.*
- Pull request를 보내면, 그 변경을 이 프로젝트에 넣어 배포하는 데 동의한 것으로 봐요. / *By opening a pull request, you agree that your change may be included and distributed in this project.*
- 이 통합을 사용하다가 생긴 문제는 책임지지 않아요. / *Use at your own risk; no warranty is provided.*
