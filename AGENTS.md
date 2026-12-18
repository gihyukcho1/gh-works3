# 작업 지침

## 스킬 사용

사용자가 스킬을 지정하지 않아도 아래 표에서 현재 작업에 필요한 스킬을 골라 적용한다. 작업을 시작할 때 선택한 스킬의 `.agents/skills/<스킬 이름>/SKILL.md`를 읽는다. 스킬 지침이 사용자 요청이나 이 파일의 작업 지침과 충돌하면 사용자 요청과 프로젝트 지침을 우선한다.

| 작업 | 스킬 | 적용 기준 |
| --- | --- | --- |
| 기능 구현, 버그 수정, 리팩터링 | [karpathy-guidelines](.agents/skills/karpathy-guidelines/SKILL.md) | 실제 호출 경로와 전제를 확인하고 요청을 충족하는 최소 범위만 수정한다. |
| 모듈 설계, 공개 API 변경 | [codebase-design](.agents/skills/codebase-design/SKILL.md) | 동작을 책임질 모듈을 정하고 호출자가 알아야 할 구현 세부사항을 줄인다. |
| 변경 전 확인 사항 선정, 코드 리뷰 | [code-review](.agents/skills/code-review/SKILL.md) | 기대 동작과 확인 방법을 정하고, 변경으로 발생할 수 있는 구체적인 결함을 검토한다. |
| 코드 단순화 | [code-simplifier](.agents/skills/code-simplifier/SKILL.md) | 현재 변경분이나 사용자가 지정한 범위에서 동작을 유지하며 중복과 복잡도를 줄인다. |
| 코드 주석 작성 및 검토 | [antislop-code](.agents/skills/antislop-code/SKILL.md) | 설계 이유, 단위, 제약 등 필요한 정보를 남기고 코드를 그대로 설명하는 주석은 줄인다. |
| README, 사용자 문서, UI 작성 및 검토 | [antislop](.agents/skills/antislop/SKILL.md) | 사용자가 판단하거나 행동하는 데 필요한 정보를 명확히 전달하고 중복과 근거 없는 표현을 제거한다. |

## 작업 범위와 확인

- Git 이력은 조사하지 않는다. 현재 상태에서 관련 코드만 읽고 원인과 수정 지점을 정해 바로 구현한다.
- 실행과 테스트는 최소화한다. 실행이 필요하면 먼저 VS Code에 설정된 환경을 확인하고 해당 환경을 사용한다.
- 정적 분석 요청에서는 코드를 실행하지 않고 소스의 논리와 문법만 검토한다.
- 요청 없이 테스트, 벤치마크, 기능을 추가하거나 범위를 넓히지 않는다. 필요한 최소 확인만 하고 마친다.

## GX 오프라인 작업

- PLC 프로젝트를 다룰 때는 저장소 루트의 `./gx --json capabilities`를 먼저 확인한다. Python 3.11 이상과 `dpkg-deb`가 있으면 별도 설치 없이 동작한다. GTK, 통신 서비스, GX Works3를 시작할 필요가 없다.
- `./gx --project 경로 --json capabilities`로 해당 파일의 CPU, 미지원 사유와 가능한 단계를 확인한다. iQ-R의 R04CPU와 iQ-F의 FX5UCPU를 구분한다. 전체 계획은 [GX_CODEX_TOOLCHAIN.md](GX_CODEX_TOOLCHAIN.md), 현재 지원 범위와 명령은 [README](README.md)를 따른다.
- 원본에서 `inspect`, `symbols`, `refs`로 근거를 찾는다. 새 임시 폴더 아래에 `export` 또는 `param set`으로 사본을 만든다. ST와 라벨은 사본에서만 편집한다. `validate --level project`와 `diff`로 결과를 확인한다.
- 종료 코드와 JSON의 `status`, `diagnostics`, `last_completed_stage`를 함께 읽는다. `partial`이면 생성된 중간 파일과 부족한 근거를 구분해 보고한다. 예제와 중간 산출물을 설비에 전송하지 않는다.

## 구현 규칙

- 오류를 숨기는 우회 경로나 대체 동작을 만들지 않는다. 문제가 있으면 명시적으로 예외를 발생시킨다.
- YAML 등 설정 파일의 필수 키는 직접 조회한다. `config.get("xxx", 10)`처럼 코드에서 임의의 기본값을 지정하지 않는다. 키가 누락되면 오류가 발생해야 한다.
- 함수 매개변수에 기본값을 지정하지 않는다. 함수나 클래스에 사용자가 요청하지 않은 옵션을 추가하지 않는다.
- `if`문은 필수이거나 사용자가 명시적으로 요청한 경우에만 작성한다.
- 모듈 간에는 최소한의 공개 API만 사용한다. Python 프로젝트의 각 패키지를 별도 라이브러리로 취급하고, 다른 패키지의 클래스나 함수는 해당 패키지의 `__init__.py`에서 공개한 것만 가져온다.
- 함수 선언과 호출에서 인자가 5개 이하이면 한 줄로 쓴다. `print`, `raiseError`, `enumerate` 등의 인자를 세로로 나열하지 않는다. 80단어 이내의 단일 명령문은 한 줄로 쓴다.

## PyTorch

- `load_state_dict`를 호출할 때는 반드시 `strict=True`를 명시한다.
- 행렬 곱셈에는 `@` 대신 `torch.einsum`을 사용한다.
- 텐서의 크기나 형상을 검증하는 코드를 추가하지 않는다.
- `torch.linalg`를 사용하지 않는다.
- 데이터 타입과 디바이스는 학습 또는 실행 스크립트에서 제어한다. 설정 파일에 넣지 않는다.
