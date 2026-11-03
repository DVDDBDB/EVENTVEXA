import React, { useState, useEffect } from "react";
import { View, Text, StyleSheet, TouchableOpacity } from "react-native";
import { useAuth } from "../../context/AuthContext";
import { Button, Input, H1, Muted, Overline, Screen } from "../../components/ui";
import { apiErr } from "../../api/client";
import { colors, spacing, font } from "../../theme";

export default function OtpScreen({ route }) {
  const email = route.params?.email;
  const { verifyOtp, resendOtp } = useAuth();
  const [otp, setOtp] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [info, setInfo] = useState(route.params?.info || "");
  const [cooldown, setCooldown] = useState(30);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  const submit = async () => {
    setErr(""); setBusy(true);
    try { await verifyOtp(email, otp.trim()); }
    catch (e) { setErr(apiErr(e)); }
    finally { setBusy(false); }
  };

  const resend = async () => {
    if (cooldown > 0) return;
    setErr(""); setInfo("");
    try {
      const data = await resendOtp(email);
      setCooldown(data?.cooldown || 30);
      setInfo("A new code was sent to your email.");
    } catch (e) { setErr(apiErr(e)); }
  };

  return (
    <Screen style={{ paddingTop: spacing(14) }}>
      <Overline>Verify email</Overline>
      <H1 style={{ marginTop: 6, marginBottom: 8 }}>Enter your code</H1>
      <Muted style={{ marginBottom: 16 }}>We sent a 6-digit code to {email}.</Muted>

      {info ? <View style={styles.infoBox}><Text style={styles.infoTxt}>{info}</Text></View> : null}
      {err ? <View style={styles.errBox}><Text style={styles.errTxt}>{err}</Text></View> : null}

      <Input testID="otp-input" icon="key-outline" placeholder="6-digit code" value={otp} onChangeText={setOtp} keyboardType="number-pad" />
      <Button testID="otp-submit" title="Verify & continue" onPress={submit} loading={busy} style={{ marginTop: 18 }} />

      <TouchableOpacity testID="otp-resend" onPress={resend} disabled={cooldown > 0} style={{ marginTop: 16, alignItems: "center" }}>
        <Text style={{ color: cooldown > 0 ? colors.faint : colors.primary, fontWeight: "700", fontSize: font.small }}>
          {cooldown > 0 ? `Resend code in ${cooldown}s` : "Resend code"}
        </Text>
      </TouchableOpacity>
    </Screen>
  );
}

const styles = StyleSheet.create({
  errBox: { backgroundColor: colors.danger + "22", borderRadius: 12, padding: 12, marginBottom: 12 },
  errTxt: { color: colors.danger, fontSize: font.small },
  infoBox: { backgroundColor: colors.primary + "1A", borderRadius: 12, padding: 12, marginBottom: 12 },
  infoTxt: { color: colors.primary, fontSize: font.small, fontWeight: "600" },
});
