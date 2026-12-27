# 베스틴 3.0 / 아이파크홈 연동 가이드 / BESTIN 3.0 / 아이파크홈 Integration Guide

이 옵션은 베스틴스마트홈3.0 앱이나 아이파크홈 앱을 쓰는 단지용이에요. 공식 앱과 같은 방식으로 HDC 3.0 서버에 로그인해요. 기기 변화는 MQTT로 바로 받아요.  
*This option is for complexes that use the 베스틴스마트홈3.0 app or the 아이파크홈 app. It signs in to the HDC 3.0 server the way the official apps do, and receives device changes right away over MQTT.*

## 태블릿 방식과 휴대폰 방식 / Tablet or phone

3.0 서버는 계정마다 휴대폰 로그인을 하나만 유지해요. 그래서 Home Assistant는 가능하면 태블릿 방식으로 로그인해요. 공식 태블릿 앱처럼 이 계정의 태블릿 로그인을 사용하기 때문에, 휴대폰 앱은 로그인된 상태로 유지돼요.  
*The 3.0 server keeps one phone login per account, so Home Assistant signs in the tablet way where it can. It signs in the way the official tablet app does and takes this account's tablet slot, so the phone app stays logged in.*

다만 서버가 태블릿 로그인을 허용하는 단지는 많지 않아요. 그 밖의 단지에서는 Home Assistant가 휴대폰 앱처럼 로그인하기 때문에, 같은 아이디로 로그인한 휴대폰 앱은 로그아웃돼요. 3.0 앱은 본인인증을 거쳐 가입하기 때문에 한 사람이 아이디를 하나만 만들 수 있어요. 그래서 휴대폰 앱을 계속 쓰려면, 앱을 쓰지 않는 가족이 본인 이름으로 가입한 아이디로 설정해야 해요. 그 아이디는 아래 2단계에서 월패드 번호로 우리 집에 연결돼요.  
*The server allows tablet login at only a few complexes, though. Everywhere else Home Assistant signs in the way the phone app does, so a phone app signed in with the same ID gets logged out. The 3.0 app signs people up with an identity check, so each person can have only one ID. To keep your phone app signed in, set it up with an ID that a household member who doesn't use the app signed up for in their own name. Step 2 below links that ID to your home with the wallpad's code.*

어느 방식을 쓸지는 직접 고르지 않아요. 설정할 때 Home Assistant가 서버에서 단지 목록을 받아 와서, 고른 단지에 맞는 방식을 정해요. 서버가 목록을 바꾸면 다음 설정부터 바로 반영돼요. 휴대폰 방식 로그인은 아직 실제 단지에서 확인하지 못했어요.  
*You don't pick the route yourself. At setup, Home Assistant fetches the complex lists from the server and picks the route for your complex. When the server changes its lists, the next setup follows them. Phone-style login is not yet confirmed in a real complex.*

## 1단계: 로그인 / Step 1: Log in

1. **기기 및 서비스 → 통합구성요소 추가하기**에서 **BESTIN**을 검색하세요.  
   ***Devices & Services → Add Integration → search for `BESTIN`.***
2. **베스틴 3.0 / 아이파크홈 앱**을 고르고, 쓰는 앱을 고르세요.  
   *Pick **BESTIN 3.0 / 아이파크홈 app**, then the app you use.*
3. 목록에서 우리 단지를 고르세요.  
   *Pick your complex from the list.*
4. 아이디와 비밀번호를 입력하세요. 휴대폰 방식 단지라면 **휴대폰 방식 로그인** 화면이 나와요. 이때는 휴대폰에서 쓰는 아이디 말고, 앱을 쓰지 않는 가족의 아이디를 입력하세요.  
   *Enter the ID and password. At a phone-route complex, the **Phone-style sign-in** screen appears instead. There, enter the ID of a household member who doesn't use the app, not the one on your phone.*

이미 등록된 아이디라면 여기서 바로 끝나요.  
*If the ID is already registered, setup ends here.*

## 2단계: 등록 (처음 한 번만) / Step 2: Register (once)

1. 월패드에서 **설정 > 모바일 기기등록**으로 들어가 **등록(+)**을 누르세요.  
   *On the wallpad, open **설정 > 모바일 기기등록** and press **등록 (+)**.*
2. Home Assistant에 동과 호수를 입력하세요. 월패드에 6자리 번호가 표시돼요.  
   *Enter your dong and ho in Home Assistant. The wallpad shows a 6-digit code.*
3. 그 번호를 Home Assistant에 입력하세요.  
   *Enter that code in Home Assistant.*

월패드의 기기 목록에는 "HA"라는 이름으로 표시돼요. Home Assistant는 다른 기기의 등록을 초기화하지 않아요. 이미 등록된 기기가 있다는 오류가 발생하면, 월패드의 **설정 > 모바일 기기등록**에서 예전 태블릿이나 예전에 등록한 HA를 먼저 삭제하세요.  
*It appears as "HA" in the wallpad's device list. Home Assistant never resets another device's registration. If setup says one is already registered, delete the old tablet or old HA entry on the wallpad first (**설정 > 모바일 기기등록**).*

## 지원하는 기기 / Supported devices

| 기기 / Device | 할 수 있는 것 / What works |
|---|---|
| 조명, 디밍 조명 / Lights, dimming lights | 켜기, 끄기, 밝기, 색온도 / On, off, brightness, color temperature |
| 난방 (방별) / Heating (per room) | 켜기, 끄기, 설정 온도. 방 온도 센서와 듀티 사이클도 2.0과 같아요. / On, off, setpoint. Room temperature sensors and the duty cycle work as on 2.0. |
| 대기전력 콘센트 / Standby power outlets | 켜기, 끄기, 사용 전력(W) / On, off, power in watts |
| 환기 / Ventilation | 끄기, 약, 중, 강 / Off, low, mid, high |
| 시스템 에어컨 / System air conditioner | 켜기, 끄기, 설정 온도(16~30도). 모드와 풍량은 표시만 해요. / On, off, setpoint (16-30 °C). Mode and fan speed are shown only. |
| 쿡탑 가스 밸브 / Cooktop gas valve | 잠그기만 할 수 있어요 / Close only |
| 외출 모드 / Away mode | 상태만 표시해요 / Status only |
| 엘리베이터 / Elevator | 호출 / Call |
| 전동커튼 / Curtains | 열기, 닫기, 멈춤 / Open, close, stop |
| 전동루버 / Louver | 상태만 표시해요. 앱에서도 제어할 수 없어요. / Status only; the app can't control it either. |
| 각방 환기 / Multi-room ventilation | 전체는 켜기, 끄기, 약, 중, 강을 선택할 수 있고, 방마다 켜고 끌 수 있어요. / Whole system on, off, low, mid, high; each room on, off. |
| 공동현관 / Lobby doors | 문 열기 / Open |
| 에너지 사용량 / Energy use | 이번 달 우리 집 사용량과 평균, 오늘 전기 사용량(단지에서 제공하는 항목만) / This month's use for your home and the average, and electricity today (only what the complex provides) |

전동커튼, 전동루버, 공동현관은 휴대폰 앱에만 있는 기능이에요. 태블릿 방식으로 로그인한 Home Assistant가 보낸 요청도 서버가 허용하는지는 아직 확인하고 있어요. 서버가 요청을 거절하면 로그에 기록돼요.  
*Curtains, the louver and lobby doors exist only in the phone app. Whether the server accepts them from Home Assistant's tablet login is still being checked. A refusal shows in the log.*

차량 입출차와 도어락은 아직 지원하지 않아요. 외출 모드 설정은 월패드에서만 할 수 있어요.  
*Not yet: car entries and the door lock. Away mode can only be set at the wallpad.*

## 문제 해결 / Troubleshooting

- **원격 제어가 거절돼요:** 월패드에서 원격 제어가 허용되어 있는지 확인하세요.  
  ***Remote control is refused:** check that the wallpad allows remote control.*
- **"the HA registration is gone" 오류:** 월패드에서 등록이 삭제됐어요. 통합구성요소를 지우고 다시 추가하세요.  
  ***"the HA registration is gone" error:** the registration was deleted on the wallpad. Remove the integration entry and add it again.*
- **진단 정보:** 통합구성요소 메뉴에서 **진단 정보 다운로드**를 누르세요. 아이디, 비밀번호, 토큰은 가려져요.  
  ***Diagnostics:** use **Download diagnostics** in the integration's menu. The ID, password and tokens are redacted.*
