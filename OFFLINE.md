# FX5U 오프라인 검증 기록

## 실물 연결 전 검사

저장소 루트에서 다음 명령을 실행합니다. 첫 명령은 CLI와 두 축 수치 모형을 검사합니다. 둘째 명령은 저장소 루트의 FX5U 시뮬레이터 패키지를 임시 폴더에 풀어 검사합니다. 마지막 명령은 새로 빌드한 GX Monitor와 FX5U Simulator를 같은 경로에 설치한 환경에서 실행합니다. 가상 화면에는 `xvfb`, `xauth`, `dbus-run-session`이 필요합니다.

```bash
/usr/bin/python3 -B -m unittest discover -s tests -p 'test_*.py' -v
/usr/bin/python3 -B fx5u-sim/verify.py -v
dbus-run-session -- xvfb-run -a /usr/bin/python3 -B tests/verify_monitor.py -v
```

| 검사 | 검증 기준 |
| --- | --- |
| `tests/test_gx.py` 16건 | 프로젝트 사본과 원본 해시, 라벨과 주소, 축과 앰프 교체, 유효 범위, 잘못된 숫자, 빌드 재현성, 누락 또는 변조된 파일, 미지원 CPU 형식을 검사합니다. FX5U 명령 구간은 5가지 주소 배치에서 각각 71개 입력을 기존 시뮬레이터로 실행해 D 워드 8,000개 전체를 대조합니다. |
| `fx5u-sim/verify.py` 16건 | 타이머와 카운터, 4축 명령, 동시 지령, 감속 정지, 재기동, 반전, 과속과 스캔 실패 복구를 검사합니다. 속도와 가감속 시간 96개 조합을 두 방향으로 실행합니다. |
| `tests/verify_monitor.py` 8건 | 기존 XML 및 ST와 기준 바이트, GTK 검토 창과 CLI의 결과, 앰프 25개 형식의 2,821개 항목, PA08 모드에 따른 편집 제한, PID 16개 루프와 4축 설정의 저장 및 재열기를 검사합니다. |
| `tests/test_coordination.py` 2건 | 명세 12절의 가상 두 축 모형에서 400개 조합 중 144개를 지령 제한으로 제외합니다. 선정에 사용하지 않은 궤적의 종합 점수는 기준 0.139568, 개별 추종 기준 0.101293, 두 축 공동 기준 0.078529입니다. 좌우 응답을 바꿔 대칭성도 검사합니다. |

통신 검사는 테스트가 만든 `127.0.0.1` 임시 포트와 메모리 속 응답만 씁니다. 다른 CPU의 응답, 값 변경, 취소 시에는 쓰기 요청이 0건이어야 합니다. 쓰기 후 응답 유실, PLC 거부, 재조회 실패 또는 불일치 시에는 같은 쓰기를 재전송하지 않습니다. 실제 PLC와 앰프에는 연결하지 않습니다.

**확인하지 못하는 범위**도 있습니다. 합성 GX3 입력은 읽기 코드와 원본 보존을 검사합니다. 실제 iQ-R GX3, CPU가 실행할 전체 프로그램, 실기 펌웨어별 설정 적용·유지 여부는 미확인입니다. 카탈로그에 기록된 값과 허용 범위는 장비에 저장되거나 현재 활성화된 값을 알려 주지 않습니다. 위 수치 모형의 계수는 무차원이며 서보 게인으로 사용할 수 없습니다. 실제 배선과 회전 방향, 엔코더와 부하, 제동·리미트·비상 정지, 간섭, 통신 지연과 스캔 시간은 별도 현장 검증이 필요합니다.

## gx에서 재사용하는 코드와 근거

기존 `fx5u-sim/verify.py`의 출발점은 11건 통과입니다. 다음 표의 Python 패키지는 `gx-monitor/usr/lib/python3/dist-packages/` 아래에 있습니다.

| 경로 | 확인한 동작 |
| --- | --- |
| `gxstudio/_editor.py` → `gxst/_gx3.py`, `gxst/_xml.py` | `Editor.load_source`가 `GXProject` 또는 `XMLProgram`으로 본문과 라벨을 읽습니다. `gxtool/_project.py`도 이 두 리더를 호출합니다. `examples/Counter.xml`의 Qty는 D100, InSensor는 X10입니다. |
| `gxparams/_project.py`, 루트 `gx_catalog.py` | `Parameters.load`, `import_table`, `field`, `problems`와 `parameter_catalog`가 기존 FX5U 및 앰프 설정을 다룹니다. 새 두 축 예제의 모듈 배치와 단위는 예제의 JSON에서만 왔습니다. |
| `gxst/_parser.py`, `gxst/_compiler.py`, `gxst/_encoder.py` | `parse`와 `encode`를 공유합니다. 기존 F7은 `compile_source`, 새 C0의 DINT 복사는 `gxtool/_plc.py`와 `gxtool/_compiler.py`를 거칩니다. |
| `fx5u-sim/usr/lib/fx5u-sim/fx5sim/_image.py` | `decode`는 4바이트 스텝 수가 붙은 FX5 명령 구간을 풉니다. GX3의 `_qpg_title`은 이전 빌드 제목 레코드만 확인합니다. 두 경로에서 전체 프로그램 파일을 재구성할 수는 없습니다. |
| `gx-monitor/usr/bin/gx-monitor`, 시뮬레이터 `fx5sim/_link.py` | 기존 앱의 `Monitor.poll`, `read_devices`, `write_once`와 시뮬레이터의 `LocalLink`가 통신을 담당합니다. `gx`는 이 경로를 호출하지 않습니다. |

`COPY_TEST`는 D6~D7을 D100~D101로 복사하는 합성 입력입니다. FX5UCPU용 C0은 LD SM400과 MOV를 워드마다 한 번씩 내보내고 END로 끝냅니다. `gxtool/_compiler.py`의 별도 디코더가 명령 경계와 피연산자를 IR과 대조합니다. 아래 FX5U 기록은 기존 명령 인코딩의 근거이며 R04CPU나 완전한 프로그램 이미지에 대한 검증을 포함하지 않습니다.

## 현재 확인할 수 있는 범위

`Counter.st`와 `Counter.xml`의 본문은 같은 로직을 사용합니다. GX Monitor가 생성한 명령 목록을 설치본의 FX5용 변환기에 넣고, 중간 코드와 CPU용 명령 바이트를 비교했습니다. 이 절차는 명령 인코딩을 검증합니다. GX Works3가 ST 원문을 직접 최적화했을 때 생성하는 코드, PLC 스캔에 걸리는 시간, 물리 출력의 동작까지 검증하지는 않습니다.

| 산출물 | 크기 | SHA-256 |
| --- | --- | --- |
| `examples/Counter.pcode` | 162 B | `ffbec3cb8023d5c17f70a3c232fcda81114167b9684442bda97dad721cc6fbff` |
| `examples/Counter.fx5code` | 64 B | `66dd7864f6451d2c679f9785da36f03c9183924032fef9e13a5a716d01dc3bd9` |

`.pcode`는 공통 명령과 피연산자 레코드입니다. `.fx5code`는 GX Monitor에서 정한 검토용 확장자로, 4바이트 리틀 엔디언 스텝 수와 16비트 명령 워드로 구성됩니다. 30스텝이면 4 + 30 × 2 = 64바이트입니다.

## 설치본에서 확인한 구성

제공된 `Disk1/GXW3.txt`는 GX Works3 1.002C를 가리킵니다. 설치 프로그램을 실행하지 않고 InstallShield 구성 요소를 분리했습니다. [REA](https://github.com/morluto/rea)의 `inspect-managed-members`로 관리형 어셈블리의 호출 관계를 확인하고 네이티브 코드 생성기와 장치 데이터베이스를 별도로 분석했습니다.

| 위치 또는 구성 요소 | 확인한 내용 |
| --- | --- |
| `Controller.Converter.Managed.FrontEnd.ST.Impl.dll` | `StToMilTranslator.Translate`가 파싱, 구문 트리 변환, 분석, 최적화, 중간 명령 생성 단계를 거칩니다. |
| `Utility.Managed.Translator.Parser.CommonTranslator.dll` | GOLD 형식의 ST 문법을 사용합니다. 설치본의 ST 테이블은 152,187바이트이며 기호 301개, 어휘 상태 386개, 문법 규칙 327개, 구문 상태 462개입니다. |
| `Controller.Converter.Native.BackEnd.dll` | 중간 명령 로딩과 디바이스 분석은 별도 단계입니다. |
| `Cpu.mdb`, `InstructionFXV.mdb` | FX5UCPU의 제품 ID 83, CPU 식별자 528(0x210), 프로그램 용량 64,000스텝과 기본 디바이스 범위를 확인했습니다. 실제 구성과 예약 영역은 프로젝트에 따라 다릅니다. |
| `ECCodeGeneratorWFXV.dll` | FX5용 명령을 공통 P-code와 CPU 표현 사이에서 변환합니다. |
| `PLCDataOperation` 계열 | 프로그램과 소스 정보, CPU 및 시스템 파라미터 처리, 검증이 구분됩니다. |

`build.py`는 ST 테이블의 SHA-256이 `e6ba7caab08b4fc8bec709c71ef721fd8f476e87d8bc3f84231c1e7dacce90c3`인지 확인합니다. 패키지는 필요한 상태 전이와 규칙을 `grammar.z`에 저장합니다. 주석, 식별자, 시간 리터럴 처리와 자료형 검사, ST에서 명령 목록을 생성하는 코드는 Python으로 구현했습니다. [미쓰비시 ST 설계 매뉴얼](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55701/jy997d55701k.pdf#page=58)과 [FX5 명령 매뉴얼](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55801/jy997d55801aa.pdf#page=134)을 함께 참조했습니다.

## 명령 단위 비교

독립된 x86 메모리 환경에서 사용자 설치본의 `ECCodeGeneratorWFXV.dll` 변환 함수만 호출했습니다. 파일 SHA-256은 `03d2182753fb5935b07173e1ec761e8a551934bf2fd8807f002c7a2aaa1c9a55`입니다. 분석 도구와 DLL은 앱 실행에 필요하지 않습니다.

1. GX Monitor가 생성한 IL 명령 목록을 설치본의 `ChangeILToPcode`에 넣어 공통 명령 레코드를 얻었습니다.
2. `ChangeCommonProgToCPU`로 변환한 명령 구간을 GX Monitor의 결과와 바이트 단위로 대조했습니다.
3. GX Monitor가 만든 CPU 명령 구간을 `ChangeCPUProgToCommon`으로 역변환해 명령 종류, 순서, 피연산자와 레코드 크기를 확인했습니다.

| 비교 대상 | 예제 수 | 설치본의 정방향 변환과 바이트 일치 | 역변환한 명령과 피연산자 일치 |
| --- | ---: | ---: | ---: |
| 분기, 논리, 산술, 디바이스 조합 | 14 | 13 | 14 |
| 레지스터 주소 경계 | 9 | 6 | 9 |
| 양수·음수와 16비트 상수 | 12 | 12 | 12 |
| 반복문, 탈출과 반환 | 5 | 5 | 5 |
| 타이머, 카운터, 비트 명령 | 6 | 6 | 6 |
| 합계 | 46 | 42 | 46 |

**차이가 난 4건**은 모두 D2048~D4095 범위가 포함된 예제입니다. 이 환경에서 설치본이 만든 짧은 명령을 다시 해석하자 `MOV D3000 D4095`의 주소가 `D9144 D10239`로 바뀌었습니다. R과 SD에서도 같은 주소 구간에 대해 별도로 확인했습니다. 원인이 설치본 버전, 호출 환경, 해석 방식 중 어디에 있는지는 확정하지 못했습니다. GX Monitor는 D/R/SD 2048~4095에 긴 주소 형식을 명시적으로 사용합니다. 이 형식은 역변환에서 원래 주소가 유지됐고 스텝 수와 코드 길이가 달라질 수 있어 빌드 창에서 경고합니다. 실제 CPU에서의 해석은 아직 확인하지 못했습니다.

## 공개 프로젝트와 교차 확인

- [INVEO의 FX5U BoxID 프로젝트](https://github.com/INVEO-company/BoxID-Clocker---Mitsubishi-GxWorks3---Sample-Poroject-)에서 CPU와 ST 저장 구조를 확인했습니다. `Config.xml`의 FX5U/528을 확인한 뒤 압축 파일 안의 `*_STDB.db`에서 `StBlocks`를 순서대로 읽고 `LabelData.db`에서 수동 할당된 단일 전역 BOOL/INT 주소를 추출했습니다. 두 ST 본문 모두 F4를 통과했고 24개의 고정 주소를 XML로 옮겼습니다. 문자열과 FB가 포함된 두 본문 전체의 F7 빌드는 지원하지 않습니다.
- [CPIDLE의 FX5U 예제](https://github.com/CPIDLE/GX3Editor_v0) 중 `templates/TEST_0.gx3`의 기본 로직과 같은 `Y0 := M0 OR M1;`을 빌드했습니다. `ProgramFilePCode.pcode`와 `Program.qpg` 안의 공통 명령 43바이트가 일치했습니다. 설치본으로 전체 QPG를 변환한 결과에서도 해당 명령 구간 7스텝, 18바이트가 일치했습니다. 원본은 래더로 작성된 예제입니다. 비교에 소스 편집기나 시뮬레이터를 사용하지 않았습니다.
- [PLCopen의 IEC 61131-10 스키마](https://www.plcopen.org/downloads/)로 예제와 라벨 변경 후 XML을 검증했습니다. 규격에 지정된 상대 네임스페이스에 대해 `xmllint`가 경고를 표시하며 스키마 검증은 통과했습니다. [GX Works3의 XML 교환 기능](https://dl.mitsubishielectric.com/dl/fa/document/manual/plc/sh081215eng/sh081215engaq.pdf#page=149)은 버전에 따라 다릅니다. 해당 1.002C 설치본에서 실제로 다시 불러오는 시험은 하지 않았습니다.

### GX3 소스 변경

REA로 `StEditorControl.SaveSource`, `ProgramSource.SaveBody`, `StStorage.Save` 호출을 따라갔습니다. 설치본의 `Melco.GXW3.Entity.Managed.Storage.dll`에서 기존 본문은 `GetStBlock`, `set_Data`, `UpdateBlock`, `Commit` 순으로 처리합니다.

원본에 저장된 빌드 이름을 표시할 때는 단일 프로그램 블록의 `PouLinkOrder.info`에서 POU 식별자를 읽고, 대응하는 `*_StepInfo.db`의 `T_Block`에서 본문 ID 및 블록 GUID를 확인합니다. ST 데이터베이스의 파일명 및 `StBlocks.id`와 일치해야 합니다. FX5U용 QPG 0x0204 헤더의 섹션 목록에서 태그 `0x10006`에 기록된 이름을 읽습니다. BoxID 원본의 두 본문에서 `ProgPou`, `Keypad`를 확인했습니다. 현재 ST와 이전 빌드 결과의 일치 여부를 판정하는 기능은 없습니다.

GX Monitor는 새 사본에서만 선택한 단일 `StBlocks` 레코드의 `data`를 수정합니다. 이전 프로그램을 새 소스의 변환 결과로 오인하지 않도록 `ConvertData`, `*_MilDB.db`, `*_StepInfo.db`는 제외합니다. 저장 전 SQLite 무결성과 재개방 후 ST 본문 및 주소표를 확인합니다.

공개 BoxID 예제에서 두 본문을 하나씩 변경해 확인했습니다. 각 사본에서 선택한 레코드의 id와 pos는 유지됐습니다. 이전 변환 결과 36개 항목을 제외하고 나머지 60개 항목의 내용은 원본과 동일했습니다. 이 비교는 예제의 소스 보존만 검증합니다. GX Works3에서 내부 변환 정보를 다시 만드는 과정이나 CPU 전송 검증은 포함하지 않습니다.

## Ubuntu와 통신 확인

Ubuntu 26.04.1 LTS amd64 사용자 공간을 PRoot로 격리해 APT로 패키지를 설치했습니다. Xvfb에서 GTK 앱을 열어 편집과 저장, GX3 본문 선택, XML 라벨 편집과 재열기, F4/F7을 확인했습니다. 커널과 일부 글꼴은 호스트 환경을 사용했습니다.

로컬 TCP에서 [FX5 SLMP 매뉴얼](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56001/jy997d56001k.pdf) 형식의 응답을 제공하고 요청 프레임을 바이트 단위로 대조했습니다. 모니터링은 기종 조회 `0101H`와 디바이스 일괄 읽기 `0401H`를 사용합니다. FX5U-32MR/ES(0x4A21), X/Y/M/D 혼합 7점, 중간 주소 추가, 부호 표시, 값 변경 강조, 종료 코드 0xC051 수신 후 표와 편집기 값 초기화를 확인했습니다. 이 로컬 응답기는 제품에 들어 있지 않습니다.

### 0.4.0의 D·M 쓰기 검증

모니터와 같은 TCP 연결에서 [FX5 SLMP 매뉴얼 4.2절](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56001/jy997d56001k.pdf#page=75)의 디바이스 쓰기 명령 `1401H`로 D 1워드, DINT로 명시한 D 2워드, M 1비트 중 한 값만 변경합니다. FX5U 모델명과 코드, 변경 전 값을 다시 읽은 뒤 값을 쓰고 응답과 즉시 재조회한 결과를 별도로 검사합니다. 장비 상태에 대한 원자적 비교·갱신을 제공하지 않습니다.

Ubuntu 26.04.1에 설치한 GTK 앱에서 로컬 TCP 상대와 주고받은 실제 요청을 검사했습니다. D100은 4660에서 -1로, M0은 OFF에서 ON으로 바꾸는 요청을 확인했습니다. 취소, 허용 범위 밖의 입력, 확인 사이에 기존 값이 바뀐 경우, 정상 응답 뒤 재조회 불일치, PLC 오류 응답, 응답 도중 연결이 끊긴 경우도 확인했습니다. 출력 Y10에는 변경 버튼을 표시하지 않습니다. 검증 대상은 앱 동작과 통신 프레임이며 실물 FX5U의 쓰기 허용 여부와 물리적인 동작은 확인하지 않았습니다.

부호 있는 32비트 정수도 확인했습니다. `D100:DINT`에서 하위 워드가 같고 상위 워드만 바뀐 경우 쓰기 요청을 보내지 않았습니다. 값이 유지되는 경우 `-123456`을 연속 2워드 값 `C0 1D FE FF`로 한 번 보낸 뒤 같은 값으로 재조회했습니다. 상·하위 워드에 대한 중복 등록, `D7999:DINT`, 32비트 범위를 벗어난 수는 거부했습니다. 두 워드 전송은 하나의 SLMP 요청이며 PLC의 스캔 전체에서 값을 고정하지 않습니다. [FX5 SLMP 워드 쓰기](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56001/jy997d56001k.pdf#page=77)

## 0.5.0의 설정표와 편집기

### 설치본과 매뉴얼의 적용 범위

- `gx_catalog.py`는 설치본의 `ParameterDB.db` 및 영문 `ParameterData.Impl_RC2.dll`을 SHA-256으로 확인합니다. CPU, 메모리 카드, Ethernet, 입력 응답 시간, 아날로그 입출력, 고속 입출력과 하위 표를 포함한 12개 정의에서 항목명, 설명, 단위, 초기값, 선택 목록과 조건을 읽어 `parameters.z`를 만듭니다. 편집 가능 항목 수에는 축별·채널별·행별 반복이 포함됩니다.
- 서보 설정은 해시를 확인한 `SUPPORT/PMC/MRC2/data1.cab`과 `data2.cab`에서 영문 MR 계열의 공개 설정 25개 형식, 총 2821개 항목을 가져왔습니다. 같은 계열의 리니어·다이렉트 드라이브 등은 별도 형식입니다. PA08 한 항목으로 결정되는 전체 필드 잠금과 선택지 설명을 반영했습니다. 모든 운전 모드의 복합 조건이나 16진수의 예약 비트까지 검증하지 않습니다.
- PID는 설치본에 없는 후속 기능입니다. [FX5 응용 매뉴얼 36.6절](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=620)과 [설정 주의사항](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=654)을 기준으로 16개 설정의 기본·응용 표를 구성했습니다. 직접 입력값으로 비교 가능한 샘플링 시간과 출력 주기, 출력 상·하한, 필수 항목과 간접 주소의 중복을 검사합니다. CPU 스캔 시간, 실제 간접 지정값, 펌웨어와 프로그램의 다른 주소 할당은 검사하지 않습니다.
- 외부 장치 연결 구성, 장치 메모리 용량 배분, 프로그램과 부팅 파일 등록 등 별도 편집기가 필요한 항목에는 미지원 표시가 나옵니다. 시리얼 통신과 추가 모듈 구성 편집도 포함하지 않습니다. `.gxparam`에는 설치본 기준 변경값만 기록됩니다. 이 파일로 PLC의 프로젝트나 앰프를 복원할 수 없습니다.

### GX3 읽기와 로컬 동작 확인

공개 [CPIDLE FX5U 예제](https://github.com/CPIDLE/GX3Editor_v0)의 `TEST_0.gx3`에서 `.w3pa` 소스 레코드의 번호를 설치본의 `NodeIDTbl`과 대조했습니다. 위치결정 기본표에서 4축 128칸 중 고정 출력 단자 4개를 제외한 124개와 1축 데이터 표의 1001개를 가져왔습니다. 최고속도 항목은 17925~17928이며 이 예제의 값은 모두 100000입니다. [INVEO BoxID 예제](https://github.com/INVEO-company/BoxID-Clocker---Mitsubishi-GxWorks3---Sample-Poroject-)에서는 Ethernet 설정을 읽었고, 위치결정 항목이 없으면 기존 작업을 유지한 채 오류가 나는 것을 확인했습니다. 이 검사는 두 예제의 해당 표에 한정됩니다. `CPU.PRM`, `SYSTEM.PRM`, `UNIT.PRM`은 생성하거나 수정하지 않습니다.

Ubuntu 26.04.1의 GTK 화면에서 파일 탭 이동, 찾기·바꾸기, 구문 검사, 축 단위와 출력 할당, 서보 게인 편집 조건, PID 설정 전환, 잘못된 X 주소와 중복 주소 거부, `.gxparam` 저장·재열기를 확인했습니다. [FX5 위치결정 매뉴얼](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56301/jy997d56301g.pdf#page=58)에 따라 1축 최고속도를 SD5516부터 2워드로 조회했습니다. 로컬 TCP 응답에서 100000을 수신해도 편집값 50000은 유지되고, 모니터를 중지하면 수신값이 지워졌습니다. SD는 조회 전용입니다. 사진 속 주소와 게인은 동작 확인용입니다.

## 실물 연결 후 확인할 내용

- CPU 형명, 펌웨어, IP, 설정된 SLMP TCP 포트를 기록하고 `SM400, SD420`과 이미 알고 있는 X/M/D의 값을 대조합니다. 다른 기종, 연결 거부, 오류 코드가 나오면 해당 정보를 남깁니다.
- 프로그램 호환성 검증에는 동일한 FX5U용 ST 원문, 고정 주소 라벨과 CPU 파라미터, 정상 빌드 후 저장한 보호되지 않은 프로젝트와 대응하는 백업이 유용합니다. 프로젝트에 저장된 변환 결과가 현재 소스와 같은 시점인지도 확인해야 합니다.
- PLC가 연결돼도 명령 구간만으로 프로그램 전송이 완성되지는 않습니다. 프로그램 단위 연결 정보, 할당된 디바이스와 라벨, 소스와의 대응, 파라미터와 무결성 정보를 포함한 완성 파일을 별도로 검증해야 합니다. 디바이스 단일 값 쓰기는 ST 프로그램을 교체하지 않습니다. [FX5 응용 매뉴얼 25.2절](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d55401/jy997d55401ah.pdf#page=238)에 설명된 SD 카드 부팅 경로에도 부팅 설정과 완전한 프로그램 파일이 필요합니다.
