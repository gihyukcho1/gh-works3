# gh-works3

Codex 같은 AI 에이전트가 미쓰비시 PLC 프로젝트와 서보 설정을 다룰 때 쓰는 도구 모음입니다.

## Codex로 시작하기

Codex에서 `gh-works3` 폴더를 열고 아래 예시처럼 요청하세요.
읽기와 쓰기를 연습하려면 먼저 같은 PC에서 [FX5U Simulator(`fx5u-sim`)](fx5u-sim/README.md)를 실행하세요.

### 컴파일 (Compile)

> `tests/fixtures/copy_i32_fx5u`를 FX5UCPU용으로 컴파일하고 명령 목록을 보여 줘.

`./gx`의 `build --target FX5UCPU --emit code`는 32비트 정수 복사 예제의 명령 코드와 목록을 만듭니다.
결과는 오프라인 검토용입니다.
**PLC에서 프로그램을 가져오거나 PLC로 전송하는 기능은 없습니다.**

### PLC 값 읽기 (Read)

> `./gx-read`로 시뮬레이터의 D100과 D101을 읽어 줘.

`./gx-read --slmp 127.0.0.1:15001 D100 D101`은 두 주소의 현재 값을 한 번 읽습니다.
실제 FX5는 설정된 통신 방식에 따라 `--slmp` 또는 `--modbus`를 사용합니다.

### PLC 값 쓰기 (Write)

> GX Monitor에서 시뮬레이터의 D101에 3을 쓰는 방법을 알려 줘.

GX Monitor(`gx-monitor`)에서 FX5U의 D 레지스터나 M 릴레이를 조회하세요.
해당 행에서 **변경**을 누르고 새 값을 입력한 뒤 **한 번 쓰기**를 누르세요.
명령줄에서는 PLC에 값을 쓸 수 없습니다.
**실제 PLC에 값을 쓰면 설비가 움직일 수 있습니다.**

### 서보 파라미터 수정

> `examples/two_axis` 사본에서 오른쪽 서보의 속도 루프 게인(PB09)만 900 rad/s로 바꿔 줘.
> 원본과 비교해 줘.

`./gx`의 `param get servo`로 설정값을 읽고 `param set servo`로 프로젝트 사본에 저장합니다.
**실제 서보 앰프에는 전송하지 않습니다.**

## `./gx` 명령어

Linux에서 Python 3.11 이상과 `dpkg-deb`가 필요합니다.

| 작업 | 명령어 |
| --- | --- |
| 지원 기능과 CPU 확인 | `capabilities`, `target list`, `target show` |
| 프로젝트 생성, 확인 및 내보내기 | `init`, `inspect`, `export`, `source` |
| 축과 프로그램 조회 | `axis list`, `axis show`, `plc list`, `plc show` |
| 라벨과 주소 사용 위치 찾기 | `symbols`, `refs` |
| 모션 및 서보 파라미터 조회와 수정 | `param list`, `param get`, `param describe`, `param set` |
| 코드와 프로젝트 검사, 변경 내용 비교 | `check`, `validate`, `diff` |
| 컴파일, 결과 검사 및 시뮬레이션 | `build`, `artifact inspect`, `simulate` |

## PLC 없이 실행하는 예제

`gh-works3` 폴더에서 실행하세요.
두 예제 모두 원본을 그대로 둡니다.
`--project`는 읽을 파일이나 폴더를 지정하고 `--out`은 사본을 저장할 위치를 지정합니다.
`--json`은 결과를 JSON으로 출력합니다.

### D7을 읽는 코드 찾기와 오른쪽 축 가속 시간 변경

D7은 32비트 변수 `dRightCommand`의 상위 16비트입니다.
`refs D7`으로 이 변수를 읽는 위치(`plc/MAIN.st` 2행)를 찾습니다.
`param set motion`은 사본에서 오른쪽 축의 가속 시간(`Pr.9`)만 **1000 ms에서 1200 ms로** 바꿉니다.
이 작업은 D7 값이나 서보 앰프 설정을 바꾸지 않습니다.

<details>
<summary>사본을 만들고 원본과 비교하는 명령어</summary>

`set -eu`는 명령이 실패하거나 설정하지 않은 변수를 사용하면 스크립트를 중단합니다.
`base`는 원본 폴더이고 `work`는 `mktemp -d`로 만든 임시 폴더입니다.
`capabilities`로 지원 기능을 확인한 뒤 `$work/candidate`에 변경본을 만듭니다.
`validate`는 사본을 검사하고 `diff`는 원본과 달라진 항목을 보여 줍니다.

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

</details>

### Counter.xml에서 카운터가 증가하는 조건 찾기

`symbols`로 `InSensor`(X10), `HoldInput`(X7), `Qty`(D100)의 주소를 확인합니다.
`plc show Counter`로 카운터 코드를 봅니다.
**X10이 켜져 있고 X7이 꺼져 있는 동안** 매 스캔마다 D100이 1씩 증가합니다.

<details>
<summary>XML에서 변수와 ST 코드를 확인하는 명령어</summary>

`inspect`로 XML의 프로그램 이름(`Counter`)과 언어(`ST`)를 확인합니다.
`export`는 `$work/review`에 검토용 사본을 만듭니다.

```bash
work=$(mktemp -d)
./gx --project examples/Counter.xml --json inspect
./gx --project examples/Counter.xml --json export --out "$work/review"
./gx --project "$work/review" --json symbols
./gx --project "$work/review" --json plc show Counter
```

</details>
