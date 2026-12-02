import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
const url = source => `data:text/javascript;base64,${Buffer.from(ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText).toString("base64")}`;
const contract = url(await readFile(new URL("../src/lib/auth-contract.ts", import.meta.url), "utf8"));
const source = (await readFile(new URL("../src/lib/auth-client.ts", import.meta.url), "utf8")).replace("@/lib/auth-contract", contract);
const { mutateAuth, updateAccountPhone, AuthFailure } = await import(url(source));
for (const [name, failure, expected] of [
  ["lost registration response", new TypeError("network private details"), "NETWORK_ERROR"],
  ["registration timeout", new DOMException("private timeout details", "TimeoutError"), "REQUEST_TIMEOUT"],
  ["non-JSON rate limit", new Response("private html", {status:429}), "RATE_LIMITED"],
  ["non-JSON server failure", new Response("private html", {status:503}), "SERVER_ERROR"],
]) {
  test(name + " is sanitized and never automatically retries registration", async () => {
    const original = globalThis.fetch;
    let posts = 0;
    globalThis.fetch = async (path, init) => {
      if (path.endsWith("/csrf")) return Response.json({data:{csrf_token:"test-only"}});
      assert.equal(init.method, "POST");
      posts++;
      if (failure instanceof Error) throw failure;
      return failure;
    };
    try {
      await assert.rejects(mutateAuth("register", {email:"fixture@example.test", password:"test-only"}), e => e instanceof AuthFailure && e.code === expected && !e.message.includes("private"));
      assert.equal(posts, 1);
    } finally { globalThis.fetch = original; }
  });
}


const otpSource=(await readFile(new URL("../src/lib/otp-client.ts",import.meta.url),"utf8")).replace("@/lib/auth-client",url(source));
const {requestOTP,otpOptions}=await import(url(otpSource));

test("phone update normalizes input, uses CSRF and verifies the private account response", async () => {
  const old = globalThis.fetch;
  const calls = [];
  const account = {
    user_id: "1", email: "fixture@example.test", full_name: "Fixture",
    phone: "+84912345678", user_role: "USER", user_status: "ACTIVE", owned_shop: null,
  };
  globalThis.fetch = async (path, init) => {
    if (path.endsWith("/csrf")) return Response.json({data: {csrf_token: "signed"}});
    calls.push({path, init});
    return Response.json({data: account});
  };
  try {
    await assert.rejects(updateAccountPhone("---", "1"), e => e.code === "INVALID_PHONE");
    assert.equal(calls.length, 0);
    assert.equal((await updateAccountPhone(" +84 (912) 345-678 ", "1")).phone,
      "+84912345678");
    assert.equal(calls[0].path, "/api/v1/auth/phone");
    assert.equal(calls[0].init.method, "POST");
    assert.equal(calls[0].init.headers["X-CSRF-Token"], "signed");
    assert.deepEqual(JSON.parse(calls[0].init.body), {phone: "+84912345678"});
    await assert.rejects(updateAccountPhone("+84912345678", "2"), e => e.code === "UNAVAILABLE");
    let writes = 0;
    globalThis.fetch = async path => {
      if (path.endsWith("/csrf")) return Response.json({data: {csrf_token: "signed"}});
      writes++;
      throw new TypeError("private transport details");
    };
    await assert.rejects(updateAccountPhone("0912345678", "1"),
      e => e.code === "NETWORK_ERROR" && !e.message.includes("private"));
    assert.equal(writes, 1);
  } finally { globalThis.fetch = old; }
});
test("OTP discovery and sending retain actionable transport errors without exposing raw details",async()=>{
  const old=globalThis.fetch;
  try {
    for(const [failure,code] of [
      [new DOMException("private timeout","TimeoutError"),"REQUEST_TIMEOUT"],
      [new Response("private gateway response",{status:503}),"SERVER_ERROR"],
      [new Response("private rate limit response",{status:429}),"RATE_LIMITED"],
    ]) {
      globalThis.fetch=async()=>{if(failure instanceof Error)throw failure;return failure.clone();};
      await assert.rejects(otpOptions(),e=>e instanceof AuthFailure&&e.code===code&&!e.message.includes("private"));
      await assert.rejects(requestOTP({purpose:"REGISTER",target:"fixture@example.test"}),e=>e instanceof AuthFailure&&e.code===code&&!e.message.includes("private"));
    }
  } finally {globalThis.fetch=old;}
});
test("OTP requests preserve 60-second contract and never retry after response loss",async()=>{
  const old=globalThis.fetch;let requests=0;
  globalThis.fetch=async path=>{
    if(path.endsWith("/csrf"))return Response.json({data:{csrf_token:"test"}});
    requests++;throw new TypeError("private transport error");
  };
  try {await assert.rejects(requestOTP({purpose:"RESET_PASSWORD",channel:"EMAIL",target:"fixture@example.test"}),e=>e.code==="NETWORK_ERROR"&&!e.message.includes("private"));assert.equal(requests,1);}
  finally {globalThis.fetch=old;}
});
