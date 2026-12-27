# 베스틴 3.0 / 아이파크홈 연동 가이드 / BESTIN 3.0 / 아이파크홈 Integration Guide

이 옵션은 베스틴스마트홈3.0 앱이나 아이파크홈 앱을 쓰는 단지용이에요. 공식 앱과 같은 방식으로 HDC 3.0 서버에 로그인해요. 기기 변화는 MQTT로 바로 받아요.  
*This option is for complexes that use the 베스틴스마트홈3.0 app or the 아이파크홈 app. It signs in to the HDC 3.0 server the way the official apps do, and receives device changes right away over MQTT.*

## 태블릿 방식과 휴대폰 방식 / Tablet or phone

3.0 서버는 계정마다 휴대폰 로그인을 하나만 유지해요. 그래서 로그인 방식에 따라 필요한 아이디가 달라요. 방식은 Home Assistant가 단지에 맞게 자동으로 정해요.  
*The 3.0 server keeps only one phone login per account, so the ID you need depends on the login route. Home Assistant picks the route for your complex.*

- **태블릿 방식**: 서버가 태블릿 로그인을 허용하는 일부 단지에서 사용해요. 휴대폰 앱에서 쓰는 아이디를 그대로 사용해도 휴대폰 앱이 로그아웃되지 않아요. 같은 아이디로 공식 태블릿 앱을 함께 쓸 수는 없어요.  
  ***Tablet**: used at the few complexes where the server allows it. You can use the same ID as on your phone, and the phone app stays logged in. It takes the account's tablet slot, so the official tablet app can't share the ID.*
- **휴대폰 방식**: 나머지 단지에서 사용해요. 같은 아이디로 로그인한 휴대폰 앱이 로그아웃되니, **앱을 쓰지 않는 가족의 아이디**를 사용하세요. 아이디는 본인인증 때문에 한 사람이 하나만 만들 수 있어서, 그 가족의 이름으로 가입해야 해요. 이 방식은 아직 실제 단지에서 확인하지 못했어요.  
  ***Phone**: used everywhere else. A phone app on the same ID gets logged out, so use **the ID of a household member who doesn't use the app**. Sign-up has an identity check that allows one ID per person, so that member has to sign up in their own name. This route is not yet confirmed in a real complex.*

## 1단계: 로그인 / Step 1: Log in

1. **기기 및 서비스 → 통합구성요소 추가하기**에서 **BESTIN**을 검색하세요.  
   ***Devices & Services → Add Integration → search for `BESTIN`.***
2. **베스틴 3.0 / 아이파크홈 앱**을 고르고, 쓰는 앱을 고르세요.  
   *Pick **BESTIN 3.0 / 아이파크홈 app**, then the app you use.*
3. 목록에서 우리 단지를 고르세요.  
   *Pick your complex from the list.*
4. 아이디와 비밀번호를 입력하세요. **휴대폰 방식 로그인** 화면이 나오면 앱을 쓰지 않는 가족의 아이디를 입력하세요.  
   *Enter the ID and password. If the **Phone-style sign-in** screen appears, enter the ID of a household member who doesn't use the app.*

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
| 난방 (방별) / Heating (per room) | 켜기, 끄기, 설정 온도. 방 온도 센서와 [듀티 사이클](./iparkapp.md#슬로우-듀티-사이클-제어--slow-duty-cycle-control)도 사용할 수 있어요. / On, off, setpoint. Room temperature sensors and the [duty cycle](./iparkapp.md#슬로우-듀티-사이클-제어--slow-duty-cycle-control) work too. |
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

## 읽는 간격 / How often it reads

기기의 상태가 바뀌면 서버가 바로 알려 줘요. 놓친 변화가 있을 때를 대비해서 전체 상태도 주기적으로 다시 읽어요.  
*The server reports device changes right away. Everything is also read again at intervals, in case a change was missed.*

- **기기**: 스캔 간격(기본 30분)마다 읽어요. 옵션에서 바꿀 수 있지만, 변화는 바로 반영되니 줄일 필요가 없어요.  
  ***Devices**: once per scan interval (30 minutes by default). You can change it in the options, but changes arrive right away, so there is no need to shorten it.*
- **난방**: 켜진 방은 5분, 꺼진 방은 30분마다 읽어요.  
  ***Heating**: every 5 minutes for a room that is on, every 30 for one that is off.*
- **에너지**: 매시 10분에 읽어요.  
  ***Energy**: at 10 past each hour.*

## 문제 해결 / Troubleshooting

- **비밀번호를 바꿨어요:** HA가 다시 로그인하라고 알려 주면 새 비밀번호를 입력하세요. 항목의 ⋮ 메뉴에서 **재구성**을 선택해도 돼요.  
  ***You changed the password:** enter the new one when HA asks you to log in again, or pick **Reconfigure** in the entry's ⋮ menu.*
- **엔티티가 '사용할 수 없음'이에요:** 서버와 연결이 5분 넘게 끊긴 상태예요. 다시 연결되면 자동으로 복구돼요.  
  ***Entities are unavailable:** the connection to the server has been down for more than 5 minutes. They recover on their own once it is back.*
- **원격 제어가 거절돼요:** 월패드에서 원격 제어가 허용되어 있는지 확인하세요.  
  ***Remote control is refused:** check that the wallpad allows remote control.*
- **"the HA registration is gone" 오류:** 월패드에서 등록이 삭제됐어요. 통합구성요소를 지우고 다시 추가하세요.  
  ***"the HA registration is gone" error:** the registration was deleted on the wallpad. Remove the integration entry and add it again.*
- **진단 정보:** 통합구성요소 메뉴에서 **진단 정보 다운로드**를 누르세요. 아이디, 비밀번호, 토큰은 가려져요.  
  ***Diagnostics:** use **Download diagnostics** in the integration's menu. The ID, password and tokens are redacted.*
