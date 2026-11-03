import React, { useEffect, useState } from "react";
import { View, Text, StyleSheet } from "react-native";
import { useAuth } from "../../context/AuthContext";
import { Button, Input, H1, Muted, Overline, Screen } from "../../components/ui";
import { apiErr } from "../../api/client";
import { colors, spacing, font } from "../../theme";

function normalizeIndianMobile(value) {
  let digits = String(value || "").replace(/\D/g, "");
  if (digits.startsWith("0") && digits.length === 11) digits = digits.slice(1);
  if (digits.startsWith("91") && digits.length === 12) digits = digits.slice(2);
  return digits.length === 10 && /^[6-9]/.test(digits) ? `+91${digits}` : null;
}

export default function MobileOtpScreen() {
  const { mobileRequest, mobileVerify } = useAuth();
  const [phoneInput, setPhoneInput] = useState("");
  const [mobile, setMobile] = useState("");
  const [otp, setOtp] = useState("");
  const [step, setStep] = useState("phone");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [cooldown, setCooldown] = useState(0);

  useEffect(() => {
    if (!cooldown) return undefined;
    const timer = setInterval(() => setCooldown((value) => Math.max(0, value - 1)), 1000);
    return () => clearInterval(timer);
  }, [cooldown]);

  const requestOtp = async (isResend = false) => {
    const normalized = isResend ? mobile : normalizeIndianMobile(phoneInput);
    if (!normalized) {
      setErr("Enter a valid 10-digit Indian mobile number.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const data = await mobileRequest(normalized);
      setMobile(normalized);
      setPhoneInput(normalized);
      setOtp("");
      setStep("otp");
      setCooldown(data.cooldown || 30);
    } catch (error) {
      setErr(apiErr(error));
    } finally {
      setBusy(false);
    }
  };

  const verifyOtp = async () => {
    if (otp.trim().length < 4) {
      setErr("Enter the OTP sent to your mobile.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      await mobileVerify(mobile, otp.trim());
    } catch (error) {
      setErr(apiErr(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen scroll style={{ paddingTop: spacing(14) }}>
      <Overline>Mobile OTP</Overline>
      <H1 style={{ marginTop: 6, marginBottom: 8 }}>Sign in with your phone</H1>
      <Muted style={{ marginBottom: 20 }}>
        {step === "phone"
          ? "Enter your registered Indian mobile number to receive an OTP via SMS."
          : `Enter the code sent to ${mobile}.`}
      </Muted>
      {err ? <View style={styles.errBox}><Text style={styles.errTxt}>{err}</Text></View> : null}
      {step === "phone" ? (
        <>
          <Input
            testID="mobile-input"
            icon="call-outline"
            placeholder="+91 98765 43210"
            value={phoneInput}
            onChangeText={setPhoneInput}
            keyboardType="phone-pad"
          />
          <Button
            testID="mobile-request-otp"
            title="Send OTP"
            onPress={() => requestOtp()}
            loading={busy}
            style={{ marginTop: 18 }}
          />
        </>
      ) : (
        <>
          <Input
            testID="mobile-otp-input"
            icon="keypad-outline"
            placeholder="Enter OTP"
            value={otp}
            onChangeText={setOtp}
            keyboardType="number-pad"
          />
          <Button
            testID="mobile-verify-otp"
            title="Verify OTP"
            onPress={verifyOtp}
            loading={busy}
            style={{ marginTop: 18 }}
          />
          <Button
            testID="mobile-resend-otp"
            title={cooldown ? `Resend OTP in ${cooldown}s` : "Resend OTP"}
            variant="outline"
            onPress={() => requestOtp(true)}
            disabled={busy || cooldown > 0}
            style={{ marginTop: 12 }}
          />
          <Button
            testID="mobile-edit-number"
            title="Use a different number"
            variant="ghost"
            disabled={busy}
            onPress={() => {
              setStep("phone");
              setMobile("");
              setOtp("");
              setCooldown(0);
              setErr("");
            }}
            style={{ marginTop: 8 }}
          />
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  errBox: { backgroundColor: colors.danger + "22", borderRadius: 12, padding: 12, marginBottom: 12 },
  errTxt: { color: colors.danger, fontSize: font.small },
});
