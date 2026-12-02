import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { runInNewContext } from "node:vm";
import * as React from "react";
import * as jsx from "react/jsx-runtime";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

let session;
const source = await readFile(new URL("../src/components/auth/account-panel.tsx", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
}}).outputText;
const exports = {};
runInNewContext(compiled, {exports, require(name) {
  if (name === "react/jsx-runtime") return jsx;
  if (name === "next/link") return {default: ({href, children, ...props}) =>
    React.createElement("a", {...props, href}, children)};
  if (name === "@/components/auth/session-provider") return {useSession: () => session};
  if (name === "@/components/auth/account-phone-editor") return {
    AccountPhoneEditor: () => React.createElement("input", {"aria-label": "SĐT đang chỉnh sửa"}),
  };
  throw new Error("Unexpected dependency: " + name);
}});

function render(account, loading) {
  session = {account, loading, error: "", refresh: async () => account};
  return renderToStaticMarkup(React.createElement(exports.AccountPanel));
}

test("phone editor remains rendered during background refresh with a known account", () => {
  const account = {user_id: "1", email: "fixture@example.test", full_name: "Fixture",
    phone: null, user_role: "USER", user_status: "ACTIVE", owned_shop: null};
  for (const loading of [false, true, false]) {
    const html = render(account, loading);
    assert.match(html, /SĐT đang chỉnh sửa/);
    assert.match(html, /Xin chào/);
    assert.doesNotMatch(html, /Đang tải thông tin tài khoản/);
  }
});

test("initial loading and missing session never render the editable profile", () => {
  assert.match(render(null, true), /Đang tải thông tin tài khoản/);
  assert.doesNotMatch(render(null, true), /SĐT đang chỉnh sửa/);
  assert.match(render(null, false), /Vui lòng đăng nhập/);
  assert.doesNotMatch(render(null, false), /SĐT đang chỉnh sửa/);
});
