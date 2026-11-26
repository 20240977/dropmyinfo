// chatgpt-bridge HTTP 서버 (계약: docs/contracts/chatgpt-bridge-internal.md, 구현설계서 12.1)
// - 내부 API: backend 망 8300, X-DMI-Internal-Token 필수
// - 로그인 콜백: DevKit이 컨테이너 안 127.0.0.1:17832에서 듣는다. 0.0.0.0:17833 → 127.0.0.1:17832 TCP 중계로
//   호스트의 127.0.0.1:17832를 잇는다(Host 헤더는 그대로 127.0.0.1:17832)
// - 토큰·인증 URL·요청 본문은 로그에 남기지 않는다
import { createCipheriv, createDecipheriv, createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { readFileSync, writeFileSync, renameSync, existsSync, mkdirSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { createServer as createTcpServer, connect } from "node:net";
import { join } from "node:path";
import { createChatGPT, type ChatGPTClient, type SessionState } from "/devkit/packages/local/dist/index.js";
import { appError, extractJson, mapDevkitError, schemaInstructions, sessionError, validate, type AppError, type JsonSchema } from "./core.js";

const PORT = Number(process.env.DMI_BRIDGE_PORT ?? 8300);
const CALLBACK_PORT = 17832;
const RELAY_PORT = 17833;
const AUTH_DIR = process.env.DMI_BRIDGE_AUTH_DIR ?? "/data/auth/siwc";
const KEY_FILE = process.env.DMI_BRIDGE_KEY_FILE ?? "/run/dmi/bridge.key";
const TOKEN_FILE = process.env.DMI_INTERNAL_TOKEN_FILE ?? "/run/dmi/app-secret.key";
const SETTINGS_FILE = join(AUTH_DIR, "..", "bridge-settings.json");
const MAX_BODY = 512 * 1024;

const readSecret = (path: string): Buffer => (existsSync(path) ? readFileSync(path) : Buffer.alloc(0));
const internalToken = readSecret(TOKEN_FILE).toString("utf8").trim();
// 설치 시 만든 무작위 키 파일(auth/ 안의 토큰과 따로 마운트)에서 AES-256 키를 만든다
const keyMaterial = readSecret(KEY_FILE);
const key = keyMaterial.length ? createHash("sha256").update(keyMaterial).digest() : null;

mkdirSync(AUTH_DIR, { recursive: true });

const chatgpt: ChatGPTClient = createChatGPT({
  appName: "DropMyInfo",
  appId: "dropmyinfo",
  redirectPort: CALLBACK_PORT,
  storageDir: AUTH_DIR,
  sendHostId: true,
  credentialEncryption: {
    id: "dropmyinfo-bridge-aesgcm-v1",
    isAvailable: () => key !== null,
    encrypt(plaintext: string) {
      const iv = randomBytes(12);
      const c = createCipheriv("aes-256-gcm", key!, iv);
      const body = Buffer.concat([c.update(plaintext, "utf8"), c.final()]);
      return new Uint8Array(Buffer.concat([iv, c.getAuthTag(), body]));
    },
    decrypt(data: Uint8Array) {
      const buf = Buffer.from(data);
      const d = createDecipheriv("aes-256-gcm", key!, buf.subarray(0, 12));
      d.setAuthTag(buf.subarray(12, 28));
      return Buffer.concat([d.update(buf.subarray(28)), d.final()]).toString("utf8");
    },
  },
  openBrowser: (url: string) => pendingUrl?.resolve(url),
});

// ── 설정(선택한 모델) ───────────────────────────────────────
function loadSelected(): string | null {
  try {
    return (JSON.parse(readFileSync(SETTINGS_FILE, "utf8")) as { selected?: string }).selected ?? null;
  } catch {
    return null;
  }
}
function saveSelected(slug: string): void {
  const tmp = `${SETTINGS_FILE}.tmp`;
  writeFileSync(tmp, JSON.stringify({ selected: slug }), { mode: 0o600 });
  renameSync(tmp, SETTINGS_FILE);
}

// ── 로그인 진행 상태 ─────────────────────────────────────────
let pendingUrl: { resolve: (url: string) => void } | null = null;
let signInRunning: Promise<SessionState> | null = null;
let lastAuthorizeUrl: string | null = null;

async function startSignIn(): Promise<string> {
  if (signInRunning && lastAuthorizeUrl) return lastAuthorizeUrl;
  const urlReady = new Promise<string>((resolve, reject) => {
    pendingUrl = { resolve };
    setTimeout(() => reject(new Error("authorize url timeout")), 15_000);
  });
  signInRunning = chatgpt.signIn();
  signInRunning
    .catch(() => undefined)
    .finally(() => {
      signInRunning = null;
      lastAuthorizeUrl = null;
      pendingUrl = null;
    });
  lastAuthorizeUrl = await Promise.race([
    urlReady,
    signInRunning.then(() => {
      throw new Error("sign-in finished without browser");
    }),
  ]);
  return lastAuthorizeUrl;
}

// ── HTTP 도우미 ─────────────────────────────────────────────
function send(res: ServerResponse, status: number, body?: unknown): void {
  if (body === undefined) {
    res.writeHead(status).end();
    return;
  }
  const data = JSON.stringify(body);
  res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }).end(data);
}
const fail = (res: ServerResponse, e: AppError) => send(res, e.status, { code: e.code, message: e.message, retryable: e.retryable });

async function readJson(req: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    size += (chunk as Buffer).length;
    if (size > MAX_BODY) throw appError("AI_BAD_REQUEST", "요청이 너무 큽니다.");
    chunks.push(chunk as Buffer);
  }
  if (!size) return {};
  try {
    const v = JSON.parse(Buffer.concat(chunks).toString("utf8")) as unknown;
    if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>;
  } catch {
    /* 아래에서 오류 */
  }
  throw appError("AI_BAD_REQUEST", "JSON 본문이 필요합니다.");
}

function authorized(req: IncomingMessage): boolean {
  const given = Buffer.from(String(req.headers["x-dmi-internal-token"] ?? ""));
  const expected = Buffer.from(internalToken);
  return expected.length > 0 && given.length === expected.length && timingSafeEqual(given, expected);
}

const isAppError = (e: unknown): e is AppError => typeof e === "object" && e !== null && "code" in e && "status" in e && "retryable" in e && String((e as AppError).code).startsWith("AI_");

async function readySession(): Promise<SessionState> {
  const session = await chatgpt.getSession();
  const err = sessionError(session);
  if (err) throw err;
  return session;
}

async function pickModel(requested: unknown): Promise<string> {
  const models = await chatgpt.listModels();
  if (typeof requested === "string" && requested) {
    if (!models.some((m) => m.slug === requested)) throw appError("AI_BAD_REQUEST", "선택할 수 없는 모델입니다.");
    return requested;
  }
  const selected = loadSelected();
  if (selected && models.some((m) => m.slug === selected)) return selected;
  if (!models.length) throw appError("AI_UNAVAILABLE", "사용할 수 있는 모델이 없습니다.");
  return models[0].slug;
}

function textField(body: Record<string, unknown>, key: string, required: boolean): string {
  const v = body[key];
  if (v === undefined || v === null) {
    if (required) throw appError("AI_BAD_REQUEST", `${key}가 필요합니다.`);
    return "";
  }
  if (typeof v !== "string" || v.length > 200_000) throw appError("AI_BAD_REQUEST", `${key} 형식이 올바르지 않습니다.`);
  return v;
}

// ── 라우트 ──────────────────────────────────────────────────
async function route(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const path = (req.url ?? "/").split("?")[0];
  if (path === "/health") return send(res, 200, { status: "ok", encryption: key !== null });
  if (!path.startsWith("/internal/")) return send(res, 404, { code: "NOT_FOUND", message: "없는 경로", retryable: false });
  if (!authorized(req)) return fail(res, appError("AI_BRIDGE_FORBIDDEN"));

  if (req.method === "GET" && path === "/internal/status") {
    const s = await chatgpt.getSession();
    return send(res, 200, { status: s.status, sharing: s.sharing, account_label: s.profileLabel ?? null, model: loadSelected() });
  }
  if (req.method === "POST" && path === "/internal/connect") {
    if (!key) return fail(res, appError("AI_UNAVAILABLE", "브리지 암호화 키가 없습니다. 설치를 다시 확인하세요."));
    return send(res, 200, { authorize_url: await startSignIn() });
  }
  if (req.method === "DELETE" && path === "/internal/connection") {
    chatgpt.cancelSignIn();
    await chatgpt.disconnect();
    return send(res, 204);
  }
  if (req.method === "GET" && path === "/internal/models") {
    await readySession();
    const models = await chatgpt.listModels();
    return send(res, 200, { models: models.map((m) => ({ slug: m.slug, display_name: m.displayName })), selected: loadSelected() });
  }
  if (req.method === "PUT" && path === "/internal/model") {
    const body = await readJson(req);
    await readySession();
    const slug = textField(body, "slug", true);
    const models = await chatgpt.listModels();
    if (!models.some((m) => m.slug === slug)) throw appError("AI_BAD_REQUEST", "선택할 수 없는 모델입니다.");
    saveSelected(slug);
    return send(res, 200, { selected: slug });
  }
  if (req.method === "POST" && (path === "/internal/generate" || path === "/internal/stream")) {
    const body = await readJson(req);
    const input = textField(body, "input", true);
    const instructions = textField(body, "instructions", false);
    if (!input.trim()) throw appError("AI_BAD_REQUEST", "input이 비어 있습니다.");
    await readySession();
    const model = await pickModel(body.model);
    if (path === "/internal/generate") {
      const schema = (body.json_schema && typeof body.json_schema === "object" ? body.json_schema : null) as JsonSchema | null;
      const result = await chatgpt.streamResponse({ model, input, instructions: schema ? schemaInstructions(instructions, schema) : instructions || undefined });
      let json: unknown = null;
      if (schema) {
        try {
          json = extractJson(result.text);
        } catch {
          throw appError("AI_BAD_OUTPUT");
        }
        if (validate(json, schema).length) throw appError("AI_BAD_OUTPUT");
      }
      return send(res, 200, { text: result.text, json, model });
    }
    // 스트리밍: 열기 전 오류는 위에서 HTTP 오류로, 열린 뒤 오류는 error 이벤트로
    res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", connection: "keep-alive" });
    const event = (name: string, data: unknown) => res.write(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`);
    const abort = new AbortController();
    req.on("close", () => abort.abort());
    try {
      const result = await chatgpt.streamResponse({ model, input, instructions: instructions || undefined, signal: abort.signal, onDelta: (d) => event("delta", { text: d }) });
      event("done", { text: result.text, model });
    } catch (e) {
      const err = isAppError(e) ? e : mapDevkitError(e);
      event("error", { code: err.code, message: err.message, retryable: err.retryable });
    }
    res.end();
    return;
  }
  return send(res, 404, { code: "NOT_FOUND", message: "없는 경로", retryable: false });
}

const server = createServer((req, res) => {
  const started = Date.now();
  route(req, res)
    .catch((e: unknown) => {
      const err = isAppError(e) ? e : mapDevkitError(e);
      if (!res.headersSent) fail(res, err);
      else res.end();
    })
    .finally(() => {
      // 경로·상태·시간만 남긴다 (질의 문자열·본문·토큰은 남기지 않는다)
      console.log(JSON.stringify({ msg: "request", method: req.method, path: (req.url ?? "").split("?")[0], status: res.statusCode, ms: Date.now() - started }));
    });
});
server.listen(PORT, "0.0.0.0", () => console.log(JSON.stringify({ msg: "bridge ready", port: PORT, encryption: key !== null, internal_auth: internalToken.length > 0 })));

// 로그인 콜백 중계: 0.0.0.0:17833 → 127.0.0.1:17832 (DevKit 리스너가 떠 있을 때만 연결된다)
createTcpServer((socket) => {
  const upstream = connect(CALLBACK_PORT, "127.0.0.1");
  socket.pipe(upstream).pipe(socket);
  const close = () => {
    socket.destroy();
    upstream.destroy();
  };
  socket.on("error", close);
  upstream.on("error", close);
}).listen(RELAY_PORT, "0.0.0.0");
