# GX 도구와 GX Monitor

Codex에서 미쓰비시 PLC 프로젝트를 다룰 때는 저장소 루트의 `./gx`를 사용합니다. **PLC 연결 없이** 저장된 ST와 라벨을 찾고, 설정 변경을 별도 폴더에 만든 뒤 차이를 확인할 수 있습니다. 사람이 검토할 때는 새로 빌드한 GX Monitor의 **프로젝트 검토**에서 원본 폴더와 변경본을 차례로 엽니다.

## Codex로 시작하기

이 저장소를 연 Codex에 “`examples/two_axis`에서 D7을 읽는 곳을 찾고 오른쪽 축의 가속 시간만 1200 ms로 바꿔 줘. 사본을 검사하고 차이를 보여 줘”라고 요청할 수 있습니다.

Ubuntu 또는 Debian의 `/usr/bin/python3` 3.11 이상과 `dpkg-deb`로 실행합니다. 처음 실행할 때도 설치, 화면, 네트워크가 필요 없습니다. 소스에서 실행하면 저장소에 있는 `gx-monitor_0.5.0_all.deb`에서 ST 문법 데이터만 읽고 SHA-256을 확인합니다. 새로 빌드한 패키지에는 문법과 `/usr/bin/gx`가 들어 있습니다. 기존 배포 파일은 그대로 유지했습니다.

```bash
set -eu
base=examples/two_axis
work=$(mktemp -d)
./gx --json capabilities
./gx --project "$base" --json refs D7
./gx --project "$base" --json param set motion drive_right Pr.9 1200 --unit ms --out "$work/candidate"
./gx --project "$work/candidate" --json validate --level project
./gx --json diff "$base" "$work/candidate"
```

`D7`은 `dRightCommand`의 상위 워드입니다. `plc/MAIN.st` 2행에서 읽습니다. 예제의 오른쪽 축은 `motion0` 2축이고 변경 대상은 `motion.json`의 `Pr.9`입니다. 앰프 `amp_right`의 `PB09`는 823 rad/s로 유지됩니다. 모든 값과 연결은 가상 예제입니다.

검사가 통과해도 `validate` 결과의 `unverified`를 확인하세요. 예제 카탈로그에는 설정값 상·하한이 없습니다. 이런 항목에는 `catalog_range_complete=false`가 표시됩니다. [실물 연결 전 검사와 한계](OFFLINE.md#실물-연결-전-검사)를 참고하세요.

### 실제 파일 검토

```bash
work=$(mktemp -d)
./gx --project examples/Counter.xml --json inspect
./gx --project examples/Counter.xml --json export --out "$work/review"
./gx --project "$work/review" --json symbols
./gx --project "$work/review" --json plc show Counter
```

보호되지 않은 FX5U `.gx3`, IEC 61131-10 XML, UTF-8 ST는 검토용으로 가져옵니다. 원본 바이트는 `preserved/`에 보관합니다. 확인할 수 없는 CPU, 실행 순서, 라벨과 모듈 정보는 `inspect` 결과에서 확인하세요. iQ-R `.gx3`는 아직 해석하지 못합니다.

### CPU별 오프라인 빌드

| 대상 | 검사와 시뮬레이션 | 생성 가능한 파일 | 추가로 필요한 근거 |
| --- | --- | --- | --- |
| iQ-R R04CPU | ST 검사와 중간 표현(IR) 실행 | `program.ir.json` | 피연산자, 폭, END를 독립적으로 확인한 R04CPU 복사 명령 |
| iQ-F FX5UCPU | ST 검사, IR 및 FX5 명령 실행 | IR, `code.bin`, `listing.txt` | 같은 CPU의 프로그램 파일과 섹션 위치, 길이, 무결성 필드 |

두 대상 모두 scan 프로그램 하나에서 명시적으로 할당된 전역 DINT 사이의 순차 복사를 처리합니다. R04CPU의 D0~D1023은 이 예제에 정한 검사 범위입니다. FX5UCPU는 기본 D0~D7999를 사용합니다. `two_axis`의 지역 라벨은 미할당 상태라서 검사와 조회까지만 됩니다. 빌드는 주소가 있는 별도 `COPY_TEST`로 확인합니다.

```bash
work=$(mktemp -d)
./gx --json target list
./gx --project tests/fixtures/copy_i32 --json build --target R04CPU --emit ir --out "$work/r"
./gx --project tests/fixtures/copy_i32_fx5u --json build --target FX5UCPU --emit code --out "$work/f"
./gx --json artifact inspect "$work/f"
./gx --json simulate --build "$work/r" --engine ir --case tests/fixtures/vectors.json --out "$work/r-run"
./gx --json simulate --build "$work/f" --engine target --case tests/fixtures/vectors.json --out "$work/f-run"
/usr/bin/python3 -B tests/test_gx.py -v
```

FX5의 `code.bin`은 16비트 명령 워드만 포함합니다. 기존 `.fx5code`의 4바이트 스텝 수는 제외됩니다. 한 DINT를 두 번의 MOV로 복사하므로 두 명령 사이에 입력이 바뀌지 않아야 합니다. 실제 CPU에서의 원자성은 검증하지 않았습니다.

`build`의 기본값인 `--emit image`는 두 CPU 모두 종료 코드 4와 `status=partial`을 반환합니다. 검증한 중간 파일만 남기며 `program.bin`은 만들지 않습니다. `compiled`와 `transfer_eligible`은 항상 거짓입니다. 지원 여부는 `./gx --project 경로 --json capabilities`, 사용법은 `./gx --help`로 확인합니다. 전역 옵션은 명령 앞에 둡니다. `--out`에는 원본 폴더 밖의 새 경로를 지정합니다.

[v1 JSON 스키마](gx-monitor/usr/share/gx-monitor/schemas/v1/)는 현재 지원하는 파일과 명령 결과에 적용됩니다. [구현 명세](GX_CODEX_TOOLCHAIN.md)에는 향후 단계도 포함되어 있습니다. 현 단계의 `gx`에는 장비 접속, 로봇 운전, 프로그램 전송 명령이 없습니다.

## GX Monitor 0.5.0

Ubuntu 26.04에서 Mitsubishi MELSEC iQ-F **FX5UCPU**의 ST 코드와 파라미터를 편집하고 디바이스 값을 주기적으로 읽습니다. D 레지스터는 16비트 정수 또는 연속 2워드의 32비트 정수로, M 릴레이는 한 비트씩 변경할 수 있습니다. Windows, Wine, GX Works3 설치 없이 실행합니다.

**모니터의 변경 버튼으로 FX5U에 실제 값을 쓸 수 있습니다.** 프로그램을 PLC로 전송하거나 실행 중인 프로그램을 가져오는 기능은 없습니다. F7은 지원 범위 안의 ST를 로컬 비교용 명령으로 변환합니다. 실물 PLC에서의 동작은 아직 검증하지 않았습니다.

![ST 편집기와 디바이스 모니터](gx-monitor-preview.png)

Ubuntu 26.04.1에서 예제 ST와 로컬 TCP 응답으로 촬영한 화면입니다. 화면의 IP와 포트는 테스트용입니다.

## 설치와 시작

패키지를 내려받은 폴더에서 실행합니다. 이전 버전에서도 같은 명령으로 업그레이드합니다.

```bash
sudo apt install ./gx-monitor_0.5.0_all.deb
gx-monitor
```

앱 메뉴의 **GX Monitor**로도 실행할 수 있습니다. APT가 Python 3, PyGObject, GTK 4, GtkSourceView 5를 설치합니다. 한글 글꼴이 없는 환경에서는 `fonts-noto-cjk`가 필요합니다.

## PLC 없이 확인하기

1. **열기**에서 [Counter.st](examples/Counter.st)를 엽니다. 설치된 예제 폴더는 `/usr/share/gx-monitor/examples/`입니다. 편집하려면 예제를 홈 폴더에 복사하세요.
2. **F4**로 구문을 검사합니다. **F7**로 빌드하면 30스텝, FX5 64바이트, P-code 162바이트와 명령 목록이 표시됩니다.
3. [Counter.xml](examples/Counter.xml)을 열어 **라벨**을 누릅니다. `Qty`는 `D100`, `InSensor`는 `X10`을 가리킵니다. F7로 빌드하면 두 예제의 결과가 같습니다. [Counter.pcode](examples/Counter.pcode)와 [Counter.fx5code](examples/Counter.fx5code)를 비교 기준으로 제공합니다.

예제는 조건이 참인 **매 스캔마다** 값을 1씩 증가시킵니다. 센서의 상승 에지만 세는 로직으로 사용하면 안 됩니다. 예제와 빌드 파일은 오프라인 확인용입니다.

## FX5U 파라미터

상단 **FX5U 파라미터**를 열면 4축 위치결정 기본표가 나옵니다. 왼쪽 목록에서 설정표를 바꾸고 항목명이나 번호를 검색합니다. 항목을 선택하면 아래에 설명, 설정 범위와 초기값이 표시됩니다. 화면 구성과 색상은 [GX Works3 파라미터 편집기](https://dl.mitsubishielectric.com/dl/fa/document/manual/plc/sh081215eng/sh081215engaq.pdf#page=224)를 참고했습니다.

- 파란 글씨는 초기값, 검은 글씨는 변경값, 회색은 편집 불가, 빨간색은 오류입니다. 왼쪽의 초록색 체크는 초기값에서 변경됐다는 뜻입니다.
- **검사**는 입력 범위와 구현된 항목 간 조건을 확인하고 첫 오류로 이동합니다. **기본값 복원**은 현재 표를 초기화합니다. PID에서는 선택한 번호의 현재 표만 초기화합니다.
- **적용**은 앱 안에서 변경을 확인합니다. **저장**은 CPU와 각 앰프 모델의 변경값을 한 개의 로컬 `.gxparam` 파일에 보관합니다. 닫았다 열어도 실행 중인 앱의 편집값은 남아 있습니다. **적용과 저장 모두 PLC나 앰프에 쓰지 않습니다.**
- 지원되는 표에서는 **GX3에서 표 가져오기**로 보호되지 않은 FX5U `.gx3`에서 해당 표의 편집 가능한 항목을 읽습니다. 항목이 누락되거나 형식이 다르면 가져오기를 중단합니다. 다른 표는 유지합니다. `.gxparam`은 GX Monitor 전용이며 GX Works3 프로젝트나 CPU의 `.PRM` 파일을 갱신하지 않습니다.

### 축별 속도와 가감속

![위치결정 기본 설정과 1축 최고속도](gx-parameters-preview.png)

**High Speed I/O → Positioning**에서 해당 축의 `Pulse Output Mode`를 확인합니다. `0: Not Used`이면 해당 축의 속도 편집이 잠깁니다. 모드는 실제 CPU 출력 사양과 배선에 맞춰야 합니다. **Max. Speed**는 지령의 상한이고 **Bias Speed**는 하한입니다. `Unit Setting`에 따라 표시 단위가 바뀝니다. 축별 **Positioning Data**에는 100행씩 있습니다. **Input Check**와 [Output Confirmation](gx-pins-preview.png)은 로컬 표에서 계산한 단자 할당입니다. [FX5 위치결정 설정 화면](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56301/jy997d56301g.pdf#page=46)

설명 옆 **＋ 주소 모니터**를 누르면 메인 창의 조회 목록에 추가됩니다. 창을 닫고 모니터를 시작한 뒤 다시 열면 조회 중인 FX5U의 **CPU 원시값**이 보입니다. 수신값이 없으면 `—`로 표시합니다. 사진은 로컬 TCP로 받은 100000과 편집값 50000을 비교한 예입니다. 실제 단위와 축 할당은 해당 CPU의 프로젝트에서 확인하세요.

| 설정 | 축 1 | 축 2 | 축 3 | 축 4 |
| --- | --- | --- | --- | --- |
| 최고속도 | SD5516:DINT | SD5556:DINT | SD5596:DINT | SD5636:DINT |
| 바이어스 속도 | SD5518:DINT | SD5558:DINT | SD5598:DINT | SD5638:DINT |
| 가속 시간 | SD5520 | SD5560 | SD5600 | SD5640 |
| 감속 시간 | SD5521 | SD5561 | SD5601 | SD5641 |

이 표의 SD는 **조회 전용**입니다. 속도는 연속 2워드, 시간은 1워드입니다. 모터·복합 단위에서 FX5U 내장 펄스의 최고속도는 1~200000 pps이고, 기계 단위에서는 펄스 환산과 설비의 물리적 한계를 별도로 확인해야 합니다. [FX5 위치결정 매뉴얼 4.2절](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56301/jy997d56301g.pdf#page=58)

### CPU의 PID 제어

![PID 설정값과 간접 지정 주소](gx-pid-preview.png)

**CPU Parameter → PID · 기본 설정**을 열고 상단에서 설정 번호 1~16을 선택합니다. 첫 행에서 `Use`를 고르면 표준 제어 또는 가열·냉각 제어를 편집할 수 있습니다. `KP`는 비례 게인, `TI`와 `TD`는 시간입니다. 설정값 열과 간접 지정 열의 용도가 다릅니다. 주소를 입력한 행은 그 주소를 모니터에 추가할 수 있습니다. **PID · 응용 설정**에서 출력 제한과 불감대 등을 확인합니다. [설정 예시와 입력 범위](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=617)

제공된 GX Works3 1.002C 이후에 추가된 기능이어서 이 표는 [FX5 응용 매뉴얼의 지원 버전과 설정 항목](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=1038)을 기준으로 만들었습니다. FX5U 펌웨어 1.280 및 GX Works3 1.090U 이상이 기준이며, 중첩·불감대 설정은 펌웨어 1.290, 응답 특성은 1.320 이상입니다. 실제 펌웨어와 PID 설정, 간접 지정 주소 일치 여부는 자동으로 확인하지 않습니다.

### 서보 앰프 게인과 속도 제한

![MR-J4-A의 게인 및 필터](gx-servo-preview.png)

**설정 대상**에서 실제 앰프와 같은 모델 및 형식을 고릅니다. 제공된 설치본의 MR 계열 25개 설정표를 담았습니다. 사용 중인 앰프 모델은 확인되지 않아 처음에는 FX5UCPU가 선택됩니다.

| MR-J4-A의 항목 예 | 용도 |
| --- | --- |
| `PA08` | 게인 조정 모드. 모드에 따라 일부 PB 항목이 잠깁니다. |
| `PB08`, `PB09` | 위치 루프 게인, 속도 루프 게인 |
| `PB10`, `PB11` | 속도 적분 보상, 속도 미분 보상 |
| `PC05` | 제어 모드에 따른 내부 속도 지령 또는 제한값 등 |

그림의 숫자는 화면 확인용입니다. 기계의 권장값으로 사용하지 마세요. 모델별 번호, 기능과 설정 범위가 다릅니다. 앰프에 직접 접속하거나 자동 튜닝을 실행하는 기능은 없습니다.

## ST 작업

GtkSourceView 5 기반의 VS Code 스타일 편집기입니다. 왼쪽 도구 모음, 이동 가능한 파일 탭, ST 구문 강조와 오른쪽 미니맵을 제공합니다. 사용한 [Codicons](https://github.com/microsoft/vscode-codicons)의 라이선스와 출처는 설치 폴더의 `codicons/LICENSE`, `codicons/NOTICE`에 있습니다.

| 키 | 동작 |
| --- | --- |
| Ctrl+N / Ctrl+W | 새 ST 탭을 열거나 현재 탭을 닫습니다. |
| Ctrl+Tab / Ctrl+Shift+Tab | 다음 탭 또는 이전 탭으로 이동합니다. |
| Ctrl+F / Ctrl+H / Ctrl+G | 찾기, 바꾸기 또는 줄 이동을 엽니다. Esc로 닫습니다. |
| Ctrl+O | UTF-8 ST, IEC 61131-10 XML, 보호되지 않은 FX5U `.gx3`를 엽니다. GX3에서는 ST 본문을 하나 선택합니다. |
| Ctrl+S | 로컬 ST 또는 XML을 저장합니다. 탭의 닫기 아이콘이 점으로 바뀌면 미저장 변경이 있습니다. |
| Ctrl+L | 한 줄에 `Qty = D100`처럼 고정 주소 전역 라벨을 입력합니다. 비트는 BOOL, 워드는 INT로 연결합니다. |
| Ctrl+E | ST 본문과 지원되는 고정 주소 라벨을 IEC 61131-10 XML로 내보냅니다. |
| F4 | ST 본문 구문을 검사하고 첫 오류의 행과 열로 이동합니다. |
| F7 | 주소, 피연산자, 지원하는 명령을 검사하고 오프라인 빌드 결과를 엽니다. |

일반 ST에 라벨을 적용하면 새 XML 문서로 바뀝니다. Ctrl+S로 저장하세요. 기존 XML은 단일 ST 프로그램을 지원하며, 편집 대상 밖의 요소를 유지합니다. `.gx3`에서 가져온 본문은 별도 사본입니다. ST로 저장하면 본문만 남습니다. 고정 주소 라벨도 남기려면 XML로 내보내세요. GX3 원본에는 쓰지 않습니다.

GX3에서 이름이 중복되거나 주소를 자동 할당한 라벨, 배열, 구조체, FB 인스턴스는 직접 디바이스로 변환하지 않습니다. XML에는 단일 고정 주소에 연결된 전역 BOOL/INT만 가져옵니다. **열려 있는 파일과 실제 CPU에서 실행 중인 프로그램의 일치 여부는 별도로 확인해야 합니다.**

### 기존 GX3의 ST 본문을 바꾼 사본 만들기

1. **열기**에서 보호되지 않은 FX5U `.gx3`를 고르고 수정할 ST 본문을 선택합니다. 본문과 블록의 식별자가 일치하는 경우 이전 빌드 이름도 표시합니다. 이름은 이전 빌드 시점의 정보이므로 본문 미리보기와 식별자도 확인하세요.
2. ST를 수정하고 F4로 구문을 검사합니다. **GX3 사본 저장**으로 새 이름을 지정하세요. 기존 파일은 덮어쓰지 않습니다. 원본이 외부에서 바뀌었으면 저장을 중단합니다.
3. 사본은 선택한 ST 본문을 갱신하고 이전 변환 결과를 제외합니다. 다른 ST 본문과 기존 라벨, 파라미터는 유지합니다. 사본을 다시 열어 편집한 내용을 확인할 수 있습니다. 이전 빌드 정보가 없는 사본에는 ‘이전 빌드 이름 미확인’이라고 표시됩니다. 한 본문이 여러 ST 블록에 나뉜 경우에는 합치는 과정에서 원본 구조를 잃을 수 있어 사본 저장을 지원하지 않습니다.
4. 라벨 편집을 적용하면 새 XML 문서가 됩니다. 이때는 GX3에 라벨 변경을 쓰지 않습니다. GX3 사본에는 기존 프로젝트의 라벨을 그대로 둡니다.

**이 사본은 소스 검토용입니다.** GX Monitor의 재열기와 데이터 보존을 확인했습니다. GX Works3에서의 재열기와 전체 재빌드는 아직 검증하지 못했습니다. 실행 파일과 부팅 설정이 필요한 CPU 프로그램 교체는 별도 단계입니다. [FX5 응용 매뉴얼 3.3절](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=54)

### F7이 지원하는 ST

`PROGRAM` 선언을 제외하고 GX Works3의 프로그램 본문을 작성합니다.

- 비트 대입과 논리 연산, 단순 비교, 16비트 대입·덧셈·뺄셈·비트 연산을 지원합니다. 대입 대상은 `M Y L B D R W`입니다.
- `IF / ELSIF / ELSE`, `CASE`와 범위, `FOR`, `WHILE`, `REPEAT`, `EXIT`, `CONTINUE`, `RETURN`을 지원합니다. FOR의 TO와 BY에는 정수 상수를 씁니다.
- `SET`, `RST`, `PLS`, `PLF`, `OUT_T`, `OUT_C`의 지원 범위는 인수를 순서대로 쓴 독립 호출입니다. 아래는 타이머 접점과 현재값을 읽는 예입니다.

```iecst
OUT_T(X0, TC0, K20);
M0 := TS0;
D100 := TN0;
```

타이머 설정값의 시간 단위는 CPU 설정에 따라 달라집니다. 사용자 정의 함수·FB, 문자열, 배열, 32비트·실수 연산, 곱셈·나눗셈·MOD, 임시 워드가 필요한 복합식은 빌드하지 않습니다. 미지원 구문은 F4를 통과해도 F7에서 오류가 날 수 있습니다. 래더와 시뮬레이터는 포함하지 않았습니다.

**빌드 결과**인 `.pcode`와 `.fx5code`에는 프로젝트 설정, 전체 프로그램 헤더, 소스와의 연결 정보가 없습니다. 확장자를 바꾸거나 GX3 내부 파일을 교체해 전송하면 안 됩니다. 주소 2048~4095에서 발생한 인코딩 길이 차이와 검증 범위는 [오프라인 검증 기록](OFFLINE.md)에 설명했습니다.

## 실물 FX5U 연결

1. 설비의 기존 프로젝트에서 내장 Ethernet의 **IPv4 주소**, **SLMP TCP 포트**, **Binary** 설정을 확인합니다. External Device Configuration에 SLMP Connection Module이 TCP로 설정돼 있어야 합니다. MELSOFT 전용 포트와 구분하세요. 앱은 주소나 포트를 추측하거나 설정을 변경하지 않습니다. 미설정 CPU는 별도 초기 설정이 필요합니다. [미쓰비시 iQ-F 통신 매뉴얼](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/sh082625eng/sh082625engj.pdf)
2. PC를 해당 설비망에 연결하고 앱에 주소와 포트를 입력합니다. 첫 조회는 `SM400, SD420`으로 시작할 수 있습니다. SM400은 상시 ON이고 SD420은 스캔 카운터입니다. [FX5 응용 매뉴얼 18.3절](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=150)
3. **모니터 시작**을 누릅니다. CPU 모델명과 코드를 확인한 뒤 현장에서 값을 알고 있는 주소와 대조합니다. ST의 직접 주소 또는 연결된 라벨에 커서를 놓고 **＋ 코드에서 추가**를 누르면 다음 조회부터 반영됩니다.
4. **중지**하면 표시값을 지우고 진행 중인 통신이 끝나는 대로 연결을 닫습니다. 주소를 삭제하거나 범위를 바꿀 때도 먼저 중지합니다.

| 모니터 주소 예 | 표기와 의미 |
| --- | --- |
| `X7-X10, Y10` | X/Y는 8진수입니다. X7과 X10은 연속된 두 점입니다. |
| `M0, L0, D100-D103, R1, SM400, SD420` | 10진수입니다. 비트는 ON/OFF, 워드는 무부호·부호 있는 16비트 정수와 HEX로 표시합니다. |
| `D200:DINT` | D200과 D201을 하나의 부호 있는 32비트 정수로 읽습니다. `D200-D201`은 각각 16비트인 별개 값 두 개입니다. |
| `B10, WFF, SB1, SW1` | 16진수입니다. |
| `TC0, TS0, TN0` | 타이머 코일, 접점, 현재값을 10진수 번호로 지정합니다. 적산 타이머는 `STC, STS, STN`입니다. |
| `CC0, CS0, CN0` | 카운터 코일, 접점, 현재값을 10진수 번호로 지정합니다. |

쉼표로 구분하여 중복 없이 총 64점까지 읽습니다. DINT는 두 점을 차지합니다. `D200:DINT, D201`처럼 주소를 겹쳐 입력하면 중단합니다. 범위별로 순서대로 읽고 **마지막 응답 후 1초** 뒤 다시 조회합니다. 짧은 펄스나 한 스캔의 동시 상태는 보장하지 않습니다. 변경된 값은 배경색과 점으로 한 번 강조합니다. 커서가 있는 모니터 주소의 값도 편집기 하단에 표시합니다.

연결이 거부되거나 시간이 초과되면 IP, 포트, TCP, 바이너리 설정을 확인하세요. 통신이 실패하면 모니터링을 멈추고 이전 값을 지웁니다. 실패한 단계나 주소와 16진수 PLC 종료 코드를 기록해 [FX5 SLMP 매뉴얼 4장](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56001/jy997d56001k.pdf)과 대조하세요. USB, 포트 검색, RUN/STOP, 프로그램 온라인 변경은 지원하지 않습니다.

## FX5U에서 값 변경하기

**실제 PLC 메모리에 한 번 기록합니다.** 내부 레지스터와 릴레이도 프로그램에 따라 기계 동작에 영향을 줄 수 있습니다. 주소의 용도와 인터록을 확인한 뒤, 설비에 영향을 주지 않는 시험 장비와 지정된 테스트 주소에서 먼저 확인하세요. [FX5 SLMP 안전 지침](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56001/jy997d56001k.pdf#page=3)

1. 실제 CPU의 모델명, 모델 코드, 접속 IP와 포트를 확인합니다. 모니터에서 값을 읽은 뒤 해당 행의 **변경**을 누릅니다. 고정 주소에 연결한 ST 라벨도 **＋ 코드에서 추가**로 먼저 모니터에 올리면 됩니다.
2. 조회 값과 새 값을 확인하세요. 단일 D는 `-32768~65535`의 10진수 또는 `0x0000~0xFFFF`의 16진수를 받습니다. `-1`, `65535`, `0xFFFF`는 모두 같은 16비트 값입니다. `D200:DINT`처럼 지정한 값은 부호 있는 10진수 `-2147483648~2147483647`로 입력합니다. M은 `0`, `1`, `OFF`, `ON` 중 하나를 입력합니다.
3. 주소를 표시한 **한 번 쓰기** 버튼을 눌러야 전송합니다. 조회 값이 바뀌면 변경 창이 닫히고 전송하지 않습니다. 입력한 값이 현재 값과 같거나 전송 직전 모델이나 값이 달라진 경우에도 쓰지 않습니다. Ctrl+S와 F7은 PLC에 전송하지 않습니다.
4. 쓰기 응답 후 같은 주소 범위를 다시 읽어 결과를 표시합니다. PLC 스캔이나 다른 장치가 값을 다시 바꿀 수 있습니다. 변경 전 조회와 쓰기는 별도 요청이므로 그 사이의 변경까지 차단하지는 못합니다.

| 표시 | 의미와 조치 |
| --- | --- |
| 재조회 일치 | 요청한 값이 직후 조회에서 확인됐습니다. 값을 강제로 유지하지 않습니다. |
| 재조회 불일치 | PLC의 쓰기 응답은 정상입니다. 현재 값을 확인하고 해당 주소를 갱신하는 프로그램이나 다른 장치를 점검하세요. |
| 쓰기 거부 | PLC가 오류 코드를 보냈습니다. 대상 주소와 PLC 접근 설정을 확인하세요. |
| 쓰기 결과 미확인 또는 재조회 실패 | 이미 반영됐을 수 있습니다. 다시 연결해 현재 값을 확인하세요. 앱은 쓰기를 자동 재시도하지 않습니다. |

모델명과 코드가 [미쓰비시 FX5U 모델 표](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56001/jy997d56001k.pdf#page=112)에 일치할 때 `D0~D7999`와 `M0~M7679`에 한 값씩 씁니다. DINT는 `D0~D7998`에서 시작하는 연속 2워드입니다. 이 범위에서도 실제 할당과 접근 가능 여부는 PLC 설정에 달려 있습니다. X/Y, 시스템 영역, 타이머·카운터, 나머지 디바이스는 조회만 가능합니다. 같은 모델명이 장비 고유 식별을 보장하지는 않습니다.

### 서보 설정과 PLC 디바이스의 관계

D는 데이터 레지스터이고 M은 내부 릴레이입니다. 특정 D·M 주소를 속도, 위치, 허가 신호 등으로 어떤 방식으로 사용하는지는 해당 설비의 ST 프로그램과 라벨에서 확인해야 합니다. 모니터에 나온 예제 주소에는 정해진 서보 용도가 없습니다. 32비트 지령이나 실수의 일부를 16비트 한 점으로 바꾸면 의도하지 않은 값이 될 수 있습니다.

예를 들어 [FX5 위치결정 매뉴얼 5.5절](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56301/jy997d56301g.pdf#page=115)의 `DRVA`는 16비트, `DDRVA`는 32비트 위치 및 속도 데이터를 받습니다. 위치나 속도가 **부호 있는 32비트 정수**로 저장됨을 확인한 경우에만 모니터 주소에 `D200:DINT`처럼 직접 입력합니다. 이 표기는 GX Monitor의 모니터 입력용입니다.

- D200이 하위 워드, D201이 상위 워드입니다. 두 워드를 한 요청으로 읽고 한 요청으로 씁니다. 변경 창에 두 주소를 모두 표시합니다. [FX5 워드 배치 예시](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55801/jy997d55801ac.pdf#page=35)
- **＋ 코드에서 추가**는 직접 주소를 한 점으로 추가합니다. 프로그램이나 라벨에서 자료형, 단위, 배율, 축 번호, 설비 허용 범위를 자동으로 추정하지 않습니다. DINT 입력 범위는 자료형의 범위입니다. 실제 위치·속도 허용 범위를 따로 확인하세요. 운전 중에 지령이 바뀌는 설비에서는 값 변경만으로 동작이 달라질 수 있습니다.
- REAL 등 실수 데이터는 지원하지 않습니다. 모니터의 DINT 지원과 F7의 ST 빌드 지원 범위는 별개입니다.

**앰프의 게인이나 전자기어비 등 앰프 내부 파라미터는 이 앱에서 직접 변경하지 않습니다.** [FX5 디바이스 설명](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=58)과 [MR-JE-A 앰프 파라미터 설명 예](https://dl.mitsubishielectric.com/dl/fa/document/manual/servo/sh030128/sh030128j.pdf)를 참고하세요.

## 소스에서 다시 빌드하기

사용자가 제공한 GX Works3 1.002C의 `GX Works3 (INSTALL)/Disk1/GXW3/data1.cab`과 같은 폴더의 나머지 설치 데이터를 그대로 둡니다. 작업 공간 루트에서 다음 명령을 실행합니다.

```bash
sudo apt install unshield
/usr/bin/python3 build.py
```

빌드 스크립트가 ST 문법, CPU 설정 DB, 영문 리소스와 `SUPPORT/PMC/MRC2`의 서보 설정 정의를 검증해 패키지에 넣습니다. `gx-monitor` 디렉터리만 `dpkg-deb`로 묶으면 필수 데이터가 빠집니다. 완성된 패키지는 설치 매체에서 변환한 데이터를 포함하므로 로컬 사용을 전제로 합니다. 제조사 DLL, 제품 키, 제3자 예제 프로젝트는 포함하지 않습니다.
# gh-works3
