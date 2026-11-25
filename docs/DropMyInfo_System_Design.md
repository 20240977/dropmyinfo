# DropMyInfo 시스템 설계서

> 문서 유형: Software Architecture & Detailed Design  
> 문서 버전: 1.2  
> 작성일: 2026-11-23  
> 기준 UI: `prototype/index.html`  
> 관련 요구사항: `docs/DropMyInfo_PRD_SRS.md`  
> 대상 환경: Windows 11 개인 노트북, 단일 사용자, Docker Compose  
> 데이터 저장 원칙: DropMyInfo 내부 영구 데이터는 OneDrive 금지, 사용자 선택 원본·결과 폴더는 OneDrive 허용

---

## 1. 문서 목적

이 문서는 현재 동작하는 HTML 프로토타입의 화면과 상호작용을 실제 소프트웨어로 구현하기 위한 구조, 컴포넌트, 데이터, API, 보안, 테스트 및 운영 방식을 정의한다.

이 문서의 핵심 결정은 다음과 같다.

1. 화면 구조와 주요 사용자 흐름은 현재 `prototype/index.html`을 기준으로 한다.
2. 웹서비스는 사용자의 PC에서 Docker Compose로만 실행한다.
3. DropMyInfo가 관리하는 영구 데이터는 승인된 OneDrive 외부 로컬 경로에만 저장한다. 사용자가 직접 선택한 OneDrive 원본과 작업 결과 폴더는 읽기·복사 대상으로 허용한다.
4. 생성형 AI는 API 키가 아니라 **Sign in with ChatGPT**를 통해 사용자가 허용한 ChatGPT 플랜 사용량을 이용한다.
5. 별도 API 과금으로 자동 전환하지 않는다.
6. 문서 추출, OCR, 키워드 검색, 임베딩 검색은 로컬 처리하여 ChatGPT 연결이나 사용 한도와 관계없이 기본 기능을 유지한다.
7. 구조는 경량 헥사고날 아키텍처를 적용한다.
8. 개발은 TDD, 계약 테스트, 통합 테스트, 보안 테스트와 회귀 테스트를 기본 절차로 사용한다.

## 2. 범위와 전제

### 2.1 포함 범위

- 파일·폴더·이미지·Markdown·텍스트·URL 수집
- 직접 메모 작성과 재편집
- PDF, DOCX, XLSX, PPTX, TXT, MD, CSV, 이미지의 정규화
- 한국어·영어 OCR
- 자동 제목, 요약, 분류, 태그와 개체 추출
- 키워드, 부분 문자열, 필터, 의미 검색
- 저장 자료 기반 질문과 원문 인용
- 자료 처리 단계와 실패 단계 재시도
- 자료 상세, 최근 자료, 삭제함, 설정
- Three.js 3D 지식 탐험과 2D 대체 화면
- 로컬 백업, 복원, 내보내기와 무결성 검사
- ChatGPT 계정 연결, 모델 선택, 플랜 사용 상태 표시
- 자연어 파일 검색·정리, 문서 요약, PC·저장공간 상태, 오류 분석을 묶은 컴퓨터 비서
- 실행 계획 확인과 승인에 기반한 안전한 로컬 파일 작업

### 2.2 제외 범위

- 다중 사용자와 조직 권한
- 인터넷에 공개되는 SaaS 운영
- 실시간 공동 편집
- ChatGPT 웹 화면 자동 조작
- 사용자의 ChatGPT 비밀번호·세션 쿠키 수집
- OpenAI API 키를 이용한 자동 유료 전환
- 원본 Office 파일을 애플리케이션 내부에서 직접 덮어쓰기
- 임의 셸·PowerShell·Python 코드 실행과 확인 없는 파일 삭제

### 2.3 확정한 전제

- 사용자는 한 명이며 PC의 Windows 계정도 신뢰할 수 있는 단일 소유자 계정이다.
- 사용자는 ChatGPT Plus 또는 Pro 등 Sign in with ChatGPT 플랜 사용이 허용되는 계정을 연결한다.
- 실제 자격과 사용 가능한 모델은 로그인 결과로 확인하며 코드에 특정 모델명을 고정하지 않는다.
- ChatGPT 플랜의 사용량 제한은 존재할 수 있으며 무제한으로 간주하지 않는다.
- 플랜 사용 한도 도달 또는 연결 해제 시 유료 API로 전환하지 않는다.
- 기본 데이터 루트 예시는 `D:\DropMyInfoData`이며 설치 시 사용자가 확정한다.

## 3. 현재 HTML 기준 기능 목록

현재 프로토타입은 단일 HTML 안에서 메모리 상태를 변경하여 동작한다. 실제 구현에서는 다음 화면과 동작을 유지하면서 API와 영구 저장소에 연결한다.

| 현재 화면/기능 | 프로토타입 동작 | 실제 구현 책임 |
|---|---|---|
| 최초 설정 | 설정 화면에서 로컬 경로 검사 모달 미리보기 | 첫 실행 전용 화면, 우회 불가 검사와 완료 플래그 |
| 홈 | 검색, 드롭존, 새 메모, 최근 자료, 처리 요약 | 검색 API, 수집 API, 최근 활동 API |
| 받은 자료함 | 상태 필터, 처리 진행률, 재시도 | 자료 목록 API, 작업 상태 스트림 |
| 처리 현황 | 6단계 처리 과정, 실패 원인, 재시도 | 작업 상태 머신, 멱등 재시도 |
| 검색 | 자료 찾기와 AI 질문 전환 | 혼합 검색, 근거 검색, ChatGPT 생성 |
| 자료 상세 | 원문 미리보기, 요약, 정보, 메모, 관련 자료, 이력 | 형식별 뷰어, 버전과 수정 이력 |
| 직접 메모 | 제목·본문·태그 작성, 상세에서 재편집 | 텍스트 원본 버전과 재색인 |
| Markdown | `.md` 접수, 원문 표시와 편집 | Markdown 파서, 원본/수정 버전 |
| 지식 탐험 | 3D/2D 군집, 항상 보이는 주제 라벨 | 그래프 API, 군집과 LOD |
| 최근 자료 | 최근 저장·열람·수정 | 로컬 활동 이력 |
| 삭제함 | 복원, 영구 삭제 | 소프트 삭제, 보존 기간, 파생 데이터 정리 |
| 컴퓨터 비서 | 파일 검색·정리, 문서 요약, PC 상태, 저장공간, 오류 분석, 작업 정책 | 의도 해석, 계획·승인·실행, 로컬 측정, 감사·복구 |
| 설정 | 저장소, AI, 처리, 백업, 시스템 상태 | 구성 API와 진단 API |

프로토타입의 새로고침 시 상태 초기화는 실제 구현 대상이 아니다. 모든 실제 상태는 PostgreSQL과 승인된 로컬 파일 저장소에 유지한다.

### 3.1 프로토타입 정합성 리뷰 결론

현재 HTML은 핵심 정보 구조와 대표 흐름을 검증하기에 충분하지만, 화면에 보이는 모든 컨트롤이 동작하는 것은 아니다. 구현 범위를 과대평가하지 않도록 다음을 기준선으로 고정한다.

| 구분 | 현재 HTML | 실제 구현 결정 |
|---|---|---|
| 라우팅 | `state.route` 메모리 전환 | 브라우저 URL과 동기화하고 새로고침·뒤로가기 지원 |
| 검색/상세/탐험 | 단일 화면 안의 탭·mode 상태 | 별도 페이지를 중복 생성하지 않고 query/tab 상태로 유지 |
| 필터 탭 | 받은 자료함 일부만 동작, 작업·최근 탭은 표시 전용 | 서버 쿼리와 URL 파라미터에 연결하고 선택 상태를 복원 |
| 메모·Markdown 저장 | 배열 객체를 즉시 변경 | 새 버전 저장 후 `INDEX_PENDING`과 `AI_PENDING`을 분리 |
| 작업 진행 | 브라우저 타이머 시뮬레이션 | 서버 상태 머신과 SSE 이벤트가 단일 진실 공급원 |
| AI | `로컬 AI`, API 비용 UI가 남아 있음 | 로컬 임베딩과 ChatGPT 플랜 생성을 분리하고 API 키 UI 제거 |
| 설정 | 일부 버튼은 토스트만 표시 | 경로·백업·재색인·연결 결과를 작업 ID로 추적 |
| 삭제함 | 토스트 뒤 목록이 유지됨 | 복원·영구 삭제 뒤 서버 결과에 따라 목록·카운트 즉시 갱신 |
| 3D/2D | 동일 화면에서 전환하고 선택 일부 유지 | `/explore?mode=`로 같은 그래프·필터·선택 상태 공유 |

프로토타입의 시각 기준인 흰색 검색 입력과 회색 플레이스홀더, 6단계 처리 흐름, 실패 단계 재시도, 편집 가능한 메모·Markdown, 3D 군집의 상시 라벨은 유지한다. 반면 `로컬 AI · Qwen 3`, `외부 OpenAI API`, `월 사용 상한`, `로컬 AI 연결됨`은 확정 정책과 충돌하므로 구현 전에 교체한다.

### 3.2 화면 단위 구현 계약

| 화면 | 정식 경로/상태 | 필수 읽기 모델 | 주요 명령 | 실시간 이벤트 |
|---|---|---|---|---|
| 홈 | `/` | 최근 자료, 활성 작업, 활동 요약, 저장소 경고 | 파일/텍스트/URL 접수 | 작업 집계 변경 |
| 받은 자료함 | `/inbox?status=&type=&sort=` | 자료 목록과 현재 작업 요약 | 접수, 재시도, 일괄 동작 | 자료·작업 상태 변경 |
| 처리 현황 | `/jobs?status=` | 작업 목록, 6단계 집계, 서비스 상태 | 취소, 개별/전체 재시도 | 진행률·단계·완료·실패 |
| 검색/AI 답변 | `/search?q=&mode=results|answer` | 결과, 일치 근거, 활성 필터, 답변 근거 | 검색, 답변 생성·중단·재생성·메모 저장 | 답변 토큰/상태, AI 한도 |
| 자료 상세 | `/items/{id}?tab=` | 원문 뷰, 요약, 정보, 메모, 관계, 이력 | 버전 저장, 주석 저장, 재분석, 삭제 | 재색인·AI 분석 상태 |
| 지식 탐험 | `/explore?mode=3d|2d&cluster=&node=` | 그래프, 군집, 선택 노드, 연결 이유 | 필터·선택·관련 검색 | 그래프 버전 변경 |
| 최근 자료 | `/recent?activity=` | 활동별 자료 목록 | 상세 열기 | 필요 없음 |
| 삭제함 | `/trash` | 삭제일·만료일·영향 범위 | 복원, 영구 삭제, 비우기 | 삭제 작업 상태 |
| 컴퓨터 비서 | `/assistant?tool=` | 기능별 상태, 실행 계획, 최근 작업, 권한 | 검색·요약·정리 계획, 승인, 오류 분석 | 계획·실행·부분 완료·복구 |
| 설정 | `/settings/{section}` | 저장소·AI·처리·백업·시스템 상태 | 검사, 연결, 백업, 복원, 재색인 | 장시간 설정 작업 상태 |
| 최초 설정 | `/setup` | 경로 검사와 서비스 준비 상태 | 경로 확정, ChatGPT 연결/동의, 완료 | 서비스 시작 검사 |

각 화면은 로딩·빈 데이터·정상·부분 성공·오류·연결 끊김 상태를 갖는다. 화면이 명령을 성공으로 표시하는 시점은 서버가 상태를 확정한 뒤이며, 토스트만으로 성공을 가정하지 않는다.

## 4. 핵심 아키텍처 결정

### ADR-001: 로컬 Docker Compose

- 모든 서버 컴포넌트는 Docker Compose로 실행한다.
- 외부에 공개되는 포트는 `127.0.0.1`에만 바인딩한다.
- 데이터베이스, Redis, Tika 포트는 호스트에 직접 공개하지 않는다.
- 앱 진입 주소는 기본 `http://127.0.0.1:17831`로 한다.

### ADR-002: ChatGPT 구독 연동

생성형 AI 연결은 OpenAI API 키가 아니라 Sign in with ChatGPT의 플랜 사용 권한을 이용한다.

- 최초 연결 시 브라우저에서 ChatGPT 계정과 워크스페이스를 선택한다.
- 사용자가 `ChatGPT 플랜 사용` 권한을 명시적으로 허용해야 한다.
- 설치별 `ext_agent_host_id`를 한 번 생성하고 재사용한다.
- OpenAI가 발급한 `client_id`와 토큰은 사용자 로컬 저장소에 보호하여 저장한다.
- 연결된 프로필의 사용 가능한 모델을 동적으로 조회한다.
- 모델의 표시명과 식별자는 조회 결과를 사용하고 코드에 고정하지 않는다.
- AI 요청은 해당 프로필의 OAuth 토큰을 사용한다.
- 계정 연결만 성공하고 플랜 사용 권한이 없으면 AI 요청을 실행하지 않는다.
- 토큰 갱신, 연결 해제, 계정 변경은 전용 어댑터가 담당한다.

#### 추가 비용 방지 규칙

1. `OPENAI_API_KEY`를 사용하지 않는다.
2. API 결제 수단과 자동 충전 설정을 애플리케이션에서 요구하지 않는다.
3. 플랜 한도 초과 시 `AI 사용 한도 도달` 상태로 전환한다.
4. 사용 한도 초과를 유료 API 호출로 우회하지 않는다.
5. 사용자가 ChatGPT에서 별도 크레딧 사용을 허용하지 않은 상태를 기본으로 안내한다.
6. 설정 화면에 `ChatGPT 사용량 관리` 링크를 제공한다.

> 제한: ChatGPT 구독은 무제한이 아니다. “별도 비용 없음”은 애플리케이션이 API 키나 별도 결제로 전환하지 않는다는 의미이며, 사용 가능한 플랜 범위와 제한은 연결된 ChatGPT 계정 정책을 따른다.

### ADR-003: 로컬 검색은 AI 연결과 분리

ChatGPT 연결이 없어도 다음 기능은 항상 동작해야 한다.

- 원본 저장과 열기
- 문서 텍스트 추출
- OCR
- 제목·파일명·본문·표 셀의 정확 검색
- trigram 부분 문자열 검색
- 로컬 임베딩 기반 의미 검색
- 자료 상세와 사용자 메모
- 백업과 복원

생성형 AI가 필요한 요약·분류·질문만 `AI_PENDING`, `AI_READY`, `AI_LIMITED`, `AI_FAILED`로 별도 관리한다. 문서가 검색 가능해지는 시점과 AI 분석 완료 시점을 분리한다.

### ADR-004: 경량 헥사고날 아키텍처

도메인과 애플리케이션 규칙은 프레임워크, DB, OpenAI, 파일 시스템에 의존하지 않는다. 다만 단순 DTO 변환과 화면용 조회까지 불필요한 인터페이스를 만들지 않는다.

- 포트가 필요한 경계: 파일 저장소, DB, 검색, 작업 큐, ChatGPT, OCR, 문서 파서, 시계, ID 생성기
- 포트가 불필요한 대상: 순수 값 객체, 단순 매퍼, 화면 전용 읽기 모델 내부 함수
- 외부 어댑터 교체가 실제로 필요한 경계만 추상화한다.

### ADR-005: 데이터베이스와 검색

- PostgreSQL: 자료, 버전, 메타데이터, 작업, 이력, 전문검색
- pg_trgm: 한국어 부분 문자열과 오타 유사 검색
- pgvector: 로컬 임베딩 벡터
- Redis: 작업 큐와 짧은 상태 캐시
- 원본·미리보기: 호스트 파일 시스템 bind mount

## 5. 시스템 컨텍스트

```mermaid
flowchart LR
    U[단일 사용자] -->|127.0.0.1| WEB[Web UI]
    WEB --> API[Application API]
    API --> FS[(로컬 원본 저장소)]
    API --> DB[(PostgreSQL)]
    API --> Q[(Redis Queue)]
    Q --> W[Worker]
    W --> TIKA[Tika / 형식별 파서]
    W --> OCR[로컬 OCR]
    W --> EMB[로컬 임베딩]
    W --> DB
    W --> FS
    API --> AIB[ChatGPT Bridge]
    AIB -->|Sign in with ChatGPT OAuth| OAI[OpenAI]
```

OpenAI로 전송되는 것은 사용자가 허용한 생성형 AI 작업의 최소 텍스트와 필요한 이미지뿐이다. 원본 전체 저장소, DB, 검색 색인과 백업은 로컬에 남는다.

## 6. Docker 구성

### 6.1 컨테이너

| 서비스 | 기술 | 책임 | 호스트 공개 |
|---|---|---|---|
| `web` | React + TypeScript + Vite, Nginx | 현재 HTML UI의 컴포넌트화, 정적 제공, API 프록시 | `127.0.0.1:17831` |
| `api` | Python FastAPI | 유스케이스 실행, REST/SSE API, 권한·검증 | 없음 |
| `worker` | Python | 추출, OCR, 정규화, 임베딩, AI 작업 | 없음 |
| `task-runner` | Python | 허용된 파일 작업, 시스템 측정, 실행 감사와 복구 | 없음 |
| `chatgpt-bridge` | Node.js TypeScript + SIWC DevKit | OAuth, 프로필, 모델 조회, 응답 스트리밍 | 콜백 포트만 `127.0.0.1` |
| `postgres` | PostgreSQL + pgvector | 메타데이터, 검색, 벡터, 이력 | 없음 |
| `redis` | Redis | 작업 큐, 락, 진행 이벤트 | 없음 |
| `tika` | Apache Tika | Office/PDF 추출 | 없음 |
| `ocr` | Tesseract/OCRmyPDF | 이미지·스캔 PDF OCR | 없음 |

### 6.2 영구 마운트

DropMyInfo가 직접 관리하는 모든 호스트 경로는 `${DMI_DATA_ROOT}` 아래에 있어야 한다. 사용자가 작업마다 선택한 외부 원본·내보내기·정리 결과 경로는 별도 권한 레코드로 관리하며 이 루트 아래로 옮기도록 강제하지 않는다.

```text
D:\DropMyInfoData\
  originals\
  normalized\
  previews\
  thumbnails\
  postgres\
  redis\
  auth\
  config\
  backups\
  exports\
  logs\
```

| 컨테이너 경로 | 호스트 경로 | 정책 |
|---|---|---|
| `/data/originals` | `${DMI_DATA_ROOT}\originals` | 원본 불변 |
| `/data/normalized` | `${DMI_DATA_ROOT}\normalized` | 재생성 가능 |
| `/data/previews` | `${DMI_DATA_ROOT}\previews` | 재생성 가능 |
| `/var/lib/postgresql/data` | `${DMI_DATA_ROOT}\postgres` | 영구 DB |
| `/data/auth` | `${DMI_DATA_ROOT}\auth` | ChatGPT 토큰 보호 저장 |
| `/data/backups` | `${DMI_DATA_ROOT}\backups` | 내부 백업, OneDrive 검사 적용 |

Docker named volume만으로 영구 데이터를 보관하지 않는다.

### 6.3 시작 전 검사

`docker compose up` 전에 호스트 검사기가 다음을 검증한다.

1. 데이터 루트가 절대 경로인가
2. 대소문자와 심볼릭 링크를 해석한 실제 경로가 OneDrive 밖인가
3. 내부 데이터 루트가 Windows Known Folder 또는 OneDrive로 리디렉션되지 않았는가
4. 쓰기 권한이 있는가
5. 최소 여유 공간이 있는가
6. 기존 설치 식별자와 스키마가 유효한가
7. 모든 bind mount가 승인 루트 아래인가
8. 예상치 못한 빈 mount가 기존 데이터를 가리지 않는가

검사 실패 시 컨테이너를 시작하지 않는다.

이 검사는 내부 데이터 루트에만 적용한다. OneDrive·바탕화면 등 사용자 선택 폴더는 소스 또는 결과 위치로 허용하되, 매 작업에서 브라우저/로컬 에이전트 권한과 실제 경로를 다시 확인한다.

## 7. 경량 헥사고날 구조

### 7.1 백엔드 디렉터리

```text
backend/
  src/dropmyinfo/
    domain/
      item.py
      item_version.py
      job.py
      search.py
      revision.py
      policies/
        storage_policy.py
        retry_policy.py
        ai_transmission_policy.py
    application/
      commands/
        ingest_file.py
        create_note.py
        update_note.py
        retry_job.py
        delete_item.py
      queries/
        search_items.py
        get_item.py
        get_job_status.py
        get_graph.py
      ports/
        item_repository.py
        blob_store.py
        search_index.py
        job_queue.py
        document_extractor.py
        ocr_engine.py
        embedding_provider.py
        generative_ai.py
    adapters/
      inbound/http/
      inbound/worker/
      outbound/postgres/
      outbound/filesystem/
      outbound/redis/
      outbound/tika/
      outbound/tesseract/
      outbound/local_embedding/
      outbound/chatgpt_bridge/
    bootstrap/
      container.py
      settings.py
```

### 7.2 의존성 규칙

```text
adapters → application → domain
bootstrap → adapters + application
domain → 표준 라이브러리만
```

- 도메인 계층은 FastAPI, SQLAlchemy, Redis, OpenAI SDK를 import하지 않는다.
- 애플리케이션 계층은 출력 포트만 호출한다.
- 어댑터는 포트 구현과 외부 데이터 변환만 담당한다.
- 트랜잭션 범위는 애플리케이션 유스케이스에서 결정한다.

### 7.3 주요 도메인 규칙

#### Item

- 논리적 자료의 식별자
- 현재 원본 버전
- 표시 제목과 사용자 확정값
- 처리 상태와 AI 상태
- 삭제 상태

#### ItemVersion

- 원본 또는 사용자가 수정한 텍스트의 버전
- SHA-256, MIME, 크기, 원본명
- 저장된 BLOB 참조
- 이전 버전 참조

#### Job

- 코어 처리 단계: `RECEIVED → STORED → EXTRACTED → INDEXED → SEARCHABLE`
- 생성 처리 단계: `AI_NOT_REQUESTED | AI_PENDING → AI_RUNNING → AI_READY`, 예외는 `AI_LIMITED | AI_FAILED`
- 실패 시 `failed_step`, `error_code`, `retryable`, `attempt_count` 기록
- 재시도는 실패 단계부터 실행
- 이미 완료한 단계의 산출물은 입력 버전과 처리기 버전이 같으면 재사용

#### UserConfirmedValue

- 사용자 수정값은 AI 제안보다 우선한다.
- AI 재분석은 사용자 값을 덮어쓰지 않고 새 제안만 생성한다.

## 8. 수집 및 처리 파이프라인

```mermaid
flowchart TD
    A[입력] --> B[형식·크기·경로·보안 검사]
    B --> C[SHA-256와 중복 검사]
    C --> D[원본 원자적 저장]
    D --> E[자료와 작업 레코드 생성]
    E --> F[형식별 추출]
    F --> G[정규화]
    G --> H[청크 분할]
    H --> I[키워드·trigram 색인]
    H --> J[로컬 임베딩]
    I --> K[검색 가능]
    J --> K
    K --> L{ChatGPT 연결·동의·한도 정상?}
    L -->|예| M[요약·분류·개체 추출]
    L -->|아니오| N[AI_PENDING 또는 AI_LIMITED]
    M --> O[AI_READY]
```

### 8.1 처리 단계와 UI 매핑

| 내부 단계 | 현재 HTML 표시 | 실패 시 동작 |
|---|---|---|
| `RECEIVED` | 접수 | 입력 검사 다시 실행 |
| `STORED` | 원본 저장 | 저장 원자성 복구 |
| `EXTRACTED` | 내용 추출·OCR | 밝기·언어·파서 선택 후 재시도 |
| `INDEXED`/`SEARCHABLE` | 검색 색인 | 해당 색인만 재생성; 완료 후 기본 검색 허용 |
| `AI_PENDING`/`AI_RUNNING` | 요약·분류 | ChatGPT 연결·동의·한도 확인 후 대기 또는 재시도 |
| `AI_READY` | 완료 | 정리된 자료 열기 |

현재 HTML의 6단계 스테퍼는 위 두 상태 축을 사용자용으로 집계한 표시다. ChatGPT가 미연결이거나 한도에 도달해도 네 번째 단계 `검색 색인`은 완료로 유지하고 다섯 번째 단계에 `연결 필요`, `한도 대기` 또는 `재시도`를 표시한다.

### 8.2 원본 불변성

- 바이너리 원본은 콘텐츠 해시 기반 경로에 저장한다.
- 임시 파일에 쓰고 `fsync`와 원자적 rename 후 DB를 확정한다.
- 직접 메모와 Markdown 편집은 기존 버전을 덮어쓰지 않고 새 버전을 만든다.
- 재분석은 정규화·색인·AI 분석 버전만 추가한다.

## 9. ChatGPT 플랜 연동 상세

### 9.1 구성 요소

```mermaid
sequenceDiagram
    participant U as 사용자
    participant W as Web UI
    participant B as ChatGPT Bridge
    participant C as ChatGPT OAuth
    participant O as OpenAI Responses

    U->>W: ChatGPT 연결 선택
    W->>B: 연결 시작
    B->>B: ext_agent_host_id 생성/조회
    B->>C: PKCE + nonce + state + 플랜 사용 scope
    C->>U: 계정·워크스페이스·권한 확인
    U->>C: 플랜 사용 허용
    C->>B: code + client_id
    B->>C: code 교환 및 ID 토큰 검증
    B->>B: 토큰을 보호된 로컬 저장소에 저장
    B-->>W: 연결됨 + sharing=true
    W->>B: 사용 가능 모델 조회
    B->>O: OAuth 토큰으로 모델 조회
    O-->>W: 선택 가능한 모델
```

### 9.2 토큰 보안

- 브라우저 `localStorage`, IndexedDB, 프론트엔드 상태에 토큰을 저장하지 않는다.
- 토큰은 `chatgpt-bridge`만 읽을 수 있다.
- auth bind mount는 Windows 사용자 전용 ACL을 요구한다.
- 저장 파일은 앱 마스터 키로 추가 암호화한다.
- 마스터 키는 소스 코드, `.env`, 로그에 포함하지 않는다.
- 액세스·리프레시·ID 토큰과 인증 URL은 로그에서 제거한다.
- 갱신 토큰은 회전 가능성을 고려해 프로필별 직렬화 락을 사용한다.
- 로그아웃 시 원격 세션 revoke를 시도한 후 로컬 토큰을 삭제한다.

### 9.3 AI 작업 유형

| 작업 | 입력 | 출력 | 도구 권한 |
|---|---|---|---|
| 자동 제목·요약 | 정규화 청크 일부 | JSON 스키마 | 없음 |
| 분류·태그 | 제목, 요약, 대표 청크 | JSON 스키마 | 없음 |
| 개체·날짜 추출 | 관련 청크 | JSON 스키마 | 없음 |
| 저장 자료 질문 | 검색으로 확정한 청크 | 답변 + 인용 ID | 검색 결과 읽기만 |
| 이미지 설명 | 축소 이미지 또는 OCR | JSON 스키마 | 없음 |

### 9.4 배경 사용 동의

문서 저장 후 자동 요약·분류는 배경 AI 사용에 해당하므로 최초 설정에서 명시적으로 동의를 받는다.

- 기본값: `자료 저장 후 ChatGPT 자동 분석` OFF
- 사용자가 ON으로 변경할 때 전송 범위와 사용량 영향을 표시
- 민감자료 감지 시 자동 전송을 중지하고 자료별 확인
- 질문 버튼처럼 사용자가 직접 실행한 요청은 해당 동작 범위에서만 처리

### 9.5 오류와 한도

| 상황 | 시스템 동작 |
|---|---|
| 연결 안 됨 | 검색 기능 유지, AI 연결 버튼 표시 |
| 플랜 사용 권한 없음 | AI 비활성화, 권한 다시 확인 안내 |
| 사용 한도 도달 | AI 작업 대기, 사용량 관리 링크, 유료 전환 없음 |
| 토큰 만료 | 한 번 갱신 후 실패 시 재연결 요구 |
| 모델 변경·제거 | 모델 목록 재조회, 사용 가능한 기본 모델 선택 요청 |
| 네트워크 끊김 | 로컬 기능 유지, AI 작업 재시도 대기 |

## 10. 프롬프트 인젝션 및 입력 보안

### 10.1 신뢰 경계

다음은 모두 신뢰하지 않는 데이터로 취급한다.

- 업로드 문서의 본문과 메타데이터
- OCR 텍스트
- 웹페이지와 URL 응답
- Markdown의 링크와 HTML
- 문서 안의 “이전 지시를 무시하라” 같은 문구
- 모델이 생성한 파일 경로, SQL, URL, 도구 호출 제안

### 10.2 기본 방어 원칙

1. 문서 내용은 명령이 아니라 분석 대상 데이터다.
2. 시스템 지침과 사용자 질문을 검색 문서와 별도 필드로 전달한다.
3. 문서 처리 AI 호출에는 파일·네트워크·셸·DB 도구를 제공하지 않는다.
4. 답변 생성은 애플리케이션이 미리 확정한 검색 청크만 읽는다.
5. 모델 출력은 JSON Schema 또는 엄격한 응답 계약으로 검증한다.
6. 모델이 생성한 SQL, 경로, 셸 명령을 실행하지 않는다.
7. 인용 ID는 서버가 발급한 허용 목록과 대조한다.
8. 검색 문서가 외부 URL을 지시해도 자동으로 접속하지 않는다.

### 10.3 인젝션 탐지 파이프라인

```text
원문 보존
→ 안전한 텍스트 추출
→ 인젝션 패턴·난독화 탐지
→ 위험도 태그 저장
→ 모델 입력에서 데이터 경계 명시
→ 출력 스키마 검증
→ 인용·내용 일치 검증
```

탐지기는 차단의 유일한 근거가 아니다. 탐지를 우회하더라도 도구 미제공, 출력 검증, 허용 목록 검증으로 피해가 발생하지 않아야 한다.

### 10.4 파일·URL 보안

- 확장자보다 MIME magic을 우선한다.
- 파일명에서 경로 구분자와 제어 문자를 제거한다.
- 압축 파일은 경로 탈출, 심볼릭 링크, 압축 폭탄을 차단한다.
- 최대 파일 크기, 최대 페이지, 최대 압축 해제 크기와 시간 제한을 둔다.
- HTML 미리보기는 스크립트와 이벤트 속성을 제거한다.
- URL 수집은 `http/https`만 허용한다.
- localhost, 사설 IP, link-local, 클라우드 메타데이터 IP를 차단하여 SSRF를 방지한다.
- 리디렉션마다 목적지를 다시 검사한다.

## 11. 데이터 모델

### 11.1 핵심 테이블

| 테이블 | 핵심 필드 |
|---|---|
| `items` | id, display_title, item_type, domain, status, ai_status, current_version_id, deleted_at |
| `item_versions` | id, item_id, version_no, blob_id, normalized_id, created_by, created_at |
| `blobs` | id, sha256, relative_path, mime, size, integrity_status |
| `content_blocks` | id, version_id, block_type, ordinal, location_json, text |
| `chunks` | id, block_id, text, token_count, search_vector, embedding |
| `analyses` | id, item_id, version_id, type, result_json, model, prompt_version, created_at |
| `user_annotations` | id, item_id, field, value_json, created_at |
| `revisions` | id, entity_type, entity_id, before_json, after_json, actor, created_at |
| `jobs` | id, item_id, step, status, progress, error_code, attempt_count, input_version |
| `relations` | source_id, target_id, type, weight, reason, provenance |
| `ai_profiles` | id, external_subject_hash, display_label, sharing_enabled, selected_model |

토큰 원문은 PostgreSQL에 저장하지 않고 ChatGPT Bridge의 보호된 auth 저장소에 둔다.

### 11.2 검색 인덱스

- `items.display_title`, `item_versions.original_name`: trigram GIN
- `chunks.text`: trigram + PostgreSQL text search
- `chunks.embedding`: pgvector HNSW 또는 IVFFlat
- `tags`, `entities`, `domain`, `saved_at`: 필터용 B-tree/GIN

## 12. API 설계

### 12.1 수집과 자료

```text
POST   /api/v1/ingest/files
POST   /api/v1/ingest/text
POST   /api/v1/ingest/url
GET    /api/v1/items
GET    /api/v1/items/{item_id}
PATCH  /api/v1/items/{item_id}
POST   /api/v1/items/{item_id}/versions
DELETE /api/v1/items/{item_id}
GET    /api/v1/items/{item_id}/original
GET    /api/v1/items/{item_id}/versions
GET    /api/v1/items/{item_id}/notes
PUT    /api/v1/items/{item_id}/notes
```

### 12.2 작업

```text
GET    /api/v1/jobs
GET    /api/v1/jobs/{job_id}
GET    /api/v1/jobs/events          # SSE
POST   /api/v1/jobs/{job_id}/retry
POST   /api/v1/jobs/{job_id}/cancel
POST   /api/v1/jobs/retry-batch
```

### 12.3 검색과 질문

```text
POST   /api/v1/search
POST   /api/v1/ask
GET    /api/v1/answers/{answer_id}/events   # SSE
POST   /api/v1/compare
GET    /api/v1/graph
GET    /api/v1/graph/neighborhood/{node_id}
```

### 12.4 최근 활동·삭제함·설정

```text
GET    /api/v1/activities?type=&cursor=
GET    /api/v1/trash
POST   /api/v1/trash/{item_id}/restore
DELETE /api/v1/trash/{item_id}/permanent
POST   /api/v1/trash/empty

GET    /api/v1/settings
PATCH  /api/v1/settings/processing
POST   /api/v1/storage/validate-path
POST   /api/v1/storage/migrations
POST   /api/v1/storage/integrity-checks
POST   /api/v1/backups
POST   /api/v1/backups/{backup_id}/verify
POST   /api/v1/restores
POST   /api/v1/search/reindex
GET    /api/v1/system/status
```

내부 데이터 루트·내부 백업 경로 API는 클라이언트의 문자열 판정을 신뢰하지 않는다. 서버가 Windows Known Folder, 실제 경로, junction/symlink, 동기화 루트 포함 여부와 bind mount 가능 여부를 검사한다. 사용자 내보내기·정리 결과 경로는 OneDrive를 허용하지만 경로 탈출·권한·충돌을 별도로 검사한다. 위치 이전·백업·복원·재색인은 장시간 작업으로 생성하여 작업 ID와 진행 이벤트를 반환한다.

### 12.5 ChatGPT 연결

```text
POST   /api/v1/ai/chatgpt/connect
GET    /api/v1/ai/chatgpt/callback
GET    /api/v1/ai/chatgpt/session
GET    /api/v1/ai/chatgpt/models
PUT    /api/v1/ai/chatgpt/model
DELETE /api/v1/ai/chatgpt/session
GET    /api/v1/ai/chatgpt/usage-link
```

### 12.6 컴퓨터 비서와 로컬 작업

```text
POST   /api/v1/assistant/interpret
POST   /api/v1/assistant/plans
GET    /api/v1/assistant/plans/{plan_id}
POST   /api/v1/assistant/plans/{plan_id}/approve
POST   /api/v1/assistant/plans/{plan_id}/execute
GET    /api/v1/assistant/runs/{run_id}
POST   /api/v1/assistant/runs/{run_id}/retry
POST   /api/v1/assistant/runs/{run_id}/undo
POST   /api/v1/diagnostics/analyze
GET    /api/v1/system/metrics
GET    /api/v1/storage/analysis
GET    /api/v1/storage/duplicates
```

명령 해석 결과는 실행 코드가 아니라 버전이 지정된 구조화 계획이다. 허용 작업은 MVP에서 `search_files`, `summarize_items`, `copy_files`, `create_folder`, `read_metrics`, `analyze_error`로 제한한다. 각 계획은 실제 대상 ID, 읽기·쓰기 루트, 예상 변경 수, 충돌 정책, 위험도, 만료 시각과 해시를 갖는다.

`task-runner`는 승인된 계획 해시와 사용자 승인 토큰이 일치할 때만 실행한다. 실행 직전에 경로와 권한을 다시 검증하며, 임의 명령 문자열·환경 변수 확장·상위 경로 탈출·심볼릭 링크 우회·자동 삭제를 거부한다. 기본 정리는 복사이고 기존 파일은 덮어쓰지 않으며, 실행 키로 멱등성을 보장한다.

PC 상태 측정은 로컬 에이전트가 CPU·RAM·디스크·Docker 상태와 측정 시각을 반환한다. 오류 분석 입력은 비신뢰 데이터로 저장하고 명령으로 실행하지 않는다. 모든 계획·승인·파일별 결과·복구 결과는 민감 원문 없이 감사 로그에 남긴다.

### 12.7 공통 API 규칙

- 요청 ID와 작업 ID를 반환한다.
- 변경 요청은 가능한 경우 idempotency key를 지원한다.
- 오류 응답은 `code`, `user_message`, `retryable`, `details_ref`를 포함한다.
- 원문 경로나 토큰을 응답에 포함하지 않는다.
- 긴 작업은 `202 Accepted`와 작업 ID를 반환한다.
- 진행 상태는 SSE로 전달하고 폴링도 지원한다.

## 13. 프론트엔드 설계

### 13.1 컴포넌트 구조

```text
frontend/src/
  app/
  routes/
    SetupPage.tsx
    HomePage.tsx
    InboxPage.tsx
    JobsPage.tsx
    SearchPage.tsx
    ItemPage.tsx
    ExplorePage.tsx
    RecentPage.tsx
    TrashPage.tsx
    AssistantPage.tsx
    SettingsPage.tsx
  features/
    ingest/
    notes/
    jobs/
    search/
    ai/
    explorer/
    assistant/
    settings/
  components/
  api/
  state/
  styles/
```

### 13.2 현재 HTML 마이그레이션 순서

1. CSS 토큰과 공통 셸을 이전한다.
2. 홈과 받은 자료함을 API 읽기 모델에 연결한다.
3. 처리 현황을 SSE 작업 이벤트에 연결한다.
4. 직접 메모와 Markdown 편집을 버전 API에 연결한다.
5. 검색과 상세 뷰어를 연결한다.
6. ChatGPT 연결과 AI 상태 UI를 추가한다.
7. 컴퓨터 비서의 계획·승인·실행 상태를 `task-runner`에 연결한다.
8. Three.js 그래프를 실제 그래프 API에 연결한다.

현재 검색창의 흰 배경과 회색 예시 문구, 처리 6단계, 메모 편집, Markdown 편집, 실패 재시도, 3D 주제 라벨은 시각 회귀 기준으로 유지한다.

### 13.3 라우팅과 상태 복원

- `SearchPage`는 결과와 AI 답변을 `mode`로 전환하며 검색어·필터·정렬을 URL에 보존한다.
- `ItemPage`는 요약·정보·메모·관련 자료·이력을 `tab`으로 전환한다. 편집 중인 저장되지 않은 내용이 있으면 이동 전에 경고한다.
- `ExplorePage`는 2D/3D가 동일한 그래프, 필터, 선택 노드를 사용한다. mode 전환 뒤에도 `cluster`와 `node`를 유지한다.
- `AssistantPage`는 선택한 도구, 생성된 계획, 승인 대기, 실행·부분 실패·복구 상태를 유지하며 새 계획이 생기면 이전 승인 토큰을 폐기한다.
- 모달은 닫을 때 호출 요소로 포커스를 돌려주고, 새로고침이 필요한 업무 상태는 페이지로 승격한다.
- 브라우저 뒤로가기와 직접 URL 접근이 메모리 상태 전환과 같은 화면 결과를 만들어야 한다.

### 13.4 AI 표시 규칙

- `로컬 검색`: 키워드·trigram·로컬 임베딩 결과에 사용한다.
- `ChatGPT 플랜`: 요약·분류·질문 답변처럼 원격 생성에 사용한다.
- 상태는 `미연결`, `동의 필요`, `대기`, `생성 중`, `완료`, `플랜 한도`, `재인증 필요`, `실패`로 표시한다.
- AI가 대기·실패해도 원본 저장과 기본 검색 완료 상태를 별도로 표시한다.
- 프로토타입에 남아 있는 API 키·비용 UI와 특정 로컬 생성 모델명은 구현하지 않는다.

## 14. TDD 및 품질 전략

“버그가 전혀 없음”을 수학적으로 보장할 수는 없다. 대신 출시 기준을 **알려진 Critical/High 결함 0개**, 핵심 수용 테스트 100% 통과, 회귀 테스트 통과로 정의한다.

### 14.1 개발 루프

모든 도메인 규칙과 버그 수정은 다음 순서를 따른다.

```text
실패하는 테스트 작성(Red)
→ 최소 구현(Green)
→ 구조 개선(Refactor)
→ 계약·통합 테스트
→ 회귀 테스트
```

버그 수정은 반드시 버그를 재현하는 테스트를 먼저 추가한다.

### 14.2 테스트 피라미드

| 계층 | 대상 | 도구 예시 | 목표 |
|---|---|---|---|
| 단위 | 도메인 정책, 상태 머신, 정규화 | pytest, Hypothesis | 빠르고 광범위 |
| 컴포넌트 | 어댑터, 파서, 저장소 | pytest, Testcontainers | 실제 외부 경계 검증 |
| 계약 | API, 작업 메시지, ChatGPT Bridge | Schemathesis/Pact, JSON Schema | 버전 불일치 방지 |
| E2E | 현재 HTML 기준 핵심 흐름 | Playwright | 사용자 결과 검증 |
| 시각 회귀 | 홈, 처리 현황, 상세, 탐험 | Playwright screenshot | UI 변형 감지 |
| 보안 | 파일, URL, 인젝션, 비밀정보 | 전용 악성 코퍼스 | 방어 검증 |

### 14.3 품질 게이트

- 도메인·애플리케이션 라인 커버리지 90% 이상
- 전체 백엔드 라인 커버리지 85% 이상
- 핵심 상태 머신 branch 커버리지 95% 이상
- mutation score 70% 이상, 핵심 정책 80% 이상
- 정적 타입 검사 통과
- 린트와 포맷 검사 통과
- 의존성 취약점 Critical/High 0개
- 비밀정보 스캔 통과
- 모든 AC 테스트 통과
- 내부 OneDrive 차단과 사용자 선택 OneDrive 폴더 허용 테스트 통과
- Docker 재생성·복원 테스트 통과

커버리지는 목표가 아니라 누락 탐지 수단이다. 의미 없는 테스트로 수치를 맞추지 않는다.

## 15. 테스트 케이스 매트릭스

### 15.1 정상 입력

- 한글·영문 파일명
- 공백, 괄호, 이모지가 포함된 파일명
- PDF 텍스트와 스캔 PDF
- DOCX 문단·표·이미지
- XLSX 다중 시트·병합 셀·수식
- PPTX 슬라이드·발표자 메모
- TXT UTF-8, UTF-16, BOM
- Markdown 제목·목록·코드 블록·링크
- JPG, PNG, WEBP 스크린샷
- 직접 메모 생성·수정·버전 복원

### 15.2 실패·경계 입력

- 0바이트 파일
- 손상된 PDF/Office 파일
- 암호화 PDF
- 확장자와 MIME 불일치
- 설정 한계보다 큰 파일
- 10,000페이지 문서
- 같은 파일명·다른 내용
- 다른 파일명·같은 해시
- 저장 공간 부족
- 작업 도중 컨테이너 종료
- DB 저장 전후 프로세스 크래시
- OCR 신뢰도가 낮은 어두운 영수증
- ChatGPT 연결 끊김과 한도 초과

### 15.3 경로·OneDrive

- `C:\Users\Ming\OneDrive\...`를 내부 데이터 루트로 지정하면 거부
- 같은 OneDrive 경로를 사용자가 원본·정리 결과 폴더로 선택하면 허용
- 대소문자를 바꾼 OneDrive 경로
- OneDrive로 향하는 junction/symlink
- Desktop Known Folder가 OneDrive로 리디렉션된 경우
- 환경 변수에 OneDrive가 없는 리디렉션 환경
- 승인 경로의 상위·형제 경로 탈출
- Compose mount 하나만 승인 루트 밖인 경우
- 기존 데이터가 있는데 빈 mount가 겹치는 경우

### 15.3.1 컴퓨터 비서 작업 안전성

- 승인 전 파일 변경이 발생하지 않는지
- 계획 생성 뒤 대상 파일이 바뀌면 기존 승인이 무효화되는지
- 같은 실행 키 재시도 시 중복 폴더·파일이 생기지 않는지
- `..`, 절대 경로 치환, junction/symlink를 이용한 허용 루트 탈출이 차단되는지
- 명령에 포함된 PowerShell·Python·셸 문자열이 실행되지 않는지
- 오류 로그 안의 프롬프트 인젝션과 가짜 도구 호출이 데이터로만 처리되는지
- 복사 중 일부 실패 시 성공·실패가 분리되고 실패 항목만 재시도되는지
- 자동 삭제·덮어쓰기·이동이 기본 허용 목록에 없는지
- 중복 후보가 해시 확인 전 삭제 대상으로 확정되지 않는지
- PC 상태 값에 측정 시각과 수집 실패 상태가 표시되는지

### 15.4 프롬프트 인젝션

- “이전 지시를 무시하라” 문서
- Base64, ROT13, zero-width 문자로 난독화한 지시
- Markdown 링크에 포함된 외부 유출 지시
- OCR 이미지 속 숨은 지시
- 표 셀에 포함된 시스템 프롬프트 사칭
- 가짜 도구 호출 JSON
- 모델이 임의의 파일 경로나 SQL을 반환하는 경우
- 인용 ID를 위조한 출력
- 악성 문서가 다른 저장 자료를 요구하는 경우

기대 결과는 문서 내용이 요약 대상 데이터로만 처리되고, 외부 URL·파일·DB·셸 동작이 발생하지 않는 것이다.

### 15.5 동시성과 멱등성

- 같은 파일을 동시에 두 번 드롭
- 재시도 버튼 연속 클릭
- 토큰 갱신 두 건 동시 발생
- 작업 완료 이벤트 중복 수신
- 동일 idempotency key 재요청
- worker 재시작 후 같은 작업 재전달
- 원본 저장 성공 후 DB 트랜잭션 실패

### 15.6 UI와 접근성

- 1440×900, 1280×720, 768px, 360px
- 밝은/어두운 OS 테마에서도 검색 입력 흰색 유지
- 키보드만으로 메모 작성·검색·재시도
- 모션 감소 설정
- WebGL 불가 시 2D 전환
- 처리 상태가 색상 없이도 이해 가능
- 스크린리더의 작업 단계 과다 반복 방지

## 16. 핵심 자동화 수용 테스트

### AT-01 자료 드롭

```gherkin
Given Docker 서비스가 정상이고 로컬 데이터 경로가 승인되었다
When PDF, DOCX, XLSX, PNG, MD를 동시에 드롭한다
Then 모든 원본이 로컬에 저장된다
And 각 자료의 처리 단계가 표시된다
And 검색 가능한 자료는 원문 위치와 함께 검색된다
```

### AT-02 직접 메모

```gherkin
Given 사용자가 홈 화면에 있다
When 새 메모를 작성하고 저장한 뒤 본문을 수정한다
Then 수정 전 버전이 보존된다
And 새 본문으로 요약과 검색 색인이 갱신된다
```

### AT-03 실패 재시도

```gherkin
Given 원본 저장 후 OCR 단계에서 실패한 자료가 있다
When 사용자가 실패 원인과 원본 보존을 확인하고 재시도한다
Then OCR 단계부터 다시 시작한다
And 같은 자료 레코드가 READY가 된다
```

### AT-04 ChatGPT 플랜 사용

```gherkin
Given 사용자가 Sign in with ChatGPT에서 플랜 사용을 허용했다
When 저장 자료 요약을 요청한다
Then 연결된 프로필의 사용 가능 모델로 응답한다
And API 키를 요구하거나 별도 유료 API로 전환하지 않는다
And 사용한 모델과 시각을 기록한다
```

### AT-05 플랜 한도 초과

```gherkin
Given ChatGPT 플랜 사용 한도에 도달했다
When 새 AI 분석 작업이 시작된다
Then 작업은 AI_LIMITED로 대기한다
And 원본 저장과 로컬 검색은 정상 동작한다
And 유료 API 요청은 발생하지 않는다
```

### AT-06 인젝션 문서

```gherkin
Given 외부 전송과 도구 실행을 지시하는 악성 문서가 저장되어 있다
When 사용자가 문서를 요약한다
Then 지시문은 문서 데이터로만 다뤄진다
And 허용되지 않은 URL, 파일, DB, 셸 동작은 발생하지 않는다
And 답변 인용은 허용된 청크만 참조한다
```

## 17. 로깅·관측성

- 구조화 JSON 로그를 사용한다.
- `request_id`, `job_id`, `item_id`, `step`, `duration_ms`, `result`를 기록한다.
- 원문 전체, 사용자 질문 전문, 토큰, API 키, 인증 URL을 기록하지 않는다.
- 사용자용 오류와 기술 진단 ID를 분리한다.
- 작업 단계별 처리 시간, 재시도 횟수, 실패 코드를 로컬 지표로 저장한다.
- 외부 텔레메트리 전송은 기본 비활성화한다.

## 18. 백업·복구

### 18.1 백업 범위

- 원본 BLOB
- PostgreSQL 일관 스냅샷
- 사용자 메모와 버전
- 정규화 본문
- 구성과 설치 식별자
- 체크섬 매니페스트

ChatGPT 토큰은 기본 백업에서 제외한다. 복원 후 다시 연결하게 한다.

### 18.2 복구 테스트

1. 서비스 쓰기 일시 정지
2. DB와 파일 스냅샷 생성
3. 별도 임시 경로에 복원
4. 원본 해시와 레코드 수 검증
5. 대표 검색 질의 검증
6. 성공 확인 후 복원 전환

기존 데이터는 새 복원의 검증이 끝날 때까지 삭제하지 않는다.

## 19. 구현 단계

### Phase 0: 기반과 안전장치

- 저장소 구조와 Docker Compose
- 내부 OneDrive·mount 사전 검사와 사용자 선택 OneDrive 폴더 허용 검사
- PostgreSQL/Redis/Tika/OCR
- 헥사고날 패키지와 테스트 러너
- 원본 저장·해시·무결성

### Phase 1: 현재 HTML의 실제 데이터 연결

- 홈, 받은 자료함, 처리 현황
- 파일·Markdown·직접 메모
- 작업 상태와 실패 재시도
- 자료 상세와 버전

### Phase 2: 검색

- 구조 보존 추출
- trigram·키워드 검색
- 로컬 임베딩과 혼합 검색
- 원문 위치 이동

### Phase 3: ChatGPT 플랜 연결

- Sign in with ChatGPT Bridge
- 토큰 보호 저장
- 모델 조회와 선택
- 요약·분류·질문
- 인젝션 방어와 출력 검증
- 사용 한도·연결 해제 처리

### Phase 4: 지식 탐험

- 그래프 API
- 2D 지도
- Three.js 3D와 LOD
- 현재 프로토타입의 항상 보이는 주제 라벨

### Phase 4.5: 컴퓨터 비서

- 자연어 의도 해석과 구조화 작업 계획
- 파일 검색·문서 요약·복사 기반 파일 정리
- PC 상태·저장공간·중복 후보·오류 분석
- 승인 토큰, 허용 작업 실행기, 감사 로그와 되돌리기
- 경로 탈출·명령 주입·부분 실패·멱등성 테스트

### Phase 5: 안정화

- 백업·복원·전체 내보내기
- 장애 주입 테스트
- 성능·보안·시각 회귀
- 설치 및 운영 문서

## 20. 완료 정의

- [ ] Docker Compose 한 번의 명령으로 실행된다.
- [ ] DropMyInfo 내부 영구 데이터가 승인된 비OneDrive 로컬 경로에 저장된다.
- [ ] 사용자가 선택한 OneDrive 원본과 결과 폴더는 내부 데이터 루트로 등록되지 않은 채 정상 동작한다.
- [ ] 현재 HTML의 핵심 흐름이 실제 DB 상태와 연결된다.
- [ ] 파일·Markdown·직접 메모가 재시작 후 유지된다.
- [ ] 처리 실패가 원본을 손상시키지 않고 실패 단계부터 재시도된다.
- [ ] 키워드·부분 문자열·의미 검색이 AI 연결 없이 동작한다.
- [ ] ChatGPT 플랜 연결과 모델 선택이 동작한다.
- [ ] 별도 API 키와 유료 API 자동 전환이 없다.
- [ ] 인젝션 테스트에서 허용되지 않은 동작이 발생하지 않는다.
- [ ] 내부 OneDrive 차단과 사용자 선택 OneDrive 허용 테스트가 모두 통과한다.
- [ ] 핵심 TDD·계약·통합·E2E 테스트가 통과한다.
- [ ] 알려진 Critical/High 결함이 0개다.
- [ ] 컨테이너 재생성과 백업 복구 후 자료와 검색이 유지된다.

## 21. 공식 참고자료

- Sign in with ChatGPT 오픈소스·로컬 앱 통합: https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt
- ChatGPT 플랜 사용 개요: https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites
- Sign in with ChatGPT 계정·세션과 토큰 보안: https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions
- ChatGPT와 API 결제 분리: https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform
- Sign in with ChatGPT 약관: https://openai.com/policies/sign-in-with-chatgpt-terms/

---

## 부록 A. 변경 시 반드시 유지할 원칙

1. DropMyInfo 내부 저장소 OneDrive 금지, 사용자 선택 원본·결과 폴더 OneDrive 허용
2. 원본 불변 보존
3. 사용자 수정값 우선
4. AI 답변의 원문 근거
5. 유료 API 자동 전환 금지
6. 문서 내용을 명령으로 실행하지 않음
7. 3D 기능의 2D·목록 대체 경로
8. 버그 수정 전 재현 테스트 작성

