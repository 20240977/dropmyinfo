// 브리지의 순수 로직: DevKit 오류 → 앱 오류 코드 변환, JSON 출력 추출·검증 (계약 3장)

export type AppErrorCode =
  | "AI_NOT_CONNECTED"
  | "AI_REAUTH_REQUIRED"
  | "AI_NO_PLAN_ACCESS"
  | "AI_LIMITED"
  | "AI_UNAVAILABLE"
  | "AI_BAD_REQUEST"
  | "AI_BAD_OUTPUT"
  | "AI_BRIDGE_FORBIDDEN";

export interface AppError {
  status: number;
  code: AppErrorCode;
  message: string;
  retryable: boolean;
}

const MESSAGES: Record<AppErrorCode, [number, string, boolean]> = {
  AI_NOT_CONNECTED: [409, "ChatGPT 플랜이 연결되어 있지 않습니다. 설정 > AI에서 연결하세요.", false],
  AI_REAUTH_REQUIRED: [401, "ChatGPT에 다시 로그인해야 합니다.", false],
  AI_NO_PLAN_ACCESS: [403, "이 ChatGPT 계정은 앱에서 플랜을 사용할 권한이 없습니다.", false],
  AI_LIMITED: [429, "ChatGPT 플랜 사용 한도에 도달했습니다. 한도가 풀리면 다시 시도합니다.", false],
  AI_UNAVAILABLE: [503, "ChatGPT에 잠시 연결할 수 없습니다. 잠시 후 다시 시도합니다.", true],
  AI_BAD_REQUEST: [400, "요청 형식이 올바르지 않습니다.", false],
  AI_BAD_OUTPUT: [502, "AI 응답 형식이 올바르지 않습니다. 다시 시도하세요.", true],
  AI_BRIDGE_FORBIDDEN: [401, "내부 요청 인증에 실패했습니다.", false],
};

export function appError(code: AppErrorCode, message?: string): AppError {
  const [status, text, retryable] = MESSAGES[code];
  return { status, code, message: message ?? text, retryable };
}

const BY_DEVKIT_CODE: Record<string, AppErrorCode> = {
  subscription_sharing_usage_limit_exceeded: "AI_LIMITED",
  subscription_sharing_user_not_eligible: "AI_NO_PLAN_ACCESS",
  subscription_sharing_v2_user_not_eligible: "AI_NO_PLAN_ACCESS",
  subscription_sharing_v2_client_not_enabled: "AI_NO_PLAN_ACCESS",
  subscription_sharing_route_not_supported: "AI_NO_PLAN_ACCESS",
  subscription_sharing_v2_route_not_supported: "AI_NO_PLAN_ACCESS",
  chatpass_v2_scope_not_authorized: "AI_NO_PLAN_ACCESS",
  subscription_sharing_invalid_user: "AI_REAUTH_REQUIRED",
  subscription_sharing_v2_invalid_user: "AI_REAUTH_REQUIRED",
  chatpass_v2_invalid_authorization_context: "AI_REAUTH_REQUIRED",
  reauth_required: "AI_REAUTH_REQUIRED",
  invalid_grant: "AI_REAUTH_REQUIRED",
  invalid_refresh_token: "AI_REAUTH_REQUIRED",
  token_expired: "AI_REAUTH_REQUIRED",
  refresh_token_expired: "AI_REAUTH_REQUIRED",
  refresh_token_invalidated: "AI_REAUTH_REQUIRED",
  refresh_token_reused: "AI_REAUTH_REQUIRED",
  not_connected: "AI_NOT_CONNECTED",
  disconnected: "AI_NOT_CONNECTED",
  subscription_sharing_usage_unavailable: "AI_UNAVAILABLE",
  subscription_sharing_user_unavailable: "AI_UNAVAILABLE",
  subscription_sharing_v2_user_unavailable: "AI_UNAVAILABLE",
  network_error: "AI_UNAVAILABLE",
  connection_error: "AI_UNAVAILABLE",
  invalid_response: "AI_UNAVAILABLE",
  subscription_sharing_unsupported_capability: "AI_BAD_REQUEST",
  invalid_config: "AI_BAD_REQUEST",
};

/** DevKit 오류(code·status·retryable)를 계약의 앱 오류로. 모르는 코드는 상태값으로 분류하고 원문은 내보내지 않는다. */
export function mapDevkitError(err: unknown): AppError {
  const e = (err ?? {}) as { code?: string; status?: number; retryable?: boolean };
  const code = typeof e.code === "string" ? e.code : "";
  if (BY_DEVKIT_CODE[code]) return appError(BY_DEVKIT_CODE[code]);
  if (code.includes("reauth") || code.includes("refresh")) return appError("AI_REAUTH_REQUIRED");
  if (e.status === 429) return appError("AI_LIMITED");
  if (e.status === 401) return appError("AI_REAUTH_REQUIRED");
  if (e.status === 403) return appError("AI_NO_PLAN_ACCESS");
  if (e.status === 400 || e.status === 404) return appError("AI_BAD_REQUEST");
  return appError("AI_UNAVAILABLE");
}

/** 세션 상태 → 생성 가능 여부. 가능하면 null. */
export function sessionError(session: { status: string; sharing: boolean }): AppError | null {
  if (session.status === "reauth_required") return appError("AI_REAUTH_REQUIRED");
  if (session.status !== "connected") return appError("AI_NOT_CONNECTED");
  if (!session.sharing) return appError("AI_NO_PLAN_ACCESS");
  return null;
}

// ── JSON 출력 ──────────────────────────────────────────────

export type JsonSchema = {
  type?: string | string[];
  properties?: Record<string, JsonSchema>;
  required?: string[];
  additionalProperties?: boolean;
  items?: JsonSchema;
  enum?: unknown[];
  maxItems?: number;
};

/** 모델 응답에서 JSON 객체를 꺼낸다 (```json 울타리·앞뒤 설명 허용). */
export function extractJson(text: string): unknown {
  const fenced = /```(?:json)?\s*([\s\S]*?)```/i.exec(text);
  const body = (fenced ? fenced[1] : text).trim();
  try {
    return JSON.parse(body);
  } catch {
    const start = body.indexOf("{");
    const end = body.lastIndexOf("}");
    if (start >= 0 && end > start) return JSON.parse(body.slice(start, end + 1));
    throw new Error("JSON 없음");
  }
}

const typeOf = (v: unknown): string =>
  v === null ? "null" : Array.isArray(v) ? "array" : Number.isInteger(v) ? "integer" : typeof v;

/** 작은 JSON Schema 부분 집합 검증(type·properties·required·additionalProperties·items·enum·maxItems). 오류 경로 목록. */
export function validate(value: unknown, schema: JsonSchema, path = "$"): string[] {
  const errors: string[] = [];
  if (schema.type) {
    const allowed = Array.isArray(schema.type) ? schema.type : [schema.type];
    const actual = typeOf(value);
    const ok = allowed.some((t) => t === actual || (t === "number" && actual === "integer"));
    if (!ok) return [`${path}: ${allowed.join("|")} 이어야 함`];
  }
  if (schema.enum && !schema.enum.some((x) => JSON.stringify(x) === JSON.stringify(value))) errors.push(`${path}: 허용 값 아님`);
  if (typeOf(value) === "object") {
    const obj = value as Record<string, unknown>;
    for (const key of schema.required ?? []) if (!(key in obj)) errors.push(`${path}.${key}: 필수`);
    for (const [key, v] of Object.entries(obj)) {
      const sub = schema.properties?.[key];
      if (sub) errors.push(...validate(v, sub, `${path}.${key}`));
      else if (schema.additionalProperties === false) errors.push(`${path}.${key}: 허용되지 않은 키`);
    }
  }
  if (Array.isArray(value)) {
    if (schema.maxItems !== undefined && value.length > schema.maxItems) errors.push(`${path}: 항목이 너무 많음`);
    if (schema.items) value.forEach((v, i) => errors.push(...validate(v, schema.items!, `${path}[${i}]`)));
  }
  return errors;
}

export function schemaInstructions(base: string, schema: JsonSchema): string {
  return `${base}\n\n반드시 아래 JSON Schema에 맞는 JSON 객체 하나만 출력하세요. 설명·코드 울타리 없이 JSON만.\n${JSON.stringify(schema)}`;
}
