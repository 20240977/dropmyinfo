// API 호출 래퍼: CSRF 토큰 자동 발급·첨부, 공통 오류 형식 (구현설계서 15.1)

export type ApiErrorBody = {
  code: string
  user_message: string
  retryable: boolean
  details_ref?: string | null
  [key: string]: unknown
}

export class ApiError extends Error {
  readonly status: number
  readonly body: ApiErrorBody
  constructor(status: number, body: ApiErrorBody) {
    super(body.user_message || body.code)
    this.status = status
    this.body = body
  }
  get code(): string {
    return this.body.code
  }
}

let csrfToken: string | null = null
let csrfPromise: Promise<string> | null = null

async function ensureCsrf(): Promise<string> {
  if (csrfToken) return csrfToken
  if (!csrfPromise) {
    csrfPromise = fetch('/api/v1/session', { credentials: 'same-origin' })
      .then((r) => r.json() as Promise<{ csrf_token: string }>)
      .then((b) => {
        csrfToken = b.csrf_token
        return b.csrf_token
      })
      .finally(() => {
        csrfPromise = null
      })
  }
  return csrfPromise
}

export function resetCsrfForTests(): void {
  csrfToken = null
  csrfPromise = null
}

type Options = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  rawBody?: BodyInit
  headers?: Record<string, string>
  signal?: AbortSignal
  idempotencyKey?: string
}

async function toError(res: Response): Promise<ApiError> {
  let body: ApiErrorBody
  try {
    body = (await res.json()) as ApiErrorBody
  } catch {
    body = { code: `HTTP_${res.status}`, user_message: '서버에 연결하지 못했습니다.', retryable: true }
  }
  return new ApiError(res.status, body)
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const method = opts.method ?? 'GET'
  const headers: Record<string, string> = { ...(opts.headers ?? {}) }
  let body: BodyInit | undefined = opts.rawBody
  if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  if (method !== 'GET') headers['X-DMI-CSRF'] = await ensureCsrf()
  if (opts.idempotencyKey) headers['Idempotency-Key'] = opts.idempotencyKey

  let res = await fetch(`/api/v1${path}`, { method, headers, body, credentials: 'same-origin', signal: opts.signal })
  if (res.status === 403 && method !== 'GET') {
    // 토큰이 만료·교체된 경우 한 번만 다시 받는다
    const err = await toError(res.clone())
    if (err.code === 'CSRF_INVALID') {
      csrfToken = null
      headers['X-DMI-CSRF'] = await ensureCsrf()
      res = await fetch(`/api/v1${path}`, { method, headers, body, credentials: 'same-origin', signal: opts.signal })
    }
  }
  if (!res.ok) throw await toError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

// POST 요청의 SSE 응답을 이벤트 단위로 읽는다 (질문 답변 스트리밍). 시작 전 오류는 ApiError로 던진다.
export async function* apiEventStream(
  path: string,
  body: unknown,
  signal?: AbortSignal,
): AsyncGenerator<{ event: string; data: Record<string, unknown> }> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', 'X-DMI-CSRF': await ensureCsrf() }
  const res = await fetch(`/api/v1${path}`, { method: 'POST', headers, body: JSON.stringify(body), credentials: 'same-origin', signal })
  if (!res.ok || !res.body) throw await toError(res)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx: number
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      let event = 'message'
      let data = ''
      for (const line of raw.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('data:')) data += line.slice(5).trim()
      }
      if (data) yield { event, data: JSON.parse(data) as Record<string, unknown> }
    }
  }
}
