# 베스틴 3.0 / 아이파크홈 연동 가이드 / BESTIN 3.0 / 아이파크홈 Integration Guide

> 알파 버전이에요. 아직 실제 단지에서 확인 중이에요. 문제가 있으면 진단 정보를 받아 이슈에 올려 주세요.  
> *This is an alpha. It is still being checked in a real complex. If something goes wrong, download the diagnostics and attach them to an issue.*

이 옵션은 베스틴스마트홈3.0 앱이나 아이파크홈 앱을 쓰는 단지용이에요. 공식 태블릿 앱과 같은 방식으로 HDC 3.0 서버에 로그인해요. 기기 변화는 MQTT로 바로 받아요.  
*This option is for complexes that use the 베스틴스마트홈3.0 app or the 아이파크홈 app. It signs in to the HDC 3.0 server the way the official tablet app does, and receives device changes right away over MQTT.*

## 휴대폰 앱과 함께 쓰기 / Using it alongside the phone app

3.0 서버는 계정마다 휴대폰 로그인을 하나만 유지해요. 그래서 Home Assistant는 휴대폰이 아니라 태블릿으로 로그인해요. 휴대폰 앱은 그대로 로그인된 상태로 남아요. 대신 이 계정의 태블릿 자리는 Home Assistant가 써요. 설정 중에 이미 태블릿이 등록되어 있다는 오류가 발생하면, 월패드의 **설정 > 모바일 기기등록**에서 해당 태블릿을 먼저 삭제하세요.  
*The 3.0 server keeps one phone login per account, so Home Assistant signs in as a tablet, not a phone. The phone app stays logged in. In exchange, Home Assistant takes this account's tablet slot. If setup says a tablet is already registered, delete that tablet on the wallpad first (**설정 > 모바일 기기등록**).*

## 1단계: 로그인 / Step 1: Log in

1. **기기 및 서비스 → 통합구성요소 추가하기**에서 **BESTIN**을 검색하세요.  
   ***Devices & Services → Add Integration → search for `BESTIN`.***
2. **베스틴 3.0 / 아이파크홈 앱**을 고르세요.  
   *Pick **BESTIN 3.0 / 아이파크홈 app**.*
3. 쓰는 앱(베스틴스마트홈3.0 또는 아이파크홈)을 고르고 앱의 아이디와 비밀번호를 입력하세요.  
   *Pick the app you use (베스틴스마트홈3.0 or 아이파크홈) and enter that app's ID and password.*

이미 태블릿으로 등록된 계정이면 여기서 바로 끝나요.  
*If the account already has this tablet registered, setup ends here.*

## 2단계: 태블릿 등록 (처음 한 번만) / Step 2: Register the tablet (once)

1. 월패드에서 **설정 > 모바일 기기등록**으로 들어가 **등록(+)**을 누르세요.  
   *On the wallpad, open **설정 > 모바일 기기등록** and press **등록 (+)**.*
2. Home Assistant에서 단지를 고르고 동과 호수를 입력하세요. 월패드에 6자리 번호가 표시돼요.  
   *In Home Assistant, pick your complex and enter your dong and ho. The wallpad shows a 6-digit code.*
3. 그 번호를 Home Assistant에 입력하세요.  
   *Enter that code in Home Assistant.*

월패드의 기기 목록에는 "HA"라는 이름으로 표시돼요. Home Assistant는 다른 태블릿의 등록을 초기화하지 않아요.  
*It appears as "HA" in the wallpad's device list. Home Assistant never resets another tablet's registration.*

## 지원하는 기기 / Supported devices

| 기기 / Device | 할 수 있는 것 / What works |
|---|---|
| 조명, 디밍 조명 / Lights, dimming lights | 켜기, 끄기, 밝기, 색온도 / On, off, brightness, color temperature |
| 난방 (방별) / Heating (per room) | 켜기, 끄기, 설정 온도. 방 온도 센서와 듀티 사이클도 2.0과 같아요. / On, off, setpoint. Room temperature sensors and the duty cycle work as on 2.0. |
| 대기전력 콘센트 / Standby power outlets | 켜기, 끄기 / On, off |
| 환기 / Ventilation | 끄기, 약, 중, 강 / Off, low, mid, high |
| 시스템 에어컨 / System air conditioner | 켜기, 끄기, 설정 온도(16~30도). 모드와 풍량은 표시만 해요. / On, off, setpoint (16-30 °C). Mode and fan speed are shown only. |
| 쿡탑 가스 밸브 / Cooktop gas valve | 잠그기만 돼요 / Close only |
| 외출 모드 / Away mode | 상태만 표시해요 / Status only |
| 엘리베이터 / Elevator | 호출 / Call |
| 전동커튼 / Curtains | 열기, 닫기, 멈춤 / Open, close, stop |
| 전동루버 / Louver | 상태만 표시해요. 앱에서도 제어는 안 돼요. / Status only; the app can't control it either. |
| 각방 환기 / Multi-room ventilation | 전체 켜기, 끄기, 약, 중, 강. 방마다 켜기, 끄기. / Whole system on, off, low, mid, high; each room on, off. |
| 공동현관 / Lobby doors | 문 열기 / Open |

전동커튼, 전동루버, 공동현관은 휴대폰 앱에만 있는 기능이에요. 태블릿으로 로그인한 Home Assistant에서도 서버가 받아 주는지는 아직 확인 중이에요. 거절되면 로그에 남아요.  
*Curtains, the louver and lobby doors exist only in the phone app. Whether the server accepts them from Home Assistant's tablet login is still being checked. A refusal shows in the log.*

아직 안 되는 기능: 에너지 사용량, 입출차, 도어락, 외출 모드 설정.  
*Not yet: energy use, car entries, the door lock, setting away mode.*

## 문제 해결 / Troubleshooting

- **원격 제어가 거절돼요:** 월패드에서 원격 제어가 허용되어 있는지 확인하세요.  
  ***Remote control is refused:** check that the wallpad allows remote control.*
- **"the tablet registration is gone" 오류:** 월패드에서 등록이 삭제됐어요. 통합구성요소를 지우고 다시 추가하세요.  
  ***"the tablet registration is gone" error:** the registration was deleted on the wallpad. Remove the integration entry and add it again.*
- **진단 정보:** 통합구성요소 메뉴에서 **진단 정보 다운로드**를 누르세요. 아이디, 비밀번호, 토큰은 가려져요.  
  ***Diagnostics:** use **Download diagnostics** in the integration's menu. The ID, password and tokens are redacted.*
