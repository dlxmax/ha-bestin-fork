# 프로젝트 소개 / About

**ha-bestin-fork**는 한국 BESTIN / 현대 IPARK 월패드를 [Home Assistant](https://www.home-assistant.io/)에 연동하는 커스텀 컴포넌트예요. 이 포크는 같은 단지에서도 동작하지 않던 기존 두 가지 방식을 보완하려고 세 번째 옵션을 추가해요.  
*ha-bestin-fork is a Home Assistant custom component for the Korean BESTIN / Hyundai IPARK wallpads. This fork adds a third gateway option that fills the gap when the two existing methods don't work in a given complex.*

## 한 줄 요약 / One-line summary

월패드 → Home Assistant. 세 가지 연결 방식 중 본인 단지에 맞는 것을 고를 수 있어요.  
*Wallpad → Home Assistant. Pick whichever of the three connection methods works in your complex.*

## 방식 비교 / Method comparison

| 방식 / Method | 무엇을 하는가 / What it does | 장점 / Pros | 단점 / Cons |
|---|---|---|---|
| **로컬 RS-485 / Local RS-485** | 월패드 후면 라인을 EW11 또는 USB-RS485 어댑터로 직접 연결.<br>*Direct line tap with EW11 or a USB-to-RS-485 adapter.* | 인터넷 / 단지 서버 의존 없음<br>*Zero internet / server dependency* | 하드웨어 필요 · RS-422 구형 월패드는 신호 해석 불가 · 시리얼은 미테스트<br>*Needs hardware; older RS-422 wallpads can't be parsed; serial untested* |
| **IPARK 스마트홈 클라우드 / IPARK Smart Home cloud** | 현대 클라우드 (`center.hdc-smart.com`)와 통신 (Smart Home v1 / v2).<br>*Talks to the official cloud (`center.hdc-smart.com`).* | 하드웨어 불필요 · 신축·중형 단지에서 안정적<br>*No hardware; stable on newer complexes* | UUID 등록 절차 복잡 · 일부 구형 단지에서 무반응<br>*UUID registration is fiddly; unresponsive on some older complexes* |
| **iPark 스마트홈 앱 / iPark Smarthome App** | 단지 중앙 서버와 안드로이드 앱과 동일한 방식으로 통신.<br>*Talks to the apartment complex's central server the same way the Android app does.* | 토큰 복사 불필요 · 단지 이름만으로 설정 · 웹사이트 제어가 무반응이던 가정에서도 동작<br>*No token; pick the complex by name; works where the website-controls silently fail* | 단지 중앙 서버가 살아 있어야 함<br>*Requires the complex's central server to be online* |

## 유지보수 현황 / Maintenance status

원본 [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin)의 작업이 v1.1.9 이후로 중단되어, 이 포크가 유지보수를 이어받았어요. 버전별 변경 내용은 [Releases](https://github.com/dlxmax/ha-bestin-fork/releases)에서 볼 수 있어요.  
*Upstream [`lunDreame/ha-bestin`](https://github.com/lunDreame/ha-bestin) development stopped after v1.1.9. This fork has taken over maintenance. See [Releases](https://github.com/dlxmax/ha-bestin-fork/releases) for what changed in each version.*

## 왜 만들었는가 / Why this exists

이 포크 작성자의 집에서는 기존 두 방식이 모두 동작하지 않았어요. 월패드는 RS-422 라인을 사용해 RS-485 어댑터로 신호 해석이 어려웠고, 단지 웹사이트의 제어 명령은 응답 없이 사라졌어요. 그런데 같은 서버에 안드로이드 [iPark 스마트홈 앱](https://play.google.com/store/apps/details?id=com.mobiletalk.iparkhomenet)을 쓰면 잘 동작했어요. 앱을 정적 분석한 결과, 앱은 웹사이트와 같은 URL을 호출하지만 두 가지 핵심 차이가 있었어요. 정확한 PHP 경로 (`/webapp/data/...`)와 필수 AJAX 헤더 (`X-Requested-With: XMLHttpRequest`)예요. 헤더가 없으면 서버는 바로 `result="timeout"` 더미 응답을 돌려보내요. 웹사이트가 무반응이었던 직접적인 원인이에요. 이 새 옵션은 두 차이를 그대로 반영해요.  
*Both existing methods failed in this fork author's home — the wallpad uses RS-422 (older than RS-485) so adapters couldn't parse it cleanly, and the apartment-complex website silently dropped every control command. The Android iPark Smarthome app worked fine on the same server. Static analysis of the APK revealed the app makes near-identical calls to the website but with two critical differences: the correct PHP path (`/webapp/data/...`) and the mandatory `X-Requested-With: XMLHttpRequest` header. Without that header the server short-circuits with a stub `result="timeout"` — the direct cause of the website's silent failures. The new option mirrors both differences faithfully.*

## 지원 기기 / Supported devices

거실 조명, 각실 조명, 콘센트 (대기전력 자동차단 포함), 난방 (객실 + 추가 비제어 난방 온도 센서; 정확한 의미는 단지마다 상이. 로컬 RS-485는 난방 중 / 대기 상태도 표시), 가스밸브 (닫기 전용), 환기 (속도 포함), 외출 모드, 도어락 (RS-485 · 클라우드는 스위치, iPark 스마트홈 앱은 상태만), 에너지 모니터링 (전기 / 가스 / 난방 / 온수 / 수도), 엘리베이터 호출 (해당 옵션 한정).  
*Living-room lights, per-room lights, outlets (with standby cutoff), thermostats (per-room + an extra uncontrollable heat-temperature sensor when the wallpad exposes more 'rooms' than it has thermostats; the exact meaning varies by complex; local RS-485 also shows heating or idle), gas valve (close-only), ventilation (with speeds), away mode, doorlock (a switch on RS-485 and cloud, status only on the iPark Smarthome App), energy monitoring (Electric / Gas / Heat / Hot water / Water), elevator call (where supported).*

## 다국어 지원 / Localisation

이 통합과 모든 문서는 한국어와 영어를 함께 지원해요 (한국어 먼저).  
*The integration and all documentation are bilingual — Korean first, English second.*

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
- [guide/iparkapp.md](./guide/iparkapp.md): iPark 스마트홈 앱 옵션 상세 / *iPark Smarthome App option in detail*
- [guide/center.md](./guide/center.md): 기존 클라우드 옵션 (1.0 / 2.0) / *existing cloud option (v1.0 / v2.0)*
- [guide/install.md](./guide/install.md): RS-485 어댑터 설치 / *RS-485 adapter install*
- [guide/rs485-protocol.md](./guide/rs485-protocol.md): RS-485 프로토콜 안내서 / *RS-485 protocol primer ([English](./guide/rs485-protocol.en.md))*
