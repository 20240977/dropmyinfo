# Orbit (오빗)

**내 PC 자료를 한곳에 모아 검색하고, 질문하고, 정리하는 로컬 전용 웹앱**

흩어진 문서·이미지·메모를 끌어다 놓으면 Orbit이 내용을 읽어 색인합니다. 그 뒤로는 파일 이름이 기억나지 않아도 내용과 뜻으로 찾고, 자료에 대해 질문하고, 관련 파일을 폴더로 모아 정리할 수 있습니다. 모든 처리는 이 PC 안에서만 이루어지고, 주소(`http://127.0.0.1:17831`)도 이 PC에서만 열립니다.

<p align="center">
  <img src="docs/images/explore-3d.png" width="480" alt="지식 탐험 3D 화면: 군집 중심의 항성과 자료 행성들">
  <br><sub>지식 탐험 3D: 군집 중심은 항성, 자료 하나하나는 행성</sub>
</p>

## 주요 기능

| 기능 | 설명 |
|---|---|
| 자료 모으기 | 파일·폴더 끌어다 놓기, 폴더 연결, 붙여넣기, 메모 작성. 원본은 읽기 전용 복사본으로 보관하고 PC의 실제 파일은 바꾸지 않음 |
| 내용 읽기 | PDF·Office 문서·이미지(OCR)·텍스트에서 글자를 뽑아 색인 (Apache Tika, OCR 서비스) |
| 검색 | 파일 이름·경로, 본문, 제목·태그·메모, **비슷한 뜻의 표현**(e5 임베딩 + pgvector)까지 한 번에 |
| 컴퓨터 비서 | "대학교 과제 관련 파일을 폴더로 모아줘"처럼 말로 시키면 계획을 보여 주고, 확인 후 PC 폴더에 복사 |
| 자료에 질문하기 | 저장한 자료를 근거로 답하고 출처를 함께 표시 (ChatGPT 연결, 선택) |
| 지식 탐험 | 자료를 형식·주제별 군집으로 묶어 **3D 우주(항성과 행성)** 또는 2D 지도로 보여 줌. 노드 2,000개에서 60fps |
| 안전장치 | 삭제는 삭제함으로(복원 가능), 버전 기록, 백업·복원, 로그에 민감 정보 남기지 않기, OneDrive 폴더 저장 거부 |

## 구성

```
apps/web            React + Vite 웹 화면 (three.js 3D 탐험)
services/py         FastAPI API + Dramatiq 작업자 (색인·검색·비서)
services/host-agent PC 상태를 알려 주는 선택형 호스트 에이전트
deploy              Docker Compose (web·api·worker·postgres(pgvector)·redis·tika·ocr·embedding)
scripts             설치·시작·멈춤·점검 PowerShell 스크립트
tests/e2e           Playwright 종단 간 시험 (시각 회귀·성능 포함)
docs                요구사항(PRD/SRS)·시스템 설계·구현 설계·구현 계획·설치 안내
```

## 실행 방법 (Windows)

준비물: Docker Desktop(WSL2), Git, [uv](https://docs.astral.sh/uv/) (`winget install astral-sh.uv`)

```powershell
git clone https://github.com/20240977/dropmyinfo.git
cd dropmyinfo
uv run --with huggingface_hub python scripts/fetch_models.py D:\OrbitData   # 임베딩 모델 받기(약 1.1GB, 한 번만)
scripts\start.ps1 -DataRoot D:\OrbitData                                    # 처음에는 빌드에 10~20분
```

브라우저에서 `http://127.0.0.1:17831`이 열리면 **Orbit 시작**을 누릅니다. 멈출 때는 `scripts\stop.ps1`, 다음부터는 `scripts\start.ps1 -NoBuild`로 빠르게 시작합니다. 자세한 내용은 [설치·운영 안내](docs/INSTALL.md)에 있습니다.

## 시험

```powershell
cd services/py; uv run pytest            # API·도메인 단위 시험
cd apps/web; npx vitest run              # 웹 단위 시험
cd tests/e2e; npx playwright test        # 종단 간 시험(앱이 켜져 있어야 함)
```

## 문서

- [요구사항 명세 (PRD/SRS)](docs/DropMyInfo_PRD_SRS.md)
- [시스템 설계](docs/DropMyInfo_System_Design.md)
- [구현 설계](docs/DropMyInfo_Implementation_Design.md)
- [구현 계획 (Phase 1~48)](docs/DropMyInfo_Implementation_Plan.md)
- [설치·운영 안내](docs/INSTALL.md)

> 개발 중 이름은 DropMyInfo였고 2026-11-30에 Orbit으로 바꿨습니다. 저장소·폴더·내부 코드 이름(`dropmyinfo`)은 그대로입니다.
