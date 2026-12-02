"use client";

import { useEffect, useRef, useState } from "react";
import { useSession } from "@/components/auth/session-provider";
import { AuthFailure, updateAccountPhone } from "@/lib/auth-client";

export function AccountPhoneEditor() {
  const { account, refresh, loading } = useSession();
  const [phone, setPhone] = useState(account?.phone || "");
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const pending = useRef(false), mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  async function save() {
    if (!account || loading || pending.current || uncertain) return;
    pending.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const saved = await updateAccountPhone(phone, account.user_id);
      if (!mounted.current) return;
      setPhone(saved.phone || "");
      setNotice("Đã lưu số điện thoại tài khoản.");
      await refresh();
    } catch (failure) {
      if (!mounted.current) return;
      setError(failure instanceof Error ? failure.message : "Chưa xác nhận được số đã lưu.");
      // An unavailable response may follow a commit; read before another write.
      if (!(failure instanceof AuthFailure) || ![
        "INVALID_PHONE", "VALIDATION_ERROR", "CSRF_FAILED", "AUTH_REQUIRED",
        "INVALID_TOKEN", "TOKEN_EXPIRED", "USER_LOCKED",
      ].includes(failure.code)) setUncertain(true);
    } finally {
      pending.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  async function checkSaved() {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    try {
      const saved = await refresh();
      if (!mounted.current) return;
      if (saved?.user_id === account?.user_id) {
        setPhone(saved?.phone || "");
        setUncertain(false);
        setError("");
        setNotice("Đã tải lại số điện thoại từ tài khoản.");
      }
    } finally {
      pending.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  if (!account) return null;
  return <div className="account-phone-editor">
    <label>Số điện thoại tài khoản
      <input type="tel" autoComplete="tel" inputMode="tel" maxLength={30}
        value={phone} placeholder="Ví dụ: 0912345678 hoặc +84912345678"
        disabled={busy || uncertain || loading}
        onChange={event => { setPhone(event.target.value); setError(""); setNotice(""); }}
        onKeyDown={event => {
          if (event.key === "Enter") { event.preventDefault(); void save(); }
        }} />
    </label>
    <p className="auth-field-hint">Số liên hệ của tài khoản, không công khai cho người mua.
      Đây chưa phải số đã xác minh bằng SMS.</p>
    <button type="button" className="seller-outline-button"
      disabled={busy || uncertain || loading || !phone.trim()} onClick={() => void save()}>
      {busy ? "Đang xử lý…" : "Lưu số điện thoại"}
    </button>
    {uncertain && <button type="button" className="account-retry" disabled={busy}
      onClick={() => void checkSaved()}>Kiểm tra SĐT đã lưu</button>}
    {error && <p role="alert" className="seller-form-error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}
