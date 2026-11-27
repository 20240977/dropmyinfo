# chatgpt-bridge 내부 API 계약 (Phase 25 확정)

`chatgpt-bridge`(Node.js)와 `api`·`worker`(Python) 사이의 계약이다. DevKit 세부가 바뀌어도 이 계약은 바꾸지 않는다(구현설계서 12.1).
계약 테스트: `services/py/tests/contract/test_bridge_contract.py` (Phase 26 구현 전까지 빨간 상태).

## 1. 스파이크 결과 (2026-11-26)

| 항목 | 확인 결과 |
|---|---|
| DevKit | `github.com/openai/sign-in-with-chatgpt-devkit` 커밋 `0a36fefeb913055c8c7a1a29b63d82b96b2e841a`(2026-10-07), `@siwc/local` 0.1.0. npm에 배포되지 않아 이 커밋을 고정해 소스로 빌드한다. Node 22 이상 |
| 라이선스 | **Sign-in with ChatGPT DevKit Noncommercial License 1.0.** 개인 학습·실험·개발 같은 비상업 목적만 허용. 상업적 사용은 OpenAI와 별도 서면 계약 필요. DevKit을 고치면 같은 라이선스로만 배포 가능. DevKit을 호출만 하는 독립 코드는 "수정 저작물"이 아니다 |
| 로그인 | PKCE(S256)·state·nonce는 DevKit이 처리. 루프백 콜백 `http://127.0.0.1:<port>/auth/callback`. 첫 등록 때 OpenAI가 `client_id`를 발급(`dynamic_agent_client`로 시작). 실제 계정 로그인 성공, 세션 `connected`, `sharing=true` |
| 설치 ID | `ext_agent_host_id`는 `urn:uuid:…` 형식으로 `chatgpt-host.json`에 저장. 재시작·계정 전환 뒤에도 같은 값을 쓴다(설치 수명 = 데이터 루트 수명) |
| 자격 증명 | `chatgpt-auth.json`(버전 3)은 전체가 `ciphertext`로 암호화 저장. 암호화 제공자는 앱이 주입(평문 저장 불가) |
| 모델 목록 | 10개, 응답 약 1.9초. 항목은 `slug`·`displayName`. 이름은 계정·시점마다 바뀌므로 하드코딩하지 않는다 |
| 스트리밍 생성 | Responses API(`store:false`, `stream:true`). 첫 조각 1.6초, 전체 1.9초, 조각 15개 |
| 한도·권한 오류 | 실제로 일으키지 못해 DevKit `errors.ts`와 공식 문서로 확인(아래 3장) |

## 2. 공통 규칙

- 망: `backend`(내부)에서만 접근. 모든 요청에 `X-DMI-Internal-Token` 헤더(설치 시 만든 공유 토큰). 없거나 틀리면 401 `AI_BRIDGE_FORBIDDEN`.
- 오류 본문: `{"code": str, "message": str, "retryable": bool}` (message는 한국어 사용자 문구).
- 토큰·인증 URL·요청 본문은 로그에 남기지 않는다. 응답에도 토큰을 넣지 않는다.
- API 키나 유료 API로 자동 전환하지 않는다(PRD 2546).

## 3. 오류 코드 변환

| 앱 코드 | HTTP | retryable | DevKit·서버 원인 |
|---|---|---|---|
| `AI_NOT_CONNECTED` | 409 | false | 세션 `disconnected` |
| `AI_REAUTH_REQUIRED` | 401 | false | 세션 `reauth_required`, refresh 실패(`invalid_grant` 등), `subscription_sharing_invalid_user` |
| `AI_NO_PLAN_ACCESS` | 403 | false | `sharing=false`(권한 범위 없음), `subscription_sharing_user_not_eligible`, `subscription_sharing_v2_client_not_enabled`, `subscription_sharing_route_not_supported` |
| `AI_LIMITED` | 429 | false | `subscription_sharing_usage_limit_exceeded` (스트림 도중에도 올 수 있음) |
| `AI_UNAVAILABLE` | 503 | true | `subscription_sharing_usage_unavailable`, `subscription_sharing_user_unavailable`, `network_error`, `connection_error`, 5xx |
| `AI_BAD_REQUEST` | 400 | false | `subscription_sharing_unsupported_capability`, 잘못된 모델·입력 |

## 4. 엔드포인트

### `GET /internal/status`
```json
{"status": "connected|disconnected|reauth_required", "sharing": true, "account_label": "Connection 1", "model": "gpt-…" }
```
`account_label`·`model`은 없으면 `null`. 이메일·토큰은 넣지 않는다.

### `POST /internal/connect` → 200
```json
{"authorize_url": "https://auth.openai.com/…"}
```
브리지가 루프백 콜백을 먼저 열고 URL을 돌려준다. 화면이 새 창으로 연다. 콜백 포트는 `17832` 고정(첫 등록 때 포트가 고정되므로 바꾸지 않는다). 연결이 끝나면 `status`가 `connected`가 된다.

### `DELETE /internal/connection` → 204
토큰을 폐기(revocation)하고 지운다. `client_id`와 설치 ID는 남긴다.

### `GET /internal/models` → 200
```json
{"models": [{"slug": "gpt-…", "display_name": "…"}], "selected": "gpt-…"}
```

### `PUT /internal/model` `{"slug": "gpt-…"}` → 200 `{"selected": "gpt-…"}`
목록에 없는 slug면 400 `AI_BAD_REQUEST`.

### `POST /internal/generate`
요청 `{"instructions": str, "input": str, "json_schema": object|null, "model": str|null}`
응답 200 `{"text": str, "json": object|null, "model": str}`. `json_schema`가 있으면 결과를 검증해 `json`에 넣고, 맞지 않으면 502 `AI_BAD_OUTPUT`(retryable true).

### `POST /internal/stream` → `text/event-stream`
요청은 `generate`와 같다(`json_schema` 제외). 이벤트:
- `event: delta` `data: {"text": "조각"}`
- `event: done` `data: {"text": "전체", "model": "gpt-…"}`
- `event: error` `data: {"code": "AI_LIMITED", "message": "…", "retryable": false}` (스트림 도중 한도 등)

연결 전 오류는 스트림을 열지 않고 위 오류 본문과 HTTP 상태로 돌려준다.

## 5. 계약 테스트 실행 방법

브리지 내부 API는 `backend` 망에만 있어 호스트에서 바로 부를 수 없다. 임시 컨테이너를 그 망에 붙여 실행한다.

```bash
docker run -d --name dmi-contract python:3.12.15-slim-bookworm sleep 3600
docker exec dmi-contract pip install -q httpx==0.28.1 pytest==8.3.4   # 기본 망에서 설치
docker network connect dropmyinfo_backend dmi-contract
docker cp services/py/tests/contract/test_bridge_contract.py dmi-contract:/t.py
docker exec -e DMI_BRIDGE_URL=http://chatgpt-bridge:8300 -e DMI_INTERNAL_TOKEN="$(cat <데이터 루트>/config/app-secret.key)" dmi-contract python -m pytest -q /t.py
docker rm -f dmi-contract
```

Phase 26 결과(2026-11-26): 연결 전 5 통과·2 건너뜀, 실제 계정 연결 후 6 통과·1 건너뜀(이미 연결되어 새 로그인 시작 검사 생략). 브리지 로그에 토큰·인증 URL 없음.
