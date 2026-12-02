"use client";
import { useEffect, useState } from "react";
import { otpOptions, type OTPOptions } from "@/lib/otp-client";
import { AuthForm } from "@/components/auth/auth-form";
import { OTPForm } from "@/components/auth/otp-form";

export function AuthGate({
  mode, returnTo = "/", registered = false,
}: {
  mode: "login" | "register" | "reset";
  returnTo?: string;
  registered?: boolean;
}) {
  // Password login has no dependency on the OTP discovery endpoint. The
  // backend still enforces credentials, account status, CSRF and session stamps.
  if (mode === "login")
    return <AuthForm mode="login" returnTo={returnTo} registered={registered} />;
  return <EmailAuthGate mode={mode} returnTo={returnTo} />;
}

function EmailAuthGate({ mode, returnTo }: { mode: "register" | "reset"; returnTo: string }) {
  const [options, setOptions] = useState<OTPOptions | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    otpOptions().then(value => {
      if (active) setOptions(value);
    }).catch(failure => {
      if (active) setError(failure instanceof Error ? failure.message : "Chưa kiểm tra được dịch vụ xác thực.");
    });
    return () => { active = false; };
  }, [attempt]);
  if (error) return <section className="shell">
    <p className="auth-error" role="alert">{error}</p>
    <button type="button" className="secondary-button" onClick={() => {
      setOptions(null);
      setError("");
      setAttempt(value => value + 1);
    }}>Thử lại</button>
  </section>;
  // Never fall back to unverified registration when discovery fails.
  if (!options) return <p className="shell" role="status">Đang kiểm tra dịch vụ xác thực…</p>;
  if (mode === "reset") return <OTPForm purpose="RESET_PASSWORD" options={options} returnTo={returnTo} />;
  if (options.enabled) return <OTPForm purpose="REGISTER" options={options} returnTo={returnTo} />;
  return <AuthForm mode="register" returnTo={returnTo} />;
}
