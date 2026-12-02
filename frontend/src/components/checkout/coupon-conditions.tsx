"use client";

import { useEffect, useState } from "react";
import { formatVnd } from "@/lib/categories";
import {
  couponConditions,
  type CouponConditions,
  type CouponDirectItem,
  type CouponEligibility,
} from "@/lib/shopping-client";

export function CouponConditionsInfo({ previewKey: key, shops, onEligibilityChange }: {
  previewKey: string;
  shops: { shop_id: string; shop_name: string }[];
  onEligibilityChange: (value: CouponEligibility) => void;
}) {
  const trimmed = (JSON.parse(key) as {code: string}).code;
  const [result, setResult] = useState<{
    key: string; data?: CouponConditions; error?: string;
  } | null>(null);

  useEffect(() => {
    const input = JSON.parse(key) as {
      code: string; direct_item?: CouponDirectItem; selected_product_ids?: string[];
    };
    if (!input.code || input.code.length > 50) return;
    const controller = new AbortController();
    // Debounce typing; changing code/cart cancels the previous preview.
    const timer = setTimeout(() => {
      void couponConditions(input.code, input.direct_item, input.selected_product_ids,
        controller.signal).then(data => {
          if (!controller.signal.aborted) {
            setResult({ key, data });
            onEligibilityChange({key, canApply: data.can_apply, expiresAt: data.expires_at});
          }
        }).catch((error: unknown) => {
          if (!controller.signal.aborted) {
            setResult({ key,
              error: error instanceof Error ? error.message : "Chưa đọc được điều kiện mã." });
            onEligibilityChange({key, canApply: false, expiresAt: ""});
          }
        });
    }, 400);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [key, onEligibilityChange]);

  useEffect(() => {
    if (result?.key !== key || !result.data) return;
    const expiresAt = result.data.expires_at;
    let timer: ReturnType<typeof setTimeout>;
    function checkExpiry() {
      const remaining = Date.parse(expiresAt) - Date.now();
      if (remaining > 0) {
        // Browser timers overflow for dates more than about 24 days away.
        timer = setTimeout(checkExpiry, Math.min(remaining, 2147483647));
        return;
      }
      setResult({key, error: "Mã đã hết hạn. Vui lòng chọn mã khác."});
      onEligibilityChange({key, canApply: false, expiresAt});
    }
    timer = setTimeout(checkExpiry, Math.max(0,
      Math.min(Date.parse(expiresAt) - Date.now(), 2147483647)));
    return () => clearTimeout(timer);
  }, [key, result, onEligibilityChange]);

  if (!trimmed || trimmed.length > 50) return null;
  const current = result?.key === key ? result : null;
  if (!current) return <p role="status">Đang kiểm tra điều kiện mã — chưa thể áp dụng.</p>;
  if (!current.data) return <div className="coupon-conditions" role="status">
    <strong className="coupon-status coupon-status-unavailable">Chưa thể áp dụng mã</strong>
    <p>{current.error}</p>
  </div>;
  const data = current.data;
  const shop = shops.find(s => s.shop_id === data.shop_id);
  return <div className="coupon-conditions" role="status" aria-live="polite">
    <strong className={`coupon-status ${data.can_apply ? "coupon-status-eligible" : "coupon-status-unavailable"}`}>
      {data.can_apply ? "Đủ điều kiện áp dụng" : "Chưa đủ điều kiện áp dụng"}
    </strong>
    <p><strong>Điều kiện mã {data.code}</strong>: giảm {Number(data.discount_percent)}%.</p>
    <p>Giá trị tiền hàng tối thiểu: <strong>{formatVnd(data.min_order_amount)}</strong>.</p>
    <p>{data.shop_id === null ? "Tính trên tiền hàng đã chọn của tất cả shop."
      : `Chỉ tính tiền hàng của ${shop?.shop_name || `shop #${data.shop_id}`}.`}
      {" "}Không tính phí vận chuyển.</p>
    <p>Tiền hàng đủ phạm vi hiện tại: {formatVnd(data.eligible_subtotal)}.</p>
    <p>{data.can_apply ? "Đã đạt giá trị tối thiểu. Bấm Áp dụng để xác nhận mức giảm."
      : Number(data.eligible_subtotal) === 0
        ? "Chưa có sản phẩm thuộc phạm vi của mã trong đơn đã chọn."
        : `Cần mua thêm ${formatVnd(data.amount_missing)} tiền hàng thuộc phạm vi mã.`}</p>
    <small>Hạn dùng: {new Date(data.expires_at).toLocaleString("vi-VN", {
      timeZone: "Asia/Ho_Chi_Minh",
    })}. Điều kiện được kiểm tra lại khi đặt hàng.</small>
  </div>;
}
