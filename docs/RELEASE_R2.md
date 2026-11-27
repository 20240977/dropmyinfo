# DropMyInfo R2 출시 준비 기록 (Phase 47)

작성 2026-11-27. 브랜치 `feat/implementation`. R2 태그 `v0.2.0`(2026-11-27, 로컬 태그).

## 1. 재실행 결과

| 항목 | 결과 | 비고 |
|---|---|---|
| E2E 전체(AC-01·06·07·14 포함, 32개 파일) | 99개 통과, 실패 0 (35.9분) | 시각 회귀·성능 측정 파일은 아래 따로 |
| E2E 전체 재실행(Phase 48 뒤, 시험 자료 자동 정리 포함) | 104개 통과, 실패 0 (23.8분) | 2026-11-27, 깨끗한 자료에서 시작 |
| 빈 상태 시각 회귀(AC-14) | 32/32 통과, Chromium·Edge | 빈 데이터 루트 필요(Phase 45) |
| 구조 회귀(AC-14) | 6/6 통과, Chromium·Edge | |
| 장애 주입(AC-07, NFR-REL) | 5/5 통과 | Phase 44 |
| 접근성 axe | 위반 0 | Phase 45 |
| Python 단위 / 컴포넌트 | 427 / 43 통과 | |
| 웹 단위 | 39 통과 | |
| Python 단위 / 컴포넌트(Phase 48 뒤) | 431 / 45 통과 | |
| 보안 스캔(Trivy·pip-audit·npm audit·gitleaks) | High·Critical 0 (Moderate 2 예외) | Phase 43, 설계서 17.2 |

## 2. 알려진 결함과 분류

| 분류 | 내용 | 영향 | 계획 |
|---|---|---|---|
| Critical | 없음 | | |
| High | 없음 | | |
| 해결 | 혼합 검색 p95가 10만 청크에서 목표 2초를 넘던 문제 | `shared_buffers` 512MB와 자동 예열로 p95 1,043ms(설계서 11.8) | |
| Medium | 임베딩 처리량 초당 약 6.6청크(목표 20) | 큰 폴더 첫 색인이 오래 걸림. 키워드 검색은 먼저 됨 | Phase 48: 묶음 크기·ONNX Runtime(+9%) 모두 이득이 작음(설계서 11.6). 작은 모델이나 GPU는 사용자 결정 |
| Low | worker가 처리 중 죽으면 복구까지 최대 약 6분 | 그동안 해당 자료가 '처리 중'으로 보임 | 설계(heartbeat 5분) 유지 |
| Low | react-router 6.x Moderate 2건 | SSR·외부 이동 링크를 쓰지 않아 해당 없음 | 라우터 개편 때 |
| 해결 | 호스트 에이전트의 재부팅 뒤 자동 시작 | 2026-11-27 18:45 부팅 → 18:46 작업 스케줄러가 시작(결과 0x41301 실행 중), 토큰 없는 요청 401 | |
| Low | 재부팅 직후 Docker Desktop이 자동으로 켜지지 않음 | 로그인 뒤 앱이 바로 열리지 않음(자료 손실 없음) | Docker Desktop 'Start when you sign in'(사용자 설정) |
| 해결 | 재부팅 뒤 api가 DB 준비 전 10번 재시작 | api가 DB를 최대 90초 기다림(Phase 48) | |
| 해결(High) | 큰 자료를 삭제함에 넣으면 검색·정리 계획이 14~16초 | 삭제함 자료 청크를 검색 색인에서 뺌, 마이그레이션 0007(Phase 48, 설계서 11.8) | |
| 해결(High) | 큰 자료함에서 삭제·복원이 6초 넘게 걸림(부분 색인만 있음) | 청크 전체 색인, 마이그레이션 0008(Phase 48) | |
| 해결 | 에이전트가 켜져 있으면 상태·기능 조회마다 약 1초, 업로드·메모 저장 뒤 화면 전환이 그만큼 늦음 | api가 실측값을 10초 기억(동시 요청은 한 번만), 저장 뒤 새로 고침을 기다리지 않고 바로 이동(Phase 48) | |
| 해결(High) | DB `/dev/shm` 64MB라 VACUUM·병렬 질의 실패 | `shm_size: 1g`(Phase 48) | |
| 해결 | 검색 품질 Recall@5가 0.80으로 나왔던 문제 | E2E 시험 자료 422건을 휴지통으로 옮긴 뒤(복원 가능) 0.98(49/50, 키워드 1.00·의미 0.95). 놓친 질의 1개: '섬 관광 계획'. 측정용 자료 25건만 있는 조건이라 시험 자료가 섞였던 Phase 29 측정(0.90)보다 쉬운 조건이다 | 시험이 남긴 자료를 시험 끝에 지우도록 정리(버퍼) |
| 확인 대기 | `docs/INSTALL.md`를 새 PC에서 처음부터 따라 해 보기 | 문서 누락 가능성 | 새 PC 또는 새 Windows 사용자 계정에서 확인 |

## 3. 남은 일

1. ~~혼합 검색 p95~~ 1,043ms, ~~검색 품질~~ Recall@5 0.98 — 완료.
2. ~~PRD 부록 A 대조표~~ 완료(4장).
3. ~~프로토타입 SHA-256(기준값과 같음)·문서 버전(구현 설계서 1.1)·`v0.2.0` 태그~~ 완료.
4. 사용자 확인: ~~재부팅 뒤 에이전트 자동 시작~~ 확인(2026-11-27), 새 PC에서 `docs/INSTALL.md`대로 설치.
5. 버퍼(Phase 48~49): ~~시험 자료 자동 정리~~ 완료(`tests/e2e/global-teardown.ts`). 임베딩 처리량은 모델·하드웨어 결정 대기.

## 4. PRD 부록 A 완료 정의 대조 (2026-11-27)

| # | 완료 조건 | 판정 | 근거(시험·기록) |
|---|---|---|---|
| 1 | Docker Compose로 전체 서비스가 시작된다 | 통과 | `scripts\start.ps1`, `fault.spec.ts` D3(전체 삭제 후 `compose up`), 모든 E2E |
| 2 | 내부 OneDrive 경로 차단, 사용자가 고른 OneDrive 원본·내보내기 위치는 정상 | 통과(차단은 자동, 허용은 설계·수동) | `scripts/tests/DmiPreflight.Tests.ps1`, `test_http_security_and_gate.py`. 허용 쪽은 브라우저 폴더 핸들만 써서 위치 제한이 없음(설계서 7.x) |
| 3 | 모든 영구 데이터가 승인된 로컬 bind mount에 저장된다 | 통과 | `test_compose_policy.py`(이름 있는 볼륨 금지·데이터 루트 아래만) |
| 4 | PDF·DOCX·XLSX·PPTX·TXT·PNG/JPG·공개 URL 저장 | 통과 | `ac01.spec.ts`(8종 한 번에 접수→검색 가능) |
| 5 | 원본 해시와 불변 보존 검증 | 통과 | 무결성 검사(`maintenance.spec.ts`), 원본 읽기 전용 보관, `fault.spec.ts` D3 원본 SHA-256 재확인 |
| 6 | 한국어·영어 OCR 결과 검색 | 통과 | `ac01.spec.ts`(한국어 스크린숏), `retry.spec.ts`(OCR 재시도) |
| 7 | Excel 결과가 시트·셀 위치 표시 | 통과 | `test_extractors_more.py`(시트·범위·병합 셀), 뷰어 시트 탭 |
| 8 | 정확·부분 문자열·의미 검색 통합 | 통과 | `search.spec.ts`, 검색 품질 Recall@5 0.98(2026-11-27, 시험 자료 정리 후) |
| 9 | 검색 결과에서 원문 열기 | 통과 | `search.spec.ts`, `keyboard.spec.ts`(키보드로 위치 링크) |
| 10 | AI 요약·질문 답변에 원문 근거 연결 | 통과 | `ask.spec.ts`(AC-04 인용→원문 위치, AC-05 근거 없음) |
| 11 | 사용자 수정값이 AI 재분석에 덮어써지지 않음 | 통과 | `ac06.spec.ts` |
| 12 | 2D·3D 탐험이 실제 자료와 연결 | 통과 | `explore.spec.ts`, `explore3d.spec.ts`(AC-09) |
| 13 | WebGL 없이 2D 탐험 | 통과 | `explore3d.spec.ts`(AC-10) |
| 14 | 컨테이너 재생성 후 데이터 유지 | 통과 | `fault.spec.ts` D3(AC-07) |
| 15 | 전체 내보내기와 복원 검증 | 통과 | `export.spec.ts`(AC-11), `backup.spec.ts`(복원 검증), 새 데이터 루트 복원 실측(Phase 39) |
| 16 | 실패 작업 확인·재시도 | 통과 | `retry.spec.ts`, `keyboard.spec.ts` |
| 17 | 9개 화면 구조가 기준 HTML과 일치 | 통과 | `structure.spec.ts`, `visual.spec.ts` |
| 18 | 컴퓨터 비서 8개 카드·설정 5개 탭 순서 | 통과 | `structure.spec.ts` |
| 19 | 빈 초기 상태에서 가상 자료·통계·AI 답변 0개 | 통과 | `visual.spec.ts`(빈 데이터 루트), `structure.spec.ts`, 시스템 상태 '가상 예시 데이터 0개' |
| 20 | 1180·820·560px 반응형 전환이 시각 회귀에서 일치 | 통과 | `visual.spec.ts` 32/32(Chromium·Edge), `responsive.spec.ts` |
| 21 | OAuth 토큰·인증 URL·원문 전체가 로그에 없음 | 통과 | `log-audit.spec.ts`, `test_log_audit.py`, `dropmyinfo audit-logs` |

21개 조건 모두 자동 시험이나 실측 기록으로 확인했다. 2번의 "OneDrive 사용자 자료 허용"만 자동 시험 대신 설계와 수동 확인에 기댄다.
