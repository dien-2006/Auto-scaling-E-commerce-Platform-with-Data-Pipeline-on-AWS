import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
async function load(name) {
  const { outputText } = ts.transpileModule(
    await readFile(new URL(`../src/lib/${name}.ts`, import.meta.url), "utf8"),
    {
      compilerOptions: {
        module: ts.ModuleKind.ESNext,
        target: ts.ScriptTarget.ES2022,
      },
    },
  );
  return import(
    `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`
  );
}
const { proxyShopping, proxyAuth } = await load("auth-proxy");
const {
  quoteCoupon, couponConditions, couponPreviewKey, canApplyCoupon,
  createReview, myReview, productReviews,
} =
  await load("shopping-client");
test("shopping proxy confines routes, query and methods; public reviews omit private cookies", async () => {
  const previous = globalThis.fetch,
    api = process.env.INTERNAL_API_URL,
    origin = process.env.MARKETPLACE_PUBLIC_ORIGIN;
  const calls = [];
  process.env.INTERNAL_API_URL = "http://backend:8000";
  process.env.MARKETPLACE_PUBLIC_ORIGIN = "http://localhost";
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return Response.json({ items: [] });
  };
  try {
    const req = (method = "GET", query = "", headers = {}) =>
      new Request("http://localhost/api/test" + query, { method, headers });
    assert.equal(
      (await proxyShopping(req(), "review", "../auth/me")).status,
      404,
    );
    assert.equal(
      (await proxyShopping(req("DELETE"), "review", "1")).status,
      405,
    );
    assert.equal((await proxyShopping(req("POST"), "review", "1")).status, 403);
    assert.equal(
      (await proxyShopping(req("POST", "?role=ADMIN"), "coupon")).status,
      400,
    );
    assert.equal(
      (await proxyShopping(req("GET", "?page=1&page=2"), "public-reviews", "1"))
        .status,
      400,
    );
    assert.equal(
      (await proxyShopping(req("GET", "?page_size=51"), "public-reviews", "1"))
        .status,
      400,
    );
    assert.equal(calls.length, 0);
    assert.equal(
      (
        await proxyShopping(
          req("GET", "?page=2", {
            Cookie: "marketplace_access=private",
            Authorization: "private",
          }),
          "public-reviews",
          "9007199254740993",
        )
      ).status,
      200,
    );
    assert.equal(
      calls[0].url,
      "http://backend:8000/api/v1/products/9007199254740993/reviews?page=2",
    );
    assert.equal(calls[0].init.headers.has("Cookie"), false);
    assert.equal(calls[0].init.headers.has("Authorization"), false);
  } finally {
    globalThis.fetch = previous;
    if (api === undefined) delete process.env.INTERNAL_API_URL;
    else process.env.INTERNAL_API_URL = api;
    if (origin === undefined) delete process.env.MARKETPLACE_PUBLIC_ORIGIN;
    else process.env.MARKETPLACE_PUBLIC_ORIGIN = origin;
  }
});
test("review mutation uses CSRF and never retries after a lost response", async () => {
  const old = globalThis.fetch;
  let writes = 0;
  globalThis.fetch = async (path, init) => {
    if (path.endsWith("/csrf"))
      return Response.json({ data: { csrf_token: "signed" } });
    writes++;
    assert.equal(init.headers["X-CSRF-Token"], "signed");
    throw new Error("lost after commit");
  };
  try {
    await assert.rejects(createReview("1", 5, "Good"));
    assert.equal(writes, 1);
    await assert.rejects(createReview("1", 6, "bad"));
    assert.equal(writes, 1);
    globalThis.fetch = async () =>
      Response.json({
        data: {
          review_id: "9007199254740993",
          rating: 5,
          comment: "Good",
          created_at: "2026-11-15T00:00:00Z",
        },
      });
    assert.equal((await myReview("1")).review_id, "9007199254740993");
    globalThis.fetch = async () => Response.json({ data: null });
    assert.equal(await myReview("1"), null);
  } finally {
    globalThis.fetch = old;
  }
});
test("coupon errors and invalid review responses remain visible", async () => {
  const old = globalThis.fetch;
  try {
    globalThis.fetch = async (path) =>
      path.endsWith("/csrf")
        ? Response.json({ data: { csrf_token: "signed" } })
        : Response.json(
            { error: { code: "COUPON_CUSTOMER_LIMIT" } },
            { status: 409 },
          );
    await assert.rejects(quoteCoupon("CODE"), /hết lượt/);
    globalThis.fetch = async () =>
      Response.json({
        items: [{ rating: 9 }],
        total: 1,
        page: 1,
        page_size: 10,
        average_rating: "9",
      });
    await assert.rejects(productReviews("1", 1));
  } finally {
    globalThis.fetch = old;
  }
});

test("coupon preview keeps minimum, shop scope and missing amount without applying a coupon", async () => {
  const previous = globalThis.fetch;
  const calls = [];
  const data = {
    code: "SHOP15", shop_id: "9007199254740993", discount_percent: "10.00",
    min_order_amount: "150000.00", eligible_subtotal: "120000.00",
    amount_missing: "30000.00", can_apply: false, expires_at: "2027-01-01T00:00:00Z",
  };
  globalThis.fetch = async (path, init) => {
    if (path.endsWith("/csrf")) return Response.json({data: {csrf_token: "signed"}});
    calls.push({path, init});
    return Response.json(data);
  };
  try {
    const result = await couponConditions("SHOP15", undefined, ["1"]);
    assert.equal(result.min_order_amount, "150000.00");
    assert.equal(result.shop_id, "9007199254740993");
    assert.equal(result.amount_missing, "30000.00");
    assert.equal(calls.length, 1);
    assert.equal(calls[0].path, "/api/v1/coupons/conditions");
    assert.equal(calls[0].init.headers["X-CSRF-Token"], "signed");
    assert.deepEqual(JSON.parse(calls[0].init.body), {code: "SHOP15", selected_product_ids: ["1"]});
    for (const invalid of [
      {...data, amount_missing: "1.00"}, {...data, can_apply: true},
      {...data, code: "OTHER"}, {...data, min_order_amount: "NaN"},
    ]) {
      globalThis.fetch = async (path) => path.endsWith("/csrf")
        ? Response.json({data: {csrf_token: "signed"}}) : Response.json(invalid);
      await assert.rejects(couponConditions("SHOP15"), /điều kiện/);
    }
  } finally {
    globalThis.fetch = previous;
  }
});

test("coupon conditions proxy requires POST, origin and CSRF before forwarding", async () => {
  const previous = globalThis.fetch;
  const api = process.env.INTERNAL_API_URL, origin = process.env.MARKETPLACE_PUBLIC_ORIGIN;
  process.env.INTERNAL_API_URL = "http://backend:8000";
  process.env.MARKETPLACE_PUBLIC_ORIGIN = "http://localhost";
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({url: String(url), init});
    return Response.json({code: "CODE"});
  };
  try {
    const url = "http://localhost/api/v1/coupons/conditions";
    assert.equal((await proxyShopping(new Request(url), "coupon-conditions")).status, 405);
    assert.equal((await proxyShopping(new Request(url, {method: "POST"}),
      "coupon-conditions")).status, 403);
    assert.equal(calls.length, 0);
    const response = await proxyShopping(new Request(url, {
      method: "POST", headers: {Origin: "http://localhost", "Content-Type": "application/json",
        "X-CSRF-Token": "signed"}, body: JSON.stringify({code: "CODE"}),
    }), "coupon-conditions");
    assert.equal(response.status, 200);
    assert.equal(calls[0].url, "http://backend:8000/api/v1/coupons/conditions");
  } finally {
    globalThis.fetch = previous;
    if (api === undefined) delete process.env.INTERNAL_API_URL;
    else process.env.INTERNAL_API_URL = api;
    if (origin === undefined) delete process.env.MARKETPLACE_PUBLIC_ORIGIN;
    else process.env.MARKETPLACE_PUBLIC_ORIGIN = origin;
  }
});

test("apply stays disabled while checking, on refusal, and after code/cart/selection changes", () => {
  const key = couponPreviewKey("CODE", undefined, ["1"], "cart-v1");
  assert.equal(canApplyCoupon(null, key), false);
  assert.equal(canApplyCoupon({key, canApply: false, expiresAt: "2099-01-01T00:00:00Z"}, key), false);
  const approved = {key, canApply: true, expiresAt: "2099-01-01T00:00:00Z"};
  assert.equal(canApplyCoupon(approved, key), true);
  for (const next of [
    couponPreviewKey("OTHER", undefined, ["1"], "cart-v1"),
    couponPreviewKey("CODE", undefined, ["2"], "cart-v1"),
    couponPreviewKey("CODE", undefined, ["1"], "cart-v2"),
    couponPreviewKey("CODE", {product_id: "1", quantity: 2, expected_unit_price: "10.00"}),
  ]) {
    assert.equal(canApplyCoupon(approved, next), false);
  }
});

test("coupon expires at its deadline even without changing the cart or preview key", () => {
  const key = couponPreviewKey("CODE");
  const expiresAt = "2026-12-01T00:00:00Z";
  const result = {key, canApply: true, expiresAt};
  const deadline = Date.parse(expiresAt);
  assert.equal(canApplyCoupon(result, key, deadline - 1), true);
  assert.equal(canApplyCoupon(result, key, deadline), false);
  assert.equal(canApplyCoupon(result, key, deadline + 1), false);
  assert.equal(canApplyCoupon({...result, expiresAt: "invalid"}, key, deadline), false);
});

test("phone proxy accepts only protected POST to the fixed self-service endpoint", async () => {
  const previous = globalThis.fetch;
  const api = process.env.INTERNAL_API_URL, origin = process.env.MARKETPLACE_PUBLIC_ORIGIN;
  process.env.INTERNAL_API_URL = "http://backend:8000";
  process.env.MARKETPLACE_PUBLIC_ORIGIN = "http://localhost";
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({url: String(url), init});
    return Response.json({data: {}});
  };
  try {
    const url = "http://localhost/api/v1/auth/phone";
    assert.equal((await proxyAuth(new Request(url), "phone")).status, 405);
    assert.equal((await proxyAuth(new Request(url, {method: "POST"}), "phone")).status, 403);
    assert.equal(calls.length, 0);
    const response = await proxyAuth(new Request(url, {method: "POST", headers: {
      Origin: "http://localhost", "Content-Type": "application/json", "X-CSRF-Token": "signed",
    }, body: JSON.stringify({phone: "0912345678"})}), "phone");
    assert.equal(response.status, 200);
    assert.equal(calls[0].url, "http://backend:8000/api/v1/auth/phone");
  } finally {
    globalThis.fetch = previous;
    if (api === undefined) delete process.env.INTERNAL_API_URL;
    else process.env.INTERNAL_API_URL = api;
    if (origin === undefined) delete process.env.MARKETPLACE_PUBLIC_ORIGIN;
    else process.env.MARKETPLACE_PUBLIC_ORIGIN = origin;
  }
});
