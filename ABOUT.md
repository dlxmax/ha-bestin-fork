# 프로젝트 소개 / About

**ha-bestin-fork**는 한국 BESTIN / HDC IPARK 월패드를 [Home Assistant](https://www.home-assistant.io/)에 연결하는 커스텀 컴포넌트예요. 연결 방식은 네 가지가 있고, 단지와 환경에 맞는 것을 고르면 돼요.  
*ha-bestin-fork is a Home Assistant custom component for Korean BESTIN / HDC IPARK wallpads. There are four connection methods; pick the one that fits your complex and setup.*

## 방식 비교 / Method comparison

| 방식 / Method | 무엇을 하는가 / What it does | 장점 / Pros | 단점 / Cons |
|---|---|---|---|
| **IPARK 스마트홈 연동 / IPARK Smart Home integration** | 아이파크 스마트홈 앱이 사용하는 단지 서버와 통신해요(1.0 / 2.0).<br>*Talks to the complex server the iPark Smart Home app uses (1.0 / 2.0).* | 하드웨어가 필요 없어요. 2.0 버전은 앱 아이디와 비밀번호로 로그인해요.<br>*No hardware; 2.0 logs in with your app ID and password.* | 단지 서버가 정상 작동하고 있어야 해요. 서버가 기기를 읽지 못하면 해당 기기는 갱신되지 않아요.<br>*Needs the complex server online; a device the server can't read doesn't update.* |
| **베스틴 3.0 / 아이파크홈 앱 / BESTIN 3.0 / 아이파크홈 app** | 베스틴스마트홈3.0 앱이나 아이파크홈 앱을 쓰는 단지에서, 공식 앱과 같은 방식으로 HDC 3.0 서버에 로그인하고 기기 변화를 MQTT로 받아요.<br>*For complexes that use the 베스틴스마트홈3.0 or 아이파크홈 app. Signs in to the HDC 3.0 server the way the official apps do and receives device changes over MQTT.* | 태블릿 방식으로 로그인하면 휴대폰 앱은 로그아웃되지 않아요.<br>*Signs in as a tablet where the complex allows it, so the phone app stays logged in.* | 태블릿을 받지 않는 단지는 휴대폰 방식으로 로그인해서 앱을 쓰지 않는 가족의 아이디가 필요해요. 차량 입출차와 도어락은 아직 없어요. 휴대폰 방식 로그인과 전동커튼, 전동루버, 공동현관은 아직 실제 단지에서 확인하지 못했어요.<br>*Where the complex takes no tablets, it signs in as a phone and needs the ID of a household member who doesn't use the app. Car entries and the door lock are not available yet. Phone-style login, curtains, the louver and lobby doors are not yet confirmed in a real complex.* |
| **로컬 RS-485 / Local RS-485** | 월패드 뒷면에 있는 선에 EW11이나 USB-RS485 어댑터로 직접 연결해요.<br>*Taps the wallpad line directly with an EW11 or a USB-to-RS-485 adapter.* | 인터넷이나 서버가 필요 없어요.<br>*No internet or server needed.* | 하드웨어가 필요해요. RS-422 방식을 사용하는 구형 월패드는 신호를 해석하지 못해요.<br>*Needs hardware; older RS-422 wallpads can't be parsed.* |
| **iPark 스마트홈 앱 (예전) / iPark Smarthome App (old)** | 과거 안드로이드용 iPark 스마트홈 앱과 같은 방식으로 단지 서버와 통신해요.<br>*Talks to the complex server the same way the old Android iPark Smarthome app does.* | 단지 이름만 고르면 돼요.<br>*Just pick your complex by name.* | 이전 앱 서버를 아직 사용하는 구형 단지에서만 작동해요. HDC에서 이러한 서버를 2.0 버전으로 이전하거나 폐쇄하고 있어요.<br>*Only works in older complexes still on the old app server; HDC is moving these to 2.0 or shutting them down.* |

## 개발 현황 / Development status

원본 [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin)의 개발이 v1.1.9 이후로 중단되어, 이 포크가 이어서 개발하고 있어요. 버그를 고칠 뿐만 아니라 새 기능도 계속 추가해요. 베스틴 3.0과 예전 iPark 앱 연결, 난방 듀티 사이클이 이 포크에서 추가한 기능이에요. 버전별 변경 내용은 [Releases](https://github.com/dlxmax/ha-bestin-fork/releases)에서 볼 수 있어요.  
*Upstream [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin) development stopped after v1.1.9. This fork carries on development, adding new features as well as fixing bugs. BESTIN 3.0, the old iPark app connection and the heating duty cycle were all added here. See [Releases](https://github.com/dlxmax/ha-bestin-fork/releases) for what changed in each version.*

## 지원 기기 / Supported devices

거실 조명, 각실 조명, 콘센트(대기전력 자동차단 포함), 난방(방마다, 프리셋 포함. 로컬 RS-485는 난방 중 / 대기 상태도 표시), 가스밸브(닫기 전용), 환기(속도 포함), 외출 모드, 도어락(RS-485는 스위치, 클라우드 1.0은 상태 센서, 2.0은 잠그기만 되는 잠금 엔티티), 에너지 사용량(전기 / 수도 / 가스 / 온수 / 난방, 평균값 포함), 엘리베이터 호출과 공동현관 열기(단지에서 지원할 때). 베스틴 3.0에서는 시스템 에어컨, 전동커튼, 전동루버, 각방 환기도 지원하고, 도어락은 지원하지 않아요.  
*Living-room lights, per-room lights, outlets (with standby cutoff), per-room heating with presets (local RS-485 also shows heating or idle), gas valve (close-only), ventilation (with speeds), away mode, door lock (a switch on RS-485, a status sensor on cloud 1.0, a lock-only lock entity on 2.0), energy use (electricity / water / gas / hot water / heating, with averages), elevator call and lobby door opening (where the complex supports them). BESTIN 3.0 adds system air conditioners, curtains, the louver and multi-room ventilation, and has no door lock.*

## 다국어 지원 / Localisation

이 통합과 모든 문서는 한국어와 영어를 함께 지원해요 (한국어 먼저).  
*The integration and all documentation are bilingual: Korean first, English second.*

## 라이선스 / License

이 포크는 [Apache License 2.0](./LICENSE)을 따라요. 원본 [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin)은 처음부터 Apache-2.0으로 배포됐고, 2026-02에 원본 저장소에서 라이선스 파일만 지워졌어요. 이 포크의 원본 코드는 모두 그 전에 배포된 버전에서 왔어요. 출처는 [NOTICE](./NOTICE)를 보세요.  
*This fork is under the [Apache License 2.0](./LICENSE). The upstream [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin) was released under Apache-2.0 from its first commit; in 2026-02 only the license file was removed upstream. All upstream code in this fork comes from versions released before that. See [NOTICE](./NOTICE) for attribution.*

## 감사의 말 / Acknowledgments

- [@lunDreame](https://github.com/lunDreame): 원본 통합 작성자.<br>*Original integration author.*
- [@laz-](https://github.com/laz-): [포크](https://github.com/laz-/ha-bestin)에서 RS-485 연결이 끊긴 뒤 다시 연결하지 않던 문제, 두 번째 가스 밸브 (0x32), 온도조절기 켜기/끄기 등을 찾아 고쳤고, 이 포크가 그 수정을 가져왔어요. 명령 대기열과 어댑터 연결 수정, RS-485 프로토콜 안내서도 보내 줬어요.<br>*Found and fixed, in [their fork](https://github.com/laz-/ha-bestin), the RS-485 connection that never came back after a drop, the second gas valve (0x32), thermostat turn on/off and more; this fork takes those fixes. Also contributed the command queue and adapter connection fixes and the RS-485 protocol primer.*
- [@pjb5592](https://github.com/pjb5592): [포크](https://github.com/pjb5592/ha-bestin)에서 로컬 환기 팬 속도 오류, 밝기 조절이 없는 Gen2 조명이 나타나지 않던 문제 등을 찾아 고쳤고, 이 포크가 그 수정을 가져왔어요.<br>*Found and fixed, in [their fork](https://github.com/pjb5592/ha-bestin), a crash reading the local ventilation fan speed, Gen2 lights without dimming that never appeared, and more; this fork takes those fixes.*
- [@Kevrik](https://github.com/Kevrik): [포크](https://github.com/Kevrik/ha-bestin)에 실제 가스 밸브 패킷을 남겨 줬고, 이 포크의 테스트가 그 패킷을 써요.<br>*Shared real gas valve packet captures in [their fork](https://github.com/Kevrik/ha-bestin); this fork's tests use them.*
- [@Camblin](https://github.com/Camblin): [포크](https://github.com/Camblin/ha-bestin)에서 로컬 온도조절기 상태 비트를 해석했고, 이 포크는 그걸로 난방 중 / 대기 상태를 보여 줘요.<br>*Decoded the local thermostat status bits in [their fork](https://github.com/Camblin/ha-bestin); this fork uses them to show heating or idle.*
- [@siisee11](https://github.com/siisee11): [포크](https://github.com/siisee11/ha-bestin)에서 RS-485 소켓 데이터가 어긋났을 때 다음 패킷을 다시 찾도록 고쳤고, 이 포크가 그 수정을 가져왔어요.<br>*Fixed, in [their fork](https://github.com/siisee11/ha-bestin), RS-485 socket reads so they find the next packet after bad data; this fork takes that fix.*
- [Mobiletalk](https://play.google.com/store/apps/details?id=com.mobiletalk.iparkhomenet): 안드로이드 iPark 스마트홈 앱 개발사 (이 통합은 앱의 호출 패턴을 분석해서 만들었어요).<br>*Developer of the Android iPark Smarthome app (whose call pattern this fork mirrors).*

## 더 알아보기 / Learn more

- [README.md](./README.md): 설치 / 설정 / 문제 신고 / *install, setup, reporting a problem*
- [guide/center.md](./guide/center.md): IPARK 스마트홈 연동 (1.0 / 2.0) / *IPARK Smart Home integration (1.0 / 2.0)*
- [guide/bestin3.md](./guide/bestin3.md): 베스틴 3.0 / 아이파크홈 앱 / *BESTIN 3.0 / 아이파크홈 app*
- [guide/iparkapp.md](./guide/iparkapp.md): iPark 스마트홈 앱 (예전) / *iPark Smarthome App (old)*
- [guide/install.md](./guide/install.md): RS-485 어댑터 설치 / *RS-485 adapter install*
- [guide/rs485-protocol.md](./guide/rs485-protocol.md): RS-485 프로토콜 안내서 / *RS-485 protocol primer ([English](./guide/rs485-protocol.en.md))*
