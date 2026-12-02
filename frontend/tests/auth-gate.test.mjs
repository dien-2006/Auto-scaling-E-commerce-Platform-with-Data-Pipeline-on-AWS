import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { runInNewContext } from "node:vm";
import * as React from "react";
import * as jsx from "react/jsx-runtime";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

const source = await readFile(new URL("../src/components/auth/auth-gate.tsx", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
} }).outputText;
const exports = {};
runInNewContext(compiled, { exports, require(name) {
  if (name === "react") return React;
  if (name === "react/jsx-runtime") return jsx;
  if (name === "@/lib/otp-client") return { otpOptions() { throw new Error("OTP discovery is unavailable"); } };
  if (name === "@/components/auth/auth-form") return { AuthForm(props) {
    return React.createElement("form", { "data-mode": props.mode, "data-return-to": props.returnTo,
      "data-registered": String(Boolean(props.registered)) });
  } };
  if (name === "@/components/auth/otp-form") return { OTPForm() { return React.createElement("div", null, "OTP form"); } };
  throw new Error("Unexpected dependency: " + name);
} });

test("password login renders immediately without OTP discovery and preserves return/success props", () => {
  const html = renderToStaticMarkup(React.createElement(exports.AuthGate, {
    mode: "login", returnTo: "/tai-khoan", registered: true,
  }));
  assert.match(html, /data-mode="login"/);
  assert.match(html, /data-return-to="\/tai-khoan"/);
  assert.match(html, /data-registered="true"/);
  assert.doesNotMatch(html, /Đang kiểm tra/);
});

test("registration and password reset remain gated until OTP policy is known", () => {
  for (const mode of ["register", "reset"]) {
    const html = renderToStaticMarkup(React.createElement(exports.AuthGate, { mode }));
    assert.match(html, /Đang kiểm tra dịch vụ xác thực/);
    assert.doesNotMatch(html, /<form|OTP form/);
  }
});
