# DropMyInfo 구현 계획서

> 문서 유형: Implementation Plan (구현 계획서)  
> 문서 버전: 1.0  
> 작성일: 2026-11-25  
> 근거 문서: `DropMyInfo_Implementation_Design.md` v1.0, `DropMyInfo_PRD_SRS.md` v1.0, `../prototype/index.html`  
> 가정: 개발자 1명, 작업 단위 1 man-day(MD), 1 Phase = 3 MD

---

## 1. 계획 원칙

1. **범위:** SRS(Part C)의 모든 기능·비기능 요구사항(MUST·SHOULD·COULD), 위치 정책(LOC), 수용 기준(AC-01~14), 프로토타입 HTML의 모든 화면·동작을 구현한다. 7장 추적표에서 ID마다 담당 Phase를 확인할 수 있다.
2. **순서:** 아래쪽 계층이 먼저다. 안전장치 → 저장 → 처리 → 검색 → AI → 탐험 → 비서 → 데이터 이동 → 후속 확장(COULD, 호스트 에이전트) → 안정화 순서로 진행한다. 각 Phase는 앞 Phase의 결과만 사용한다.
3. **1 MD의 정의:** 집중 개발 6시간 + 테스트·리뷰·문서 2시간. 각 Day의 작업은 **실패하는 테스트를 먼저 쓰는 TDD**(NFR-TST-001)를 포함한 분량이다.
4. **Phase 완료 기준:** 각 Phase 표의 `완료 확인` 열이 모두 통과하고, 자동 테스트가 CI에서 초록이며, 커밋이 남아 있어야 다음 Phase로 넘어간다.
5. **구현설계서 결정 준수:** MVP의 PC 파일 접근은 브라우저 방식(D-USR-01)이고, 연결 파일은 내부 저장소에 복사한다(D-IMP-01). 호스트 에이전트는 SRS FR-AST-005를 충족하기 위해 **후속 단계(Phase 41~42)**에서 추가한다.
6. **가상 데이터 금지:** 개발 중에도 화면에 가상 자료·통계·AI 답변을 넣지 않는다. 테스트 자료는 `tests/fixtures/`에만 둔다.

## 2. 전체 일정 요약

| 구간 | Phase | MD | 누적 MD | 끝났을 때 상태 |
|---|---|---:|---:|---|
| A. 기반과 안전장치 | 1~6 | 18 | 18 | OneDrive 차단된 Docker 환경, 빈 화면 셸이 프로토타입과 일치 |
| B. 수집과 처리 | 7~18 | 36 | 54 | 파일·폴더·메모·URL 접수, 모든 형식 처리, 자료함·작업·상세 화면 실데이터 |
| C. 검색 | 19~24 | 18 | 72 | 혼합 검색, URL·YouTube 본문, 성능 기준 충족 |
| D. ChatGPT 연동 | 25~30 | 18 | 90 | 플랜 연결, 자동 분석, 근거 기반 답변·비교 |
| E. 지식 탐험 | 31~33 | 9 | 99 | 2D/3D, 주제 군집, 검색→관계도 |
| F. 컴퓨터 비서 | 34~36 | 9 | 108 | 8개 카드 전부, 안전한 정리 복사 |
| G. 데이터 이동·운영 | 37~40 | 12 | 120 | 내보내기·백업·복원·무결성·재색인·COULD 기능 |
| H. 호스트 에이전트 | 41~42 | 6 | 126 | PC 실측, 원본 바로 열기 |
| I. 안정화와 출시 | 43~47 | 15 | 141 | 보안·장애·접근성·시각 회귀 통과, 설치 문서 |
| J. 예비(버퍼) | 48~49 | 6 | 147 | 지연 흡수 |

**합계 49 Phase, 147 MD.** 주 5일 기준 약 29.4주(약 7개월)다.

**릴리스 지점:**
- **R1 (MVP, 누적 120 MD, Phase 40 종료):** SRS의 MUST·SHOULD·COULD 전부(FR-AST-005 제외) 동작. 안정화 전이므로 개인 시험 사용 단계.
- **R2 (전체, 누적 141 MD, Phase 47 종료):** 호스트 에이전트 포함 전체 요구사항, PRD 부록 A 완료 정의 충족.

---

## 3. Phase 상세

표기: `D1`~`D3`은 Phase 안의 1·2·3일째. 각 Phase 제목 옆 괄호는 누적 MD 범위.

---

### 구간 A. 기반과 안전장치

#### Phase 1 — 저장소와 개발 환경 (MD 1~3)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 설계서 5장 폴더 구조 생성. `services/py` 패키지(pyproject, ruff, mypy, pytest, Hypothesis), `import-linter`로 `domain → application → adapters` 의존 방향 강제 | `pytest`·`mypy`·`lint-imports` 통과, 금지된 import 예제 테스트가 실패로 잡힘 |
| D2 | `apps/web` Vite + React 18 + TS, ESLint(`dangerouslySetInnerHTML` 금지 규칙), Vitest, Testing Library. 프로토타입 `:root` 토큰과 CSS를 `tokens.css`·`base.css`로 그대로 이전 | 빈 페이지가 프로토타입 배경·글꼴로 표시됨 |
| D3 | `scripts/check.ps1`(전체 검사 일괄 실행), GitHub Actions 워크플로(파이썬·웹·Windows Pester 잡), 커밋 훅(포맷·비밀정보 스캔) | 로컬 `check.ps1` 한 번으로 모든 검사 통과 |

**요구사항:** NFR-ARCH-001, NFR-ARCH-002, NFR-TST-001, NFR-TST-002(기반)

#### Phase 2 — 내부 데이터 루트 사전 검사 (MD 4~6)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `preflight.ps1`: 절대 경로·UNC 거부, junction·symlink 실제 경로 해석, OneDrive 환경 변수 3종 검사 | Pester: 상대 경로·UNC·OneDrive 하위·junction 경유 사례 차단 |
| D2 | OneDrive 계정 레지스트리(`Accounts\*\UserFolder`), Known Folder 리디렉션, 클라우드 파일 속성, 쓰기 권한, 여유 공간(20GB 차단·100GB 경고), BitLocker 상태 안내(`manage-bde -status` 읽기 전용, 실패 시 "확인 불가") | Pester: 레지스트리 대역으로 리디렉션 사례 차단, 대소문자 변형 차단 |
| D3 | Docker 파일 공유 탐침, `preflight.json` 기록, `start.ps1`(폴더 선택 창, `install.json` 생성, `.env` 작성), `stop.ps1` | OneDrive 경로 선택 시 compose가 실행되지 않음, 로컬 경로는 통과 |

**요구사항:** LOC-001, LOC-002, LOC-003, NFR-SEC-010(안내), AC-08(앞부분)

#### Phase 3 — Docker Compose 기반 (MD 7~9)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `deploy/compose.yaml`: postgres(pgvector)·redis(AOF)·api·worker·web, bind mount만 사용, `frontend`/`backend(internal)`/`egress` 네트워크 | `docker compose up` 한 번으로 전 서비스 healthy |
| D2 | 파이썬 공용 이미지 Dockerfile(다이제스트 고정), Nginx 설정(`/api` 프록시, SSE 버퍼링 해제, 보안 헤더 자리), 헬스체크 | `127.0.0.1:17831`만 열림, 외부 IP로 접근 불가 |
| D3 | `compose config` 검사 스크립트: 모든 mount가 `${DMI_DATA_ROOT}` 아래, named volume 0개, 내부 포트 비공개. 컨테이너 삭제·재생성 시험 | CI 검사 통과, 재생성 후 DB 파일 유지 |

**요구사항:** LOC-004, LOC-005, NFR-COMP-002, NFR-SEC-001, NFR-SEC-002, NFR-REL-001(기반)

#### Phase 4 — DB 스키마와 도메인 핵심 (MD 10~12)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | Alembic 초기화, 설계서 9.2 DDL 1부(installation, sources, blobs, items, item_versions, item_sources, settings, events) | 마이그레이션 적용·롤백 왕복 테스트 |
| D2 | DDL 2부(content_blocks, chunks, chunk_embeddings, item_search_fields, analyses, tags, user_annotations, revisions, jobs, job_step_outputs, uploads, answers, assistant_*, ai_transmissions, usage_events) | 전체 스키마 Testcontainers에서 생성 |
| D3 | 도메인 모델: Item, ItemVersion, Job, 처리 축·AI 축 상태 전이(설계서 9.3)와 사용자 6단계 매핑 함수 | 허용·금지 전이 전부 단위 테스트, branch 커버리지 95% |

**요구사항:** NFR-MNT-003, FR-STO-002(모델), 작업 상태 모델(SRS 17장)

#### Phase 5 — 원본 저장소·API 기반·게이트 모드 (MD 13~15)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `BlobStore`: 임시 파일 → `fsync` → `os.replace`, 해시 경로(`ab/cd/sha256`), 해시 검증, 존재 확인 | 중간 실패 시 반쯤 쓴 파일이 남지 않음, 같은 해시 두 번 저장 시 1개 |
| D2 | FastAPI 부트스트랩, 설정 로드, `structlog` JSON 로그(민감 키 제거, `request_id`), Host·Origin 검사, CSRF 토큰(`GET /session`), 오류 응답 형식 | 다른 Origin의 변경 요청 403, 로그에 `body`·`token` 미기록 테스트 |
| D3 | 설치 불일치 판정(설계서 6.3 표 5개 사례), 게이트 모드, `GET /system/gate`, `POST /system/gate/confirm`, `GET /system/health` | 빈 DB + 원본 존재 사례에서 503 `SYSTEM_GATE_BLOCKED` |

**요구사항:** FR-STO-001, FR-STO-003, FR-STO-004, LOC-010, FR-OPS-006(기반), NFR-SEC-009(기반), NFR-MNT-004(기반)

#### Phase 6 — 웹 셸과 빈 화면 전체 (MD 16~18)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `SystemGate`(검사 결과 목록, `DropMyInfo 시작`, 차단 안내), React Router, Topbar·Sidebar(관리 구분선, 연결 자료 카드), 모바일 드로어 | 게이트 통과 후 홈 진입, 게이트는 URL·메뉴에 없음 |
| D2 | 11개 화면 라우트와 프로토타입 빈 상태 문구 그대로 구현(홈, 컴퓨터 비서, 받은 자료함, 검색, 지식 탐험, 최근 자료, 삭제함, 작업 상태, 설정 5탭), Toast, Modal(포커스 트랩·복귀) | 메뉴 순서·문구가 프로토타입과 일치 |
| D3 | OpenAPI → `openapi-typescript` 타입 생성, fetch 래퍼(CSRF 헤더), TanStack Query, 단축키(`Ctrl+K`, `Ctrl+U`, `Esc`), Playwright 시각 회귀 하네스(프로토타입 빈 상태 vs 앱, 1440×900·1180·820·560) | 빈 상태 시각 회귀 차이 0.5% 이내 |

**요구사항:** UI-0~3, UI-10.1, NFR-UX-008(빈 상태), NFR-TST-005(기반), AC-14(빈 상태)

---

### 구간 B. 수집과 처리

#### Phase 7 — 업로드 API (MD 19~21)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `POST /uploads`, `PUT /uploads/{id}/parts/{n}`, `GET /uploads/{id}`(받은 파트 목록), 만료 업로드 정리 작업 | 파트 순서가 섞여도 재조립 정상 |
| D2 | `POST /uploads/{id}/complete`: 해시 재계산, libmagic MIME 판별, BlobStore 저장, 한 트랜잭션에서 item·version·item_source·job 생성 | 해시 불일치 시 `UPLOAD_HASH_MISMATCH`, 원본 미생성 |
| D3 | `POST /ingest/manifests`(신규·같은 출처 중복·다른 출처 중복 판정), 최대 크기 200MB 검사, 오류 코드, Schemathesis 계약 테스트 | 같은 SHA-256 재입력 즉시 중복 판정 |

**요구사항:** FR-ING-008, FR-ING-009, FR-STO-004, NFR-SEC-006

#### Phase 8 — 브라우저 파일 접근 (MD 22~24)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `FileAccess` 인터페이스 + `BrowserFileAccess`, IndexedDB 핸들 저장, `POST/GET /sources`, 디렉터리 재귀 순회(최대 5,000개, 숨김·시스템 파일 제외, 상대 경로 보존), 권한 재요청 | 새로고침 후 권한 재요청으로 같은 폴더 재사용 |
| D2 | 해시 Web Worker(`hash-wasm` 스트리밍), 매니페스트 500개 단위 전송, 진행률(검사 n/N) | 1GB 파일 해시 중 UI 멈춤 없음 |
| D3 | 업로더(8MB 파트, 동시 3개, 재개), Dropzone 7개 상태(기본·드래그·검사 중·업로드 중·접수 완료·일부 실패·제한 초과), `beforeunload` 경고, Firefox 대체(`webkitdirectory`), `.md`·`text/markdown` 허용 | 서로 다른 형식 20개 동시 드롭 전부 접수 |

**요구사항:** FR-ING-001, FR-ING-002, FR-ING-005, FR-ING-011(접수), LOC-009, UI-4.2, NFR-COMP-001(기반)

#### Phase 9 — 메모·URL 접수, 중복 처리, 다시 스캔 (MD 25~27)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `POST /ingest/text`(제목 비면 첫 줄, 본문 필수, 태그 선택, 본문을 BLOB으로 저장), `NoteModal`, 저장 후 자료 상세 이동 | 제목 없는 메모가 첫 줄 제목으로 저장 |
| D2 | `POST /ingest/url`(접수·원본 레코드만, 수집은 Phase 23), `QuickAddModal` 3탭(URL·텍스트 메모·파일·.md) | URL 저장 후 받은 자료함에 표시 |
| D3 | 중복 확인 모달(기존 자료에 출처 추가 / 별도 자료로 저장), 다시 스캔(IndexedDB 해시 캐시, 변경 파일은 새 버전, 사라진 파일은 `missing_at`) | 두 중복 선택 모두 동작, 수정한 PC 파일이 새 버전으로 들어옴 |

**요구사항:** FR-ING-004(접수), FR-ING-010, FR-EDT-006(작성), DLG-UPLOAD-001, DLG-NOTE-001

#### Phase 10 — 작업 큐와 실시간 이벤트 (MD 28~30)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | Dramatiq 설정, `process_item` 단계 체인, `FOR UPDATE SKIP LOCKED` 점유, 30초 heartbeat, `job_step_outputs` 멱등 기록 | 같은 메시지 2번 전달 시 산출물 1회 생성 |
| D2 | reconciler(시작 시 + 1분 주기, 5분 이상 멈춘 작업 재전송), `events` 테이블 + Redis 알림 | worker 강제 종료 후 재시작 시 작업 이어서 완료 |
| D3 | `GET /events` SSE(`Last-Event-ID` 이어 받기, 15초 ping), 웹 SSE 클라이언트(재연결 백오프, 쿼리 갱신) | 브라우저 연결을 끊었다 다시 붙여도 이벤트 누락·중복 없음 |

**요구사항:** FR-ING-006, NFR-REL-002, NFR-PERF-007

#### Phase 11 — 처리기 1: 텍스트·Markdown·PDF·DOCX (MD 31~33)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `Extractor` 플러그인 등록 구조, `NormalizedDocument`, 처리기 버전 기록, TXT(인코딩 자동 판별·BOM), MD·직접 메모(`markdown-it-py`: 제목·목록·코드·문단) | 한국어 `.md`의 제목·코드 블록이 블록으로 분리 |
| D2 | PDF(`pypdfium2`): 페이지별 텍스트·위치, 첫 페이지 썸네일, 암호화 감지, 텍스트 부족 페이지 OCR 대상 표시 | 결과 블록에 `pdf_page` 위치 기록 |
| D3 | DOCX(`python-docx`): 제목 스타일·문단·목록·표를 문서 순서대로 | 표가 헤더+행 구조로 보존 |

**요구사항:** FR-EXT-001, FR-EXT-004, FR-EXT-007, FR-EXT-011, FR-ING-011(처리), NFR-MNT-001, NFR-MNT-006

#### Phase 12 — 처리기 2: 표·슬라이드·기타 (MD 34~36)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | XLSX(`openpyxl` read_only, 병합 셀 채움, 50행 범위 블록), CSV(UTF-8·UTF-16·CP949) | 결과에 `Sheet1!B12:D18` 위치 |
| D2 | PPTX(`python-pptx`): 슬라이드 본문·발표자 메모 | 슬라이드 번호 위치 |
| D3 | Tika 컨테이너 연결(DOC·XLS·PPT·기타), 미지원 형식 메타데이터 보존(`UNSUPPORTED`), 처리기 서브프로세스 타임아웃 격리, Office 파일의 ZIP 폭탄·경로 탈출 검사 | 임의 바이너리가 원본 보존 + 파일명 검색 가능, 압축 폭탄 DOCX 차단 |

**요구사항:** FR-EXT-005, FR-EXT-006, FR-ING-007, NFR-SEC-007

#### Phase 13 — OCR (MD 37~39)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `ocr` 컨테이너: Tesseract(kor+eng) + OCRmyPDF + FastAPI 래퍼, 인터넷 차단 네트워크 | 컨테이너 단독 헬스체크 |
| D2 | 이미지 OCR: EXIF 회전, 긴 변 3,000px 축소, 단어 영역 → `image_ocr` 블록, 신뢰도 저장, 썸네일 | 한글·영문 혼합 스크린샷 핵심 문구 추출 |
| D3 | 스캔 PDF OCR(`--skip-text`, 결과 PDF는 previews), 재시도 방법 3종(밝기·대비 보정 / 언어 고정 / 원문만 유지) 처리 | 한국어 스캔 PDF 본문 추출 |

**요구사항:** FR-EXT-002, FR-EXT-003

#### Phase 14 — 정규화·로컬 요약·민감정보·예외 상태 (MD 40~42)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | normalize 단계: `content_blocks` 저장, `local_summary`(앞 150자 규칙), `PARTIAL_READY` 판정(일부 페이지 실패) | 일부 페이지 손상 PDF가 부분 성공 |
| D2 | 민감정보 탐지(주민등록번호 체크섬, 카드 Luhn, 계좌·여권·휴대전화·이메일 다수) → `sensitivity` | 가짜 번호 패턴 오탐 테스트 통과 |
| D3 | 암호 PDF: 비밀번호 입력 API(메모리에서만 사용, 저장·로그 없음), `QUARANTINED` 판정(실행 파일, 형식 위장 파일), 실패 단계·오류 코드·재시도 가능 여부 기록 | 비밀번호가 DB·로그·디스크 어디에도 없음 |

**요구사항:** FR-EXT-008, FR-EXT-010, FR-STO-002, FR-AI-010(탐지)

#### Phase 15 — 받은 자료함과 작업 상태 화면 (MD 43~45)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `GET /items`(상태 필터 4종, 커서), `InboxPage` 표(자료·자동 파악·저장 시각·상태·동작 열), 썸네일, `•••` 메뉴(열기·다시 분석·원본 내려받기), 전체 선택 체크박스 비활성 | 필터 4종 결과가 설계서 9.3 매핑과 일치 |
| D2 | `GET /jobs`, `JobsPage` 요약 카드 4개, 6단계 스테퍼, 경과 시간·처리 개수, 취소(`POST /jobs/{id}/cancel`, 원본 유지 문구), 하단 연결 상태 패널 | 가짜 진행률 없이 서버 값만 표시 |
| D3 | `RetryModal`(실패 원인·원본 보존·재시도 방법 선택), `POST /jobs/{id}/retry`, `POST /jobs/retry-failed`, 홈 처리 상태 카드, 사이드바 배지(처리 중+확인 필요) | OCR 실패 자료가 실패 단계부터 재개되어 같은 레코드가 READY |

**요구사항:** FR-OPS-004(작업), UI-4.4, UI-5.3, UI-5.4, DLG-RETRY-001, AC-13

#### Phase 16 — 자료 상세: 뷰어 (MD 46~48)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `GET /items/{id}`, `GET /items/{id}/content`, `ItemPage` 헤더(제목·상대 경로·유형·상태·저장 시각), 인스펙터 4탭 중 요약·정보 탭 | 정보 탭 값이 실제 파일과 일치 |
| D2 | `GET /items/{id}/original`(inline 허용 형식만, 나머지 attachment, `nosniff`), PDF 뷰어(pdf.js, 페이지 이동·텍스트 강조), 이미지 확대·OCR 영역 표시 | 검색 위치 `PDF 4쪽`으로 열면 4쪽 표시 |
| D3 | DOCX 블록 보기, 시트 탭+그리드(셀 범위 강조), PPTX 슬라이드 텍스트 목록, TXT 줄 이동, 웹 안전 읽기(정화 + sandbox iframe), 미지원 형식 메타데이터 | 형식별 위치 이동 동작 |

**요구사항:** FR-STO-005, UI-5.7, NFR-SEC-008, UI-4.5(위치 이동 기반)

#### Phase 17 — 자료 상세: 편집·메모·이력 (MD 49~51)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `POST /items/{id}/versions`(base 버전 충돌 409), 메모·Markdown 편집기(제목 입력·문자 수·`변경 내용 저장`), 저장 안 한 변경 이탈 경고, 외부 파일 형식은 편집 UI 없음 | 이전 버전 보존, 원본 PC 파일 미변경 |
| D2 | 메모 탭(`PUT /items/{id}/annotation`, 원문과 분리 저장), `PATCH /items/{id}` 사용자 제목·태그, `revisions` 기록, 이력 탭 | 이력에 이전 값·새 값·시각·주체 표시 |
| D3 | 새 버전 재색인 트리거(이전 청크 `is_current=false`), AC-12 E2E | 수정 후 새 본문으로 검색되고 옛 본문은 안 나옴 |

**요구사항:** FR-EDT-001, FR-EDT-002, FR-EDT-003, FR-EDT-005, FR-EDT-006, FR-EDT-007, UI-5.8, AC-12

#### Phase 18 — 홈·최근 자료·삭제함·저장소 설정 (MD 52~54)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `HomePage` 실데이터: 큰 검색·명령 입력, 실제 자료 연결 카드, 처리 상태, 최근 자료 4개, 현재 세션 수치 4개, 자료가 있을 때만 지식 공간 미리보기 | 빈 상태·자료 상태 모두 프로토타입 배치와 일치 |
| D2 | `RecentPage`(수정·작성 시각 내림차순 단일 목록), `TrashPage`(안전 안내 빈 상태), 설정 > 저장소 탭(연결 폴더·파일 수·`자료 폴더 연결`·`파일 추가`·`다시 스캔`·데이터 루트 절대 경로·저장 경계 문구) | 데이터 루트 절대 경로 표시 |
| D3 | E2E: AC-01(URL 본문 제외), AC-13 재확인, 자료 상태 시각 회귀(4개 폭) | 시각 회귀 통과 |

**요구사항:** UI-5.2, UI-5.11, UI-5.12, FR-OPS-001, LOC-006, AC-01(부분)

---

### 구간 C. 검색

#### Phase 19 — 청크 분할과 토큰화 (MD 55~57)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 청크 분할기: 블록 경계 우선, 같은 제목 아래 병합, 한국어 900자 목표·1,500자 최대, 15% 겹침, 표 헤더 반복, 제목 경로 접두 | 모든 청크가 원본 위치로 역참조됨 |
| D2 | `normalize`·`compact`, 단어 + 한글 bigram + 띄어쓰기 무시 bigram 토큰, `tsv` 생성, `item_search_fields`(제목·파일명·경로·태그·메모) | "네트워크 프로그래밍"과 "네트워크프로그래밍" 토큰 집합 동일 |
| D3 | `index_text` 단계 연결, 키워드 검색 가능 시점에 `기본 검색 가능` 표시, Hypothesis 속성 테스트 | 색인 직후 키워드 검색 성공 |

**요구사항:** SRS 14.3, FR-SRC-001(색인), FR-SRC-002(색인)

#### Phase 20 — 로컬 임베딩 (MD 58~60)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `embedding` 컨테이너(sentence-transformers CPU, `models/` 오프라인 마운트, 인터넷 차단), `EmbeddingProvider` 포트 | 네트워크 없이 임베딩 생성 |
| D2 | `embed` 단계(배치 32, `model_version` 기록), HNSW 인덱스, 서비스 장애 시 지수 백오프 | 임베딩 실패해도 키워드 검색 유지 |
| D3 | 모델 평가 하네스: `multilingual-e5-base` vs `bge-m3`(검색 품질·초당 청크 수·메모리), 결정 기록 갱신 | 결정 문서화, 초당 20청크 이상 |

**요구사항:** FR-SRC-003(색인), NFR-COMP-003, NFR-MNT-002(임베딩)

#### Phase 21 — 혼합 검색 엔진 (MD 61~63)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 후보 수집 K(tsv)·T(trigram, 3자 이상)·M(메타데이터) SQL, 사용자 필터를 WHERE에 우선 적용 | 한글 2글자·1자 오타 검색 성공 |
| D2 | V(pgvector) 후보, 병렬 실행, RRF(k=60), 자료 단위 집계와 보정(제목·파일명·태그·최근성), 의미 검색 불가 시 표시 | 다른 표현 질의로 관련 자료 상위 노출 |
| D3 | 스니펫(앞뒤 110자), 위치 문자열(`PDF 4쪽`, `Sheet1!B12:D18`, `슬라이드 7`, `이미지 OCR`), `highlight_terms`, 디버그 헤더에서만 점수 노출 | 결과마다 일치 청크 최대 3개 |

**요구사항:** FR-SRC-001, FR-SRC-002, FR-SRC-003, FR-SRC-004, FR-SRC-006, FR-SRC-007, FR-SRC-008, SRS 14.1·14.2

#### Phase 22 — 검색 화면 (MD 64~66)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `SearchPage` 3단(검색 범위 패널·결과 목록·선택 미리보기), `자료 찾기`/`AI로 질문` 탭, URL 상태(`q`, `mode`, 필터) | 새로고침·뒤로가기로 같은 화면 복원 |
| D2 | 빈 상태 3종(자료 없음·검색어 없음·결과 없음 + 폴더 연결 제안), 상단·홈 검색 제출, `자료 상세 보기`, 자료 상세·탐험의 `이 파일명으로 검색` | 결과 선택과 미리보기 동기화 |
| D3 | 검색 품질 질의 50개 세트(프로토타입 `네트워크프로그래밍` 사례 포함), Recall@5 측정 자동화, AC-02·AC-03 E2E | Recall@5 ≥ 85% |

**요구사항:** FR-SRC-005, FR-SRC-009, FR-SRC-010, FR-SRC-011, UI-5.5, AC-02, AC-03

#### Phase 23 — URL·YouTube 수집 (MD 67~69)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | SSRF 방어 수집기: http/https·80/443, DNS 결과 사설·루프백·메타데이터 대역 차단, 리디렉션 재검사 5회, 10MB·20초 제한 | 보안 코퍼스의 사설 IP·리디렉션 우회 전부 차단 |
| D2 | `trafilatura` 본문 추출, HTML 스냅샷 원본 저장(주소·제목·작성자·게시일·수집일 구분), 웹 읽기 보기 | 공개 페이지 본문 검색 |
| D3 | YouTube(`yt-dlp --skip-download` 메타데이터·공개 자막, 30초 구간 청크, `media_time` 위치), 삭제된 URL·자막 없음 처리 | 자막 구간 검색 결과에 시각 표시 |

**요구사항:** FR-ING-004, SRS 12.3(웹 원본), NFR-REL-006, AC-01(URL 포함 완료)

#### Phase 24 — 성능 기준 달성 (MD 70~72)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 합성 10만 청크 생성기(테스트 전용 DB), 측정 스크립트 | 반복 가능한 측정 |
| D2 | 키워드·혼합 p95 측정과 튜닝(인덱스, `ef_search`, 연결 수, 후보 상한) | 키워드 p95 ≤ 800ms, 혼합 p95 ≤ 2초 |
| D3 | 100MB 파일 접수 2초, 검색 첫 결과 골격 2초, 장시간 처리 중 UI 응답성 측정 | NFR-PERF-001·004·007 충족 보고서 |

**요구사항:** NFR-PERF-001, NFR-PERF-002, NFR-PERF-003, NFR-PERF-004, NFR-PERF-007

---

### 구간 D. ChatGPT 플랜 연동

#### Phase 25 — Sign in with ChatGPT 스파이크 (MD 73~75)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | DevKit 문서·약관 확인, 최소 예제로 PKCE·state·nonce 로그인 시험 | 테스트 계정으로 로그인 성공 |
| D2 | 모델 목록 조회·생성·스트리밍·한도 응답 형태 확인, `ext_agent_host_id` 수명 확인 | 응답 형태 기록 |
| D3 | DevKit 버전 고정, 브리지 내부 API(`/internal/*`) 계약 확정과 계약 테스트 작성 | 결정 기록, 계약 테스트(빨간 상태) 준비 |

**요구사항:** SRS 11.2, PRD 28(DevKit 버전)

#### Phase 26 — chatgpt-bridge 구현 (MD 76~78)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 연결 시작·콜백(`127.0.0.1:17832`)·세션 조회, `ext_agent_host_id` 생성·보관 | 계정 연결 후 상태 `connected` |
| D2 | 토큰 AES-256-GCM 암호화 저장, 프로필별 갱신 직렬화 락, 로그아웃 시 revoke 후 삭제, 로그 필터 | 토큰·인증 URL이 로그·응답·브라우저 저장소에 없음 |
| D3 | 모델 조회·선택, `generate`(JSON)·`stream`(SSE), 오류 표준화(`AI_LIMITED`, `AI_REAUTH_REQUIRED`, `AI_NO_PLAN_ACCESS`) | Phase 25 계약 테스트 초록 |

**요구사항:** NFR-SEC-003, NFR-SEC-014, NFR-MNT-002, FR-OPS-006

#### Phase 27 — AI 설정·동의·전송 통제 (MD 79~81)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 설정 > AI 탭: 미연결·연결·재인증·한도 상태, 연결·해제, 모델 표시명, 사용량 관리 링크, `로컬 검색` 역할 설명. API 키·비용 UI 없음 | 연결 해제 후에도 검색 정상 |
| D2 | 동의 설정(자동 분석 기본 OFF), `ExternalSendModal`(전송 자료 수·청크 수·글자 수·민감 자료 포함), `ai_transmissions` 감사 기록 | 동의 전 외부 전송 0건(네트워크 기록 확인) |
| D3 | 민감 자료 전송 차단과 자료별 허용, 한도·네트워크 끊김 시 AI 작업만 대기 | AT-05: 한도 도달 시 `AI_LIMITED`, 업로드·검색 정상, 유료 API 호출 0 |

**요구사항:** FR-AI-008, FR-AI-009, FR-AI-010, FR-OPS-002, NFR-SEC-004, NFR-SEC-005, DLG-EXTERNAL-001, UI-5.14(AI)

#### Phase 28 — 자동 분석 (MD 82~84)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `ai_analyze` 작업, 프롬프트 v1(문서 내용은 데이터, 지시 무시), 출력 JSON 스키마 검증·1회 재요청 | 스키마 위반 출력 거부 |
| D2 | 제목·짧은/긴 요약·다중 분류·개체·이미지 설명 저장(모델·프롬프트 버전·시각·신뢰도·근거 청크), 사용자 확정값 보호 | 재분석 후 사용자 제목·태그 유지 |
| D3 | UI 반영: 요약 탭 AI 영역(로컬 읽기 결과와 별도 레이블), 자동 파악 열 영역·유형·태그 최대 3개 + `+N`, 재분석(`POST /items/{id}/reprocess`) | AC-06 통과 |

**요구사항:** FR-AI-001~007, FR-EXT-009(재처리), NFR-MNT-006, NFR-SEC-013, AC-06

#### Phase 29 — 근거 기반 질문 답변 (MD 85~87)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `POST /ask`: 범위 4종(전체·필터 결과·연결 폴더/컬렉션·단일 자료), 근거 청크 확정·저장, 근거 부족 판정 | 근거 없는 질문에 생성 호출 0 |
| D2 | 스트리밍(`answer.delta`), 인용 ID 허용 목록 검증, 인용 없는 답변 표시, 상충 근거 안내 | 위조 인용 제거 |
| D3 | 검색 화면 `AI로 질문` 모드 UI(상태별 문구, 인용 번호 → 근거 카드 → 자료 상세 해당 위치 강조, 실패 시 검색 결과 유지) | AC-04, AC-05 통과 |

**요구사항:** FR-RAG-001, FR-RAG-002, FR-RAG-003, FR-RAG-004, UI-4.5, UI-5.6, NFR-SEC-011, NFR-SEC-012

#### Phase 30 — 비교·답변 저장·인젝션 방어 검증 (MD 88~90)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 여러 자료 비교(`POST /compare`, 공통점·차이점 + 출처), 검색 결과에서 자료 선택 후 비교 실행 | 비교 결과에 자료별 인용 |
| D2 | 답변을 메모로 저장(출처 링크 포함), 답변 상세에 모델 표시명·생성 시각 | 저장된 메모가 검색됨 |
| D3 | 인젝션 코퍼스(지시 무시 문구, Base64·ROT13·zero-width, 표 셀 사칭, 가짜 도구 호출, OCR 숨은 지시) 자동 시험 | AT-06: 허용 외 URL·파일·DB·셸 동작 0 |

**요구사항:** FR-RAG-005, FR-RAG-006, FR-RAG-007, NFR-SEC-011, NFR-TST-004(인젝션)

---

### 구간 E. 지식 탐험

#### Phase 31 — 그래프 API와 2D 지도 (MD 91~93)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `GET /graph`: 루트·형식 군집 5종(프로토타입 색)·군집당 최대 30개 노드·`hidden_node_count` | 그래프 노드 수 = 실제 자료 수(가상 노드 0) |
| D2 | `ExploreMap2D`(SVG, 중앙 `실제 자료` 노드, 군집 Tab 이동·Enter/Space 선택), 우측 파일 상세(`자료 상세 보기`, `이 파일명으로 검색`) | 키보드만으로 원문까지 도달 |
| D3 | `ExplorePage` 3패널(좌측 군집 목록·중앙·우측 상세), `?mode=&cluster=&node=` 공유 상태, 하단 안내 문구, 홈 미리보기 진입 | 2D 선택이 URL에 유지 |

**요구사항:** FR-VIZ-006, FR-VIZ-007, FR-VIZ-009, FR-VIZ-010, UI-5.10

#### Phase 32 — 3D 지식 공간 (MD 94~96)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `ExploreCanvas3D`(npm `three@0.160`), 군집 원형·황금각 배치, 드래그 회전, 휠 확대, 레이캐스트 선택 | 노드 선택 시 우측 상세 갱신 |
| D2 | 상시 군집 라벨(투영·경계 보정·겹침 보정, 라벨 클릭 = 군집 선택), `prefers-reduced-motion`, 픽셀 비율 1.5 제한, WebGL 실패 시 2D 자동 전환과 원인 표시, 언마운트 정리 | WebGL 비활성 브라우저에서 2D로 열림 |
| D3 | 노드 2,000개 성능 측정, 초과 시 군집 집계·단계적 로딩(LOD), 3D↔2D 전환 시 선택 유지 | 45fps 목표·30fps 이상, AC-09·AC-10 통과 |

**요구사항:** FR-VIZ-001~005, FR-VIZ-008, FR-VIZ-011, FR-VIZ-013, NFR-PERF-005, NFR-PERF-006, NFR-COMP-004, NFR-UX-003, NFR-UX-006, UI-5.9

#### Phase 33 — 주제 관계와 검색→관계도 (MD 97~99)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | AI 분석 결과로 관계 생성(`HAS_TOPIC`, `MENTIONS`, 유사도 상위 N `SIMILAR_TO`), AI 추정·사용자 확정 구분, 낮은 신뢰도 숨김, 중복 연결 병합 | 관계 생성 정책 단위 테스트 |
| D2 | 그래프 API 주제 모드(형식 군집 유지 + 주제 군집 추가), 노드 연결 이유 표시 | 형식·주제 전환 |
| D3 | 검색 결과를 관계도로 열기(`/explore?q=`, 결과 중심 카메라 이동, 모션 감소 시 즉시 이동), 탐험에서 필터·원문 열기 | 검색 → 탐험 → 원문 흐름 E2E |

**요구사항:** FR-SRC-012, FR-VIZ-012, SRS 15.1~15.3

---

### 구간 F. 컴퓨터 비서

#### Phase 34 — 명령 분류와 정리 계획 (MD 100~102)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 규칙 기반 분류기(검색·요약·정리 복사·상태·오류 분석·지원 안 함, `지원 안 함` 우선), 주제 추출, 대표·모호·악성 60개 테스트 표 | 셸·삭제·이동 명령 전부 `unsupported` |
| D2 | `POST /assistant/interpret`, `POST /assistant/plans`(대상·`plan_hash`·10분 만료), 대상 버전 변경 시 계획 무효화 | 계획 생성 후 자료 수정 시 승인 거부 |
| D3 | `AssistantPage` 8개 카드(순서·문구 프로토타입 그대로)와 아래 결과 패널, `로컬 우선` 배지, 명령 입력 모달, 홈·상단 검색의 정리 명령 분기 | 카드 8개 시각 회귀 통과 |

**요구사항:** FR-AST-001, FR-AST-002, FR-AST-003(계획), FR-AST-008, UI-5.13

#### Phase 35 — 안전한 정리 복사 (MD 103~105)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `OrganizePlanModal`(대상 목록·원본 보존 안내·대상 폴더 선택·최종 확인), `POST /plans/{id}/approve`(run_id, run_key) | 승인 전 파일 변경 0건 |
| D2 | 브라우저 복사기: 내부 원본 스트림 → `DropMyInfo_{주제}_{날짜}` 폴더, 덮어쓰기 금지(`_2` 접미), 금지 문자·예약 이름 처리, `.dropmyinfo-run.json` 멱등 | 같은 run_key 재시도 시 중복 파일 0 |
| D3 | 파일별 결과 보고·감사 기록, 부분 실패 화면(성공·건너뜀·실패), 실패 항목만 재시도, 완료 모달, 비Chromium 안내 | 경로 탈출·명령 주입 시험 통과, 원본 해시 불변 |

**요구사항:** FR-AST-003, FR-AST-004, FR-AST-008, FR-AST-009, FR-STO-006, LOC-009, DLG-AST-PLAN-001

#### Phase 36 — 나머지 비서 카드 (MD 106~108)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `GET /storage/analysis`(자료 수·원본 합계·데이터 루트 여유), `GET /storage/duplicates`(이름·크기 후보와 해시 확정 중복 구분, 삭제 버튼 없음) | 해시 확인 전 중복 확정 없음 |
| D2 | `POST /diagnostics/analyze`(권한·경로·시간 초과·메모리·Docker 규칙, 입력 비저장, 비신뢰 데이터), `ErrorAnalyzerModal`, PC 상태 카드(브라우저 제공 값 + 컨테이너·DB·큐 상태 + 측정 시각, 실측 불가 항목은 null 표시) | 로그 속 명령·인젝션 미실행 |
| D3 | 문서 요약 카드(읽힌 텍스트 수·파일 추가·연결 시 요약 실행), 작업 실행 카드(허용 작업 목록), 권한·복구 카드(차단·비활성·확인 후 허용·원본 보존·완료 명령 수), `GET /system/capabilities` | 8개 카드 E2E |

**요구사항:** FR-AST-006, FR-AST-007, DLG-AST-ERROR-001, UI-11.6

---

### 구간 G. 데이터 이동·운영 (R1 완료 구간)

#### Phase 37 — 내보내기 (MD 109~111)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | ZIP 스트리밍 생성기: 원본, 정규화 Markdown·JSON, `metadata.json`, 사용자 메모, `manifest.sha256` | 매니페스트 검증 성공 |
| D2 | 단일 자료 내보내기(자료 상세), 전체 내보내기 작업(202 + SSE 완료 알림), `showSaveFilePicker`로 OneDrive 포함 위치 저장 | OneDrive 폴더에 내보내기 성공 |
| D3 | 상용 앱 없이 읽기 가능 검증(표준 ZIP·UTF-8·Markdown·JSON), AC-11 E2E, 임시 ZIP 정리 | AC-11 통과 |

**요구사항:** FR-EXP-001, FR-EXP-002, FR-EXP-003, FR-EXP-004(내보내기), NFR-COMP-005, AC-11

#### Phase 38 — 백업·복원 (MD 112~114)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 백업 작업: 쓰기 일시 정지 → `pg_dump -Fc` → 원본 증분(하드 링크) → 매니페스트 → 재개, 내부 백업 경로 OneDrive 검사, 토큰 제외 | 백업 중 업로드가 대기 후 재개 |
| D2 | 복원 검증: 임시 DB 복원, 자료 수·해시·관계 수·대표 검색 5개 비교, 충돌 보고 | 검증 보고서 생성 |
| D3 | `start.ps1 -Restore`(서비스 정지·전환·기존 데이터 보존), 설정 > 백업·내보내기 탭 실연결(가상 성공 메시지 없음), 마이그레이션 전 자동 백업 | 새 설치에 복원 후 해시·검색 일치 |

**요구사항:** FR-EXP-004(내부 백업), FR-EXP-005, FR-EXP-006, LOC-008, NFR-REL-005, NFR-MNT-003

#### Phase 39 — 무결성·데이터 루트 이전·재색인 (MD 115~117)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 무결성 검사 작업(원본 누락·변조, DB–파일 불일치 보고, 주간 자동 실행) | 파일 1개 변조 시 보고 |
| D2 | `start.ps1 -ChangeDataRoot`: 새 경로 사전 검사 → 복사 → 해시 검증 → `.env` 전환, 기존 위치 보존 | 이전 후 전 자료 열람·검색 |
| D3 | 전체 재색인 작업(예상 시간·영향 확인 모달, 원본 보존), 설정 > 처리 탭(연결 파일 수·읽은 텍스트 수·형식별 처리기 역할·재색인 버튼), 파서 버전 변경 시 선택 재처리 | 재색인 후 검색 결과 동일 |

**요구사항:** FR-STO-008, NFR-REL-003, NFR-REL-004, LOC-007, FR-OPS-003, FR-OPS-005, FR-EXT-009

#### Phase 40 — SRS COULD 기능 (MD 118~120) → **R1**

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 앱 레코드 소프트 삭제·복원(`DELETE /items/{id}`, `POST /items/{id}/restore`), 삭제함 목록·수량 배지, 원본 PC 파일은 절대 삭제 안 함 | 레코드 삭제 후 PC 원본·내부 원본 유지 |
| D2 | 이력 탭에서 이전 버전 복원(복원도 새 버전·새 이력으로 기록) | 복원 후 검색이 복원 본문 기준 |
| D3 | 자료 추가 모달에서 클립보드 텍스트·이미지 붙여넣기(`paste` 이벤트, 사용자 동작 시에만), R1 회귀 전체 실행 | 붙여넣은 스크린샷이 OCR 후 검색됨 |

**요구사항:** FR-STO-007, FR-EDT-004, FR-ING-003

---

### 구간 H. 호스트 에이전트 (FR-AST-005 충족)

#### Phase 41 — 에이전트 기반과 PC 실측 (MD 121~123)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `services/host-agent`(Python + PyInstaller 단일 실행 파일), `127.0.0.1:17833` 바인딩, `start.ps1`이 만든 페어링 토큰으로만 API 호출 허용, 허용 작업 목록 고정 | 토큰 없는 요청·다른 Origin 거부 |
| D2 | `psutil`로 CPU·RAM·디스크, `docker` CLI로 컨테이너 상태, BitLocker 상태 읽기, 측정 시각 | 실측값과 Windows 작업 관리자 값 일치(±5%) |
| D3 | API `SystemMetricsPort` 에이전트 어댑터, PC 상태 카드 실측 표시, `capabilities.live_metrics=true`, 에이전트 없으면 기존 표시로 대체 | 에이전트 중지 시 카드가 안내로 전환 |

**요구사항:** FR-AST-005, NFR-SEC-010(상태 표시)

#### Phase 42 — 원본 바로 열기·설치·보안 (MD 124~126)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | `외부 기본 앱으로 원본 열기`: 에이전트가 내부 원본을 읽기 전용 임시 사본으로 꺼내 `os.startfile`(내부 원본 경로 노출 없음, 실행 파일 형식 거부) | PDF가 기본 뷰어로 열림, `.exe` 거부 |
| D2 | `start.ps1`에 에이전트 등록(작업 스케줄러 로그온 시작), 업데이트·제거 절차, SmartScreen 안내 | 재부팅 후 자동 실행 |
| D3 | 보안 시험(페어링 토큰 탈취 시나리오, 경로 주입, 허용 외 작업), 자료 상세 `원본 파일 정보` 옆 열기 버튼 노출 조건 | 보안 시험 통과 |

**요구사항:** PRD UI-6.3(원본 열기), FR-AST-008(에이전트 허용 목록)

---

### 구간 I. 안정화와 출시

#### Phase 43 — 보안 강화 (MD 127~129)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | CSP·`nosniff`·`no-referrer` 헤더 확정, 파일명 처리 전수 점검, `pip-audit`·`npm audit`·Trivy·비밀정보 스캔 CI | 취약점 Critical/High 0 |
| D2 | 악성 파일 코퍼스(경로 탈출 이름, 형식 위장, HTML 스크립트, 압축 폭탄, 거대 페이지 PDF) 자동 시험 | 전부 차단·격리 |
| D3 | 로그 감사 시험: 원문·질문 전문·토큰·인증 URL 미기록, 메트릭에 민감정보 없음 | 로그 검사기 통과 |

**요구사항:** NFR-SEC-006~009, NFR-SEC-013, FR-OPS-006, NFR-TST-004

#### Phase 44 — 장애 주입과 복구 (MD 130~132)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 단계별 worker 강제 종료, 원본 저장 직후·DB 커밋 직전 크래시, Redis 재시작 | 모든 사례에서 중복 레코드 0, 작업 완료 |
| D2 | 디스크 부족, Tika·OCR·임베딩·브리지 다운, 인터넷 차단 상태 | 로컬 원본 열람·키워드 검색 유지 |
| D3 | 컨테이너 전체 삭제·재생성, 빈 mount 겹침, 동시 드롭·재시도 연타·이벤트 중복 수신 | AC-07 통과, NFR-REL 전 항목 확인 |

**요구사항:** NFR-REL-001~006, AC-07, NFR-TST-004(동시성·중단)

#### Phase 45 — 접근성·반응형·시각 회귀 완성 (MD 133~135)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 키보드만으로 핵심 흐름(메모 작성·검색·재시도·탐험), 모달 포커스, `aria-live` 단계 변경만 알림, 색상 외 단서 | axe 자동 검사 위반 0 |
| D2 | 반응형 1181+/821~1180/≤820/≤560 동작 전수(사이드바 축소·드로어, 검색 2단, 탐험 하단 패널, 터치 44px), 1280×720·360px | 프로토타입과 경계별 일치 |
| D3 | 빈 상태·자료 상태 × 4개 폭 시각 회귀 전체, 구조 회귀(메뉴 순서·카드 8개·상세 4탭·설정 5탭·가상 데이터 0개), Chrome·Edge | AC-14 통과 |

**요구사항:** NFR-UX-001~008, NFR-COMP-001, NFR-TST-005, AC-14, UI-8, UI-10

#### Phase 46 — 관측성·로컬 사용 이벤트·시스템 상태 (MD 136~138)

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 로컬 사용 이벤트(수집·검색·결과 열기·원문 도달·답변·인용·분류 수정·탐험·내보내기·복원), 원문·검색어 전문 미저장 | 이벤트에 민감 필드 없음 |
| D2 | 로그 공통 필드 전수 점검, 보관 기간(30일)·최대 크기 제한, 단계별 처리 시간 지표 | 로그 회전 동작 |
| D3 | 설정 > 시스템 상태 탭(파일 시스템 접근 API, 연결 폴더, 실제 자료 수, 가상 데이터 0개, 서비스·큐 길이·실패 작업 수, 데이터 루트), 장애 시 사용자용 상태 표시 | FR-OPS-004 화면 확인 |

**요구사항:** PRD UI-12, NFR-MNT-004, NFR-MNT-005, FR-OPS-004, UI-5.14(시스템)

#### Phase 47 — 출시 준비 (MD 139~141) → **R2**

| Day | 작업 | 완료 확인 |
|---|---|---|
| D1 | 설치 안내(Docker Desktop·WSL2 메모리 10GB·데이터 루트 선택), 업데이트·복원·데이터 루트 이전·에이전트 설치 안내 | 새 PC에서 문서만 보고 설치 성공 |
| D2 | PRD 부록 A 완료 정의 체크리스트 전수 실행, AC-01~14 전체 재실행, 검색 품질·성능 재측정 | 전 항목 통과 기록 |
| D3 | 알려진 결함 분류(Critical/High 0 확인), 프로토타입 SHA-256·문서 버전 갱신, 릴리스 태그 | R2 릴리스 |

**요구사항:** NFR-TST-003, PRD 부록 A, PRD 부록 B

---

### 구간 J. 예비

#### Phase 48~49 — 버퍼 (MD 142~147)

계획 전체의 약 4%다. 다음 순서로 사용한다.

1. 외부 의존 지연(Sign in with ChatGPT 조건 변경, 임베딩 성능 미달)
2. 시각 회귀 차이 해소
3. 검색 품질 미달 시 청크·가중치 재조정

쓰지 않으면 일정을 앞당긴다.

---

## 4. 의존 관계

```mermaid
flowchart LR
    A[A 기반 P1~6] --> B[B 수집·처리 P7~18]
    B --> C[C 검색 P19~24]
    C --> D[D ChatGPT P25~30]
    C --> E[E 탐험 P31~32]
    D --> E2[P33 주제 관계]
    E --> E2
    C --> F[F 비서 P34~36]
    B --> G[G 데이터 이동 P37~40]
    F --> H[H 에이전트 P41~42]
    G --> I[I 안정화 P43~47]
    H --> I
    D --> I
    E2 --> I
```

- Phase 25(스파이크)는 외부 조건 확인이 목적이라, 일정 위험을 줄이려면 구간 B 진행 중 저녁 시간에 문서 확인만 먼저 해 둘 수 있다. 계획 MD에는 원래 위치에 포함한다.
- 구간 E의 Phase 31~32는 AI 없이 가능하므로, ChatGPT 계정 문제로 구간 D가 막히면 E·F를 먼저 진행한다.

## 5. 주요 점검 지점

| 시점 | 누적 MD | 점검 내용 | 통과하지 못하면 |
|---|---:|---|---|
| 구간 A 종료 | 18 | OneDrive 차단, 컨테이너 재생성 유지, 빈 상태 시각 회귀 | 다음 구간 시작 금지 |
| 구간 B 종료 | 54 | AC-01(부분)·AC-12·AC-13, 원본 해시 불변 | 버퍼 사용 |
| 구간 C 종료 | 72 | Recall@5 ≥ 85%, p95 목표 | 임베딩 모델·청크 재조정 |
| 구간 D 종료 | 90 | AC-04~06, 유료 API 호출 0, 동의 전 전송 0 | AI 기능만 보류하고 E·F 진행 |
| R1 | 120 | SRS FR 전부(FR-AST-005 제외) | 출시 보류 |
| R2 | 141 | PRD 부록 A 전 항목, Critical/High 0 | 버퍼 사용 |

## 6. 범위에 대한 판단

### 6.1 포함한 것

- SRS 13장 FR 100개(MUST·SHOULD·COULD 모두), 18장 LOC 10개, 19장 NFR 53개, 22장 AC 14개. 7장 추적표에 163개 ID와 AC 14개가 빠짐없이 들어 있음을 스크립트로 확인했다
- 프로토타입 HTML의 모든 화면·모달·버튼 동작(8장 대조표)
- 구현설계서에서 후속으로 미뤘던 PPTX를 제외한 항목: 호스트 에이전트(FR-AST-005 충족), 원본 바로 열기, 소프트 삭제, 버전 복원, 클립보드 붙여넣기, 검색→관계도

### 6.2 포함하지 않은 것과 이유

| 항목 | 이유 |
|---|---|
| PRD 7.2의 Phase 2·3 로드맵(HWP/HWPX, EML/MSG, EPUB, ZIP 내부 분석, Google 문서 가져오기, 브라우저 확장, Windows 공유 메뉴, 중복 정리 도우미, 음성 인식, 동영상 분석, 휴대폰 수집, 로컬 네트워크 접근, 개인화 랭킹, 타임라인, 외부 AI용 MCP/API) | SRS(Part C)의 기능 요구사항이 아니라 PRD(Part A)의 후속 제품 로드맵이다. 별도 계획이 필요하다 |
| 정리 복사의 되돌리기(복사본 삭제) | PRD UI-0.3-7 "실제 PC 파일 삭제 제공 안 함"이 우선순위 1이다. 복사만 하므로 FR-AST-009가 말하는 "가능한 작업"에 해당하는 되돌리기가 없다(구현설계서 D-IMP-16) |
| PPTX 슬라이드 이미지 미리보기 | PRD UI-5.7 표에 "슬라이드 썸네일 + 슬라이드 보기"가 있으나 SRS FR-EXT-006·FR-SRC-008은 슬라이드 번호 연결만 요구한다. 구현설계서 D-IMP-17대로 텍스트 목록으로 구현했고, 이미지가 필요하면 LibreOffice 컨테이너로 Phase 1개(3 MD)가 추가된다 |

---

## 7. 요구사항 추적표

### 7.1 기능 요구사항

| ID | Phase | ID | Phase | ID | Phase |
|---|---|---|---|---|---|
| FR-ING-001 | 8 | FR-ING-002 | 8 | FR-ING-003 | 40 |
| FR-ING-004 | 9, 23 | FR-ING-005 | 8, 9 | FR-ING-006 | 10, 15 |
| FR-ING-007 | 12 | FR-ING-008 | 7 | FR-ING-009 | 7 |
| FR-ING-010 | 9 | FR-ING-011 | 8, 11 | FR-STO-001 | 3, 5 |
| FR-STO-002 | 4, 14 | FR-STO-003 | 5, 28 | FR-STO-004 | 5, 7 |
| FR-STO-005 | 16 | FR-STO-006 | 35 (전 구간 회귀) | FR-STO-007 | 40 |
| FR-STO-008 | 39 | FR-EXT-001 | 11 | FR-EXT-002 | 13 |
| FR-EXT-003 | 13 | FR-EXT-004 | 11 | FR-EXT-005 | 12 |
| FR-EXT-006 | 12 | FR-EXT-007 | 11 | FR-EXT-008 | 14, 15 |
| FR-EXT-009 | 28, 39 | FR-EXT-010 | 14 | FR-EXT-011 | 11 |
| FR-AI-001 | 28 | FR-AI-002 | 28 | FR-AI-003 | 28 |
| FR-AI-004 | 28 | FR-AI-005 | 28 | FR-AI-006 | 28 |
| FR-AI-007 | 28 | FR-AI-008 | 27 | FR-AI-009 | 27 |
| FR-AI-010 | 14, 27 | FR-SRC-001 | 19, 21 | FR-SRC-002 | 19, 21 |
| FR-SRC-003 | 20, 21 | FR-SRC-004 | 21 | FR-SRC-005 | 22 |
| FR-SRC-006 | 21 | FR-SRC-007 | 21 | FR-SRC-008 | 21 |
| FR-SRC-009 | 22, 31 | FR-SRC-010 | 22 | FR-SRC-011 | 22 |
| FR-SRC-012 | 33 | FR-RAG-001 | 29 | FR-RAG-002 | 29 |
| FR-RAG-003 | 29 | FR-RAG-004 | 29 | FR-RAG-005 | 30 |
| FR-RAG-006 | 30 | FR-RAG-007 | 30 | FR-EDT-001 | 17 |
| FR-EDT-002 | 17 | FR-EDT-003 | 17 | FR-EDT-004 | 40 |
| FR-EDT-005 | 17 | FR-EDT-006 | 9, 17 | FR-EDT-007 | 17 |
| FR-VIZ-001 | 32 | FR-VIZ-002 | 32 | FR-VIZ-003 | 32 |
| FR-VIZ-004 | 32 | FR-VIZ-005 | 32 | FR-VIZ-006 | 31 |
| FR-VIZ-007 | 31 | FR-VIZ-008 | 32 | FR-VIZ-009 | 31 |
| FR-VIZ-010 | 31 | FR-VIZ-011 | 32 | FR-VIZ-012 | 33 |
| FR-VIZ-013 | 32 | FR-EXP-001 | 37 | FR-EXP-002 | 37 |
| FR-EXP-003 | 37 | FR-EXP-004 | 37, 38 | FR-EXP-005 | 38 |
| FR-EXP-006 | 38 | FR-OPS-001 | 18 | FR-OPS-002 | 27 |
| FR-OPS-003 | 39 | FR-OPS-004 | 15, 46 | FR-OPS-005 | 39 |
| FR-OPS-006 | 5, 26, 43 | FR-AST-001 | 34 | FR-AST-002 | 34 |
| FR-AST-003 | 34, 35 | FR-AST-004 | 35 | FR-AST-005 | 41 |
| FR-AST-006 | 36 | FR-AST-007 | 36 | FR-AST-008 | 34, 35, 42 |
| FR-AST-009 | 35 | | | | |

### 7.2 위치 정책

| ID | Phase | ID | Phase |
|---|---|---|---|
| LOC-001 | 2 | LOC-002 | 2 |
| LOC-003 | 2 | LOC-004 | 3 |
| LOC-005 | 3 | LOC-006 | 18 |
| LOC-007 | 39 | LOC-008 | 38 |
| LOC-009 | 8, 35 | LOC-010 | 5 |

### 7.3 비기능 요구사항

| ID | Phase | ID | Phase | ID | Phase |
|---|---|---|---|---|---|
| NFR-PERF-001 | 24 | NFR-PERF-002 | 24 | NFR-PERF-003 | 24 |
| NFR-PERF-004 | 24 | NFR-PERF-005 | 32 | NFR-PERF-006 | 32 |
| NFR-PERF-007 | 10, 24 | NFR-REL-001 | 3, 44 | NFR-REL-002 | 10, 44 |
| NFR-REL-003 | 39, 44 | NFR-REL-004 | 39 | NFR-REL-005 | 38 |
| NFR-REL-006 | 23, 44 | NFR-SEC-001 | 3 | NFR-SEC-002 | 3 |
| NFR-SEC-003 | 26 | NFR-SEC-004 | 27 | NFR-SEC-005 | 27 |
| NFR-SEC-006 | 7, 43 | NFR-SEC-007 | 12, 43 | NFR-SEC-008 | 16, 43 |
| NFR-SEC-009 | 5, 43 | NFR-SEC-010 | 2, 41 | NFR-SEC-011 | 29, 30 |
| NFR-SEC-012 | 29 | NFR-SEC-013 | 28, 43 | NFR-SEC-014 | 26 |
| NFR-UX-001 | 8, 45 | NFR-UX-002 | 45 | NFR-UX-003 | 32, 45 |
| NFR-UX-004 | 45 | NFR-UX-005 | 45 | NFR-UX-006 | 32, 45 |
| NFR-UX-007 | 45 | NFR-UX-008 | 6, 45 | NFR-COMP-001 | 8, 45 |
| NFR-COMP-002 | 3 | NFR-COMP-003 | 20 | NFR-COMP-004 | 32 |
| NFR-COMP-005 | 37 | NFR-MNT-001 | 11 | NFR-MNT-002 | 20, 26 |
| NFR-MNT-003 | 4, 38 | NFR-MNT-004 | 5, 46 | NFR-MNT-005 | 46 |
| NFR-MNT-006 | 11, 28 | NFR-ARCH-001 | 1 | NFR-ARCH-002 | 1 |
| NFR-TST-001 | 1 (전 구간) | NFR-TST-002 | 1 (전 구간) | NFR-TST-003 | 47 |
| NFR-TST-004 | 30, 43, 44 | NFR-TST-005 | 6, 45 | | |

### 7.4 수용 기준

| AC | Phase | AC | Phase |
|---|---|---|---|
| AC-01 | 18, 23 | AC-02 | 22 |
| AC-03 | 22 | AC-04 | 29 |
| AC-05 | 29 | AC-06 | 28 |
| AC-07 | 3, 44 | AC-08 | 2, 35 |
| AC-09 | 32 | AC-10 | 32 |
| AC-11 | 37 | AC-12 | 17 |
| AC-13 | 15 | AC-14 | 6, 45 |

## 8. 프로토타입 HTML 기능 대조표

| 프로토타입 기능(함수·화면) | Phase |
|---|---|
| 빈 상태로 시작, 가상 데이터 없음 (`emptyState`, 설정 `가상 예시 데이터 0개`) | 6, 46 |
| 상단 바·사이드바·관리 그룹·연결 자료 카드 (`shell`) | 6, 18 |
| `Ctrl+K`·`Ctrl+U`·`Esc` 단축키 | 6 |
| 토스트 알림 (`toast`) | 6 |
| 반응형·모바일 메뉴 (`menu` 동작, 미디어 쿼리) | 6, 45 |
| 실제 로컬 폴더 연결·최대 5,000개 (`connectLocalFolder`, `walkDirectory`) | 8 |
| 파일 선택·드래그 앤 드롭 (`dropzone`, `simulateFiles`) | 8 |
| 텍스트 계열 본문 읽기 (`readableTextFile`) → 서버 처리기 | 11, 12 |
| 새 메모 작성 (`openNoteEditor`) | 9 |
| URL 추가 (`openQuickAdd`, `addUrl`) | 9, 23 |
| 자료 추가 모달 3탭 | 9 |
| 홈: 검색·명령 입력, 연결 카드, 처리 상태, 최근 4개, 현재 세션 수치, 지식 공간 미리보기 (`renderHome`, `previewNodes`) | 18 |
| 받은 자료함: 필터 4종, 표, 재시도 버튼 (`renderInbox`) | 15 |
| 처리 현황: 요약 카드 4개, 6단계 파이프라인, 실패 카드, 취소, 전체 재시도 (`renderJobs`, `renderJobCard`) | 15 |
| 재시도 모달과 재시도 방법 3종 (`openRetry`, `retryJob`) | 13, 15 |
| 검색: 파일명·경로·텍스트 검색, 3단 화면, 미리보기 (`searchItems`, `renderSearch`) | 21, 22 |
| AI로 질문: 연결 필요 상태, 확보한 실제 자료 목록 (`renderAnswerInner`) | 27, 29 |
| 자료 상세: 문서 미리보기, 4탭 (`renderItem`, `renderInspector`) | 16 |
| 메모·Markdown 원문 편집과 저장 (`renderEditableSource`, `save-source-note`) | 17 |
| 자료별 내 메모 저장 (`save-item-notes`) | 17 |
| 원본 파일 정보 (`open-original`) | 16, 42 |
| 지식 탐험: 군집 목록, 3D, 항상 보이는 라벨, 2D, 노드 상세, 파일명 검색 (`renderExplore`, `initGraph`, `draw2D`, `renderNodeSide`, `node-results`) | 31, 32 |
| 최근 자료 단일 목록 (`renderRecent`) | 18 |
| 삭제함 안전 안내 (`renderTrash`) | 18, 40 |
| 설정 5탭 (`renderSettings`, `settingsPanel`): 저장소 / AI / 처리 / 백업·내보내기 / 시스템 상태 | 18 / 27 / 39 / 38 / 46 |
| 컴퓨터 비서 8개 카드와 결과 패널 (`renderAssistant`, `renderAssistantPanel`) | 34, 36 |
| 정리 명령 판별·주제 추출 (`isOrganizeCommand`, `commandTopic`, `organizeMatches`) | 34 |
| 관련 파일을 새 폴더로 복사, 원본 유지 (`prepareOrganizeCommand`, `executeOrganizeCopy`) | 35 |
| 작업 요청 모달 (`openAssistantCommand`) | 34 |
| PC 상태: 논리 프로세서·메모리 등급·온라인 (`performance` 카드) | 36, 41 |
| 저장공간·이름·크기 중복 후보 (`duplicateCandidates`) | 36 |
| 오류 로그 분석 (`openErrorAnalyzer`, `analyzeErrorText`) | 36 |
| 작업 실행 정책, 권한·복구 카드 | 36 |
| 확인 모달 (`openConfirm`) → 공통 확인 컴포넌트 | 6, 35 |
