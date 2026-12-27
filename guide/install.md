# RS-485 어댑터 설치 / RS-485 adapter install

## BESTIN 1.0

### Gateway 1.0 기본 버전 / Standard version
- 사진처럼 결선하세요.<br>*Wire it as shown in the picture.*
- `CTRL 485A, CTRL 485B`: EW11 A, B / `ENERGY 485A, ENERGY 485B`: EW11 A, B

#### 출처 / Source: https://yogyui.tistory.com/
![Gateway 1.0 기본](/images/gateway1.0_default.png)

### Gateway 1.0 구형 버전 / Older version
- 사진상의 게이트웨이인 경우, **RS485B** 부분에 결선하세요.<br>*If your gateway looks like the one in the picture, wire to **RS485B**.*
- 남는 랜선 한쪽은 RS485B 포트에 연결하고, 다른 한쪽은 8가닥으로 정리한 뒤, 흰파, 파 선을 EW11의 A와 B에 각각 연결하세요.<br>*Plug one end of a spare LAN cable into the RS485B port. At the other end, separate the 8 wires and connect white/blue to A and blue to B on the EW11.*
![Gateway 1.0 구형](/images/gateway1.0_old.png)

### Gateway 1.0 일체형 버전 / All-in-one version
### 준비물 / What you need
- Y형 랜선 커플러 / *A Y-shaped LAN coupler (RJ45 splitter)*
  - [칼론 랜선 Y형 연장 랜커플러](https://www.coupang.com/vp/products/1824088908?itemId=3103992445&vendorItemId=71091768474&q=y%EC%BB%A4%ED%94%8C%EB%9F%AC&itemsCount=36&searchId=e8329a1950ca4edea46ae93a242c7dc9&rank=1&isAddedCart=)
  - [Coms 커플러(RJ45)](https://www.coupang.com/vp/products/2014821857?itemId=3427497334)
  - 첫 번째 제품은 가성비가 좋으나 내구성이 약하거나 불량이 있을 수 있어요.<br>*The first one is good value, but it may be less durable or arrive faulty.*

### 작업 절차 / Steps

1. **랜선 브릿지 작업 / Bridge the LAN cable**
   - 월패드 후면의 CTRL 랜선을 Y 커플러로 브릿지하세요.<br>*Bridge the CTRL LAN cable on the back of the wallpad with the Y coupler.*

2. **연결 방법 / Connect the cables**
   - Y 커플러의 **모아지는 부분**에 기존 월패드에 연결돼 있던 랜선을 꽂으세요.<br>*Plug the LAN cable that was in the wallpad into the **single (joined) side** of the Y coupler.*
   - **분배되는 부분** 중 한 곳에 새 랜선을 연결한 뒤, 그 랜선을 월패드의 기존 랜 포트에 연결하세요.<br>*Run a new LAN cable from one port on the **split side** to the wallpad port the original cable came from.*
   - **분배되는 부분**의 다른 한쪽에 연결된 랜선은 반대쪽 끝을 잘라 8가닥으로 정리하세요.<br>*Plug another LAN cable into the other port on the **split side**, cut off its far end and separate the 8 wires.*

3. **EW11 결선 / Wire the EW11**
   - 8가닥 중에서 아래와 같이 EW11의 A, B 포트에 결선하세요:<br>*Of the 8 wires, connect these to the A and B terminals of the EW11:*
     - 흰주, 주: **EW11의 A, B** / *White/orange, orange: **EW11 A, B***
     - 흰파, 파: **EW11의 A, B** / *White/blue, blue: **EW11 A, B***
    
### 주의사항 / Caution
- 환경에 따라 랜선의 색상 또는 종류가 다를 수 있으니, 이를 확인한 후 작업을 진행하세요.<br>*Cable colors and types can differ from home to home, so check yours before you start.*

![Gateway 1.0 일체형](/images/gateway1.0_aio.png)

## BESTIN 2.0

### Gateway 2.0 기본 버전 / Standard version
- 사진처럼 포트가 나눠져 있는 경우, 에너지콘트롤러/미세먼지센서 포트에 각각 랜선을 연결하세요.<br>*If the ports are separate, as in the picture, connect a LAN cable to each of the energy controller (에너지콘트롤러) and dust sensor (미세먼지센서) ports.*
- 연결 방법은 [Gateway 1.0 일체형 버전](#작업-절차--steps)과 같아요. 단, 에너지콘트롤러/미세먼지센서 쪽에 연결해서 브릿지하세요.<br>*The method is the same as for the [Gateway 1.0 all-in-one version](#작업-절차--steps), but bridge at the energy controller and dust sensor ports.*
- 가끔 포트가 비어 있을 때가 있어요. 그럴 땐 브릿지 없이 바로 연결하면 돼요.<br>*Sometimes a port is empty. In that case, connect directly without a bridge.*

![Gateway 2.0 기본](/images/gateway2.0_default.png)

![Gateway 2.0 기본 연결](/images/gateway2.0_default_connect.png)

### Gateway 2.0 신형 버전 / Newer version
- 사진을 참고하여 디밍 세대인지 확인해 보세요.<br>*Use the pictures to check whether your home has dimmable lights.*
- 패킷 데이터를 더 보내 주시면 좋겠어요.<br>*More packet data from these homes would help.*
  - [디밍 테스트](/tests/dimming_test.py) 코드로 더 자세히 분석할 수 있어요.<br>*The [dimming test](/tests/dimming_test.py) script gives a more detailed analysis.*
- **Gateway 2.0 기본 버전**과 결선은 같고, 에너지콘트롤러 EW11은 baud rate를 38,400으로 설정해 주세요! (EW11 IP 접속 -> SERIAL PORT SETTINGS -> Baud Rate)<br>*Wiring is the same as for the **Gateway 2.0 standard version**. Set the energy controller EW11 to a baud rate of 38,400 (open the EW11's IP address -> SERIAL PORT SETTINGS -> Baud Rate).*

![Gateway 2.0 디밍](/images/gateway2.0_dimming.png)

![Gateway 2.0 에너지콘트롤러](/images/gateway2.0_energy_controller.png)
