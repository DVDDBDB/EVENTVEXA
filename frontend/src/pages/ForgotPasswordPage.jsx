import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowLeft,
  DeviceMobile,
  EnvelopeSimple,
  LockKey,
  Password,
} from "@phosphor-icons/react";
import { motion } from "framer-motion";
import { toast } from "sonner";
import { Logo } from "../components/shared";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import api, { apiErr } from "../lib/api";

export default function ForgotPasswordPage() {
  const navigate = useNavigate();
  const [method, setMethod] = useState("email");
  const [step, setStep] = useState("request");
  const [email, setEmail] = useState("");
  const [mobile, setMobile] = useState("");
  const [otp, setOtp] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const requestCode = async () => {
    setLoading(true);
    setError("");

    try {
      const endpoint = method === "email"
        ? "/auth/forgot-password"
        : "/auth/mobile/reset-password/request";
      const payload = method === "email"
        ? { email: email.trim() }
        : { mobile: mobile.trim() };
      await api.post(endpoint, payload);
      setStep("reset");
      toast.success("If an eligible account exists, a reset code has been sent.");
    } catch (requestError) {
      setError(apiErr(requestError));
    } finally {
      setLoading(false);
    }
  };

  const resetPassword = async () => {
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setLoading(true);
    setError("");

    try {
      const endpoint = method === "email"
        ? "/auth/reset-password"
        : "/auth/mobile/reset-password";
      const payload = method === "email"
        ? { email: email.trim(), otp: otp.trim(), new_password: newPassword }
        : { mobile: mobile.trim(), otp: otp.trim(), new_password: newPassword };
      await api.post(endpoint, payload);
      toast.success("Password reset successful. Please log in.");
      const loginPath = method === "mobile"
        ? "/login?method=mobile-password"
        : "/login";
      navigate(loginPath, { replace: true });
    } catch (requestError) {
      setError(apiErr(requestError));
    } finally {
      setLoading(false);
    }
  };

  const submit = (event) => {
    event.preventDefault();

    if (step === "request") {
      void requestCode();
      return;
    }

    void resetPassword();
  };

  return (
    <div className="min-h-screen grid lg:grid-cols-2 bg-background">
      <div className="relative hidden overflow-hidden bg-foreground grain lg:block">
        <img
          src={
            "https://images.unsplash.com/photo-1565035010268-a3816f98589a"
            + "?w=1200&q=80&auto=format&fit=crop"
          }
          alt="Concert audience"
          className="absolute inset-0 h-full w-full object-cover opacity-40"
        />
        <div className="relative z-[2] flex h-full flex-col justify-between p-12 text-white">
          <Logo dark />
          <div>
            <span className="inline-flex bg-foreground/70 px-2 py-1 text-xs font-semibold text-white">
              ACCOUNT RECOVERY
            </span>
            <h2 className="mt-3 font-heading text-4xl font-semibold leading-tight">
              Back to the events
              <br />
              you love.
            </h2>
          </div>
        </div>
      </div>

      <div className="flex items-center justify-center p-6">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          className="w-full max-w-md"
        >
          <div className="mb-8 lg:hidden">
            <Logo dark />
          </div>
          <Link
            to="/login"
            data-testid="forgot-password-back-link"
            className={
              "mb-6 inline-flex items-center gap-1 text-sm text-muted-foreground"
              + " hover:text-foreground"
            }
          >
            <ArrowLeft size={16} />
            Back to login
          </Link>
          <h1 className="font-heading text-3xl font-semibold tracking-tight">
            {step === "request" ? "Reset your password" : "Set a new password"}
          </h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {step === "request"
              ? "Choose email or mobile OTP to set a new password."
              : `Enter the code sent to ${method === "email" ? email.trim() : mobile.trim()}.`}
          </p>

          <form
            className="mt-8 space-y-5"
            onSubmit={submit}
            data-testid="forgot-password-form"
          >
            {step === "request" ? (
              <>
                <div
                  className="grid grid-cols-2 gap-2 rounded-lg bg-muted p-1"
                  data-testid="forgot-password-method-toggle"
                >
                  <button
                    type="button"
                    data-testid="forgot-password-email-method-button"
                    aria-pressed={method === "email"}
                    onClick={() => {
                      setMethod("email");
                      setError("");
                    }}
                    className={`h-9 rounded-md text-sm font-semibold transition-colors ${
                      method === "email"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground"
                    }`}
                  >
                    Email
                  </button>
                  <button
                    type="button"
                    data-testid="forgot-password-mobile-method-button"
                    aria-pressed={method === "mobile"}
                    onClick={() => {
                      setMethod("mobile");
                      setError("");
                    }}
                    className={`h-9 rounded-md text-sm font-semibold transition-colors ${
                      method === "mobile"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground"
                    }`}
                  >
                    Mobile OTP
                  </button>
                </div>
                {method === "email" ? (
                  <div>
                    <Label htmlFor="forgot-password-email">Email</Label>
                    <div className="relative mt-1.5">
                      <EnvelopeSimple
                        size={18}
                        className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground"
                      />
                      <Input
                        id="forgot-password-email"
                        data-testid="forgot-password-email-input"
                        type="email"
                        value={email}
                        onChange={(event) => setEmail(event.target.value)}
                        placeholder="you@example.com"
                        className="h-11 pl-10"
                        required
                      />
                    </div>
                  </div>
                ) : (
                  <div>
                    <Label htmlFor="forgot-password-mobile">Mobile number</Label>
                    <div className="relative mt-1.5">
                      <DeviceMobile
                        size={18}
                        className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground"
                      />
                      <Input
                        id="forgot-password-mobile"
                        data-testid="forgot-password-mobile-input"
                        type="tel"
                        value={mobile}
                        onChange={(event) => setMobile(event.target.value)}
                        placeholder="+91 98xxxxxxxx"
                        className="h-11 pl-10"
                        inputMode="tel"
                        required
                      />
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Use the verified number saved on your account, including country code.
                    </p>
                  </div>
                )}
              </>
            ) : (
              <>
                <div>
                  <Label htmlFor="forgot-password-otp">Verification code</Label>
                  <div className="relative mt-1.5">
                    <Password
                      size={18}
                      className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground"
                    />
                    <Input
                      id="forgot-password-otp"
                      data-testid="forgot-password-otp-input"
                      value={otp}
                      onChange={(event) => setOtp(event.target.value)}
                      placeholder="6-digit code"
                      className="h-11 pl-10 font-mono text-lg tracking-widest"
                      inputMode="numeric"
                      maxLength={6}
                      required
                    />
                  </div>
                </div>
                <div>
                  <Label htmlFor="forgot-password-new-password">New password</Label>
                  <div className="relative mt-1.5">
                    <LockKey
                      size={18}
                      className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground"
                    />
                    <Input
                      id="forgot-password-new-password"
                      data-testid="forgot-password-new-password-input"
                      type="password"
                      value={newPassword}
                      onChange={(event) => setNewPassword(event.target.value)}
                      placeholder="At least 8 characters"
                      className="h-11 pl-10"
                      required
                    />
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Use at least 8 characters with letters and numbers.
                  </p>
                </div>
                <div>
                  <Label htmlFor="forgot-password-confirm-password">Confirm new password</Label>
                  <div className="relative mt-1.5">
                    <LockKey
                      size={18}
                      className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground"
                    />
                    <Input
                      id="forgot-password-confirm-password"
                      data-testid="forgot-password-confirm-password-input"
                      type="password"
                      value={confirmPassword}
                      onChange={(event) => setConfirmPassword(event.target.value)}
                      placeholder="Repeat your new password"
                      className="h-11 pl-10"
                      required
                    />
                  </div>
                </div>
              </>
            )}

            {error ? (
              <p
                role="alert"
                data-testid="forgot-password-error-alert"
                className="text-sm text-destructive"
              >
                {error}
              </p>
            ) : null}

            <Button
              type="submit"
              data-testid="forgot-password-submit-button"
              disabled={loading}
              className="h-11 w-full rounded-full"
            >
              {loading
                ? "Please wait…"
                : step === "request"
                  ? "Send reset code"
                  : "Reset password"}
            </Button>
          </form>

          {step === "reset" ? (
            <button
              type="button"
              data-testid="forgot-password-resend-button"
              disabled={loading}
              onClick={() => void requestCode()}
              className="mt-5 text-sm font-semibold text-primary disabled:text-muted-foreground"
            >
              Resend reset code
            </button>
          ) : null}
        </motion.div>
      </div>
    </div>
  );
}