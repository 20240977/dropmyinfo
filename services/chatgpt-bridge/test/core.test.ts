import { strict as assert } from "node:assert";
import { test } from "node:test";
import { appError, extractJson, mapDevkitError, sessionError, validate } from "../src/core.js";

test("DevKit 오류 코드를 계약의 앱 코드로 바꾼다", () => {
  assert.equal(mapDevkitError({ code: "subscription_sharing_usage_limit_exceeded", status: 429 }).code, "AI_LIMITED");
  assert.equal(mapDevkitError({ code: "subscription_sharing_user_not_eligible" }).code, "AI_NO_PLAN_ACCESS");
  assert.equal(mapDevkitError({ code: "subscription_sharing_v2_client_not_enabled" }).code, "AI_NO_PLAN_ACCESS");
  assert.equal(mapDevkitError({ code: "refresh_token_reused" }).code, "AI_REAUTH_REQUIRED");
  assert.equal(mapDevkitError({ code: "network_error" }).code, "AI_UNAVAILABLE");
  assert.equal(mapDevkitError({ code: "something_new", status: 429 }).code, "AI_LIMITED");
  assert.equal(mapDevkitError(new Error("boom")).code, "AI_UNAVAILABLE");
  const limited = appError("AI_LIMITED");
  assert.deepEqual([limited.status, limited.retryable], [429, false]);
  assert.equal(appError("AI_UNAVAILABLE").retryable, true);
});

test("세션 상태로 생성 가능 여부를 판단한다", () => {
  assert.equal(sessionError({ status: "disconnected", sharing: false })?.code, "AI_NOT_CONNECTED");
  assert.equal(sessionError({ status: "reauth_required", sharing: false })?.code, "AI_REAUTH_REQUIRED");
  assert.equal(sessionError({ status: "connected", sharing: false })?.code, "AI_NO_PLAN_ACCESS");
  assert.equal(sessionError({ status: "connected", sharing: true }), null);
});

test("응답에서 JSON을 꺼내고 스키마로 검증한다", () => {
  assert.deepEqual(extractJson('```json\n{"title":"가"}\n```'), { title: "가" });
  assert.deepEqual(extractJson('결과입니다: {"a": 1} 끝'), { a: 1 });
  assert.throws(() => extractJson("JSON 아님"));
  const schema = {
    type: "object",
    properties: { title: { type: "string" }, tags: { type: "array", items: { type: "string" }, maxItems: 2 } },
    required: ["title"],
    additionalProperties: false,
  };
  assert.deepEqual(validate({ title: "가", tags: ["a"] }, schema), []);
  assert.ok(validate({ tags: ["a"] }, schema).some((e) => e.includes("필수")));
  assert.ok(validate({ title: "가", extra: 1 }, schema).some((e) => e.includes("허용되지 않은 키")));
  assert.ok(validate({ title: "가", tags: ["a", "b", "c"] }, schema).some((e) => e.includes("너무 많음")));
  assert.ok(validate({ title: 3 }, schema).length > 0);
});
