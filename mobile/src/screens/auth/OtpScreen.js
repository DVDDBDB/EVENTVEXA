import React, { useState } from "react";
import { View, Text, StyleSheet } from "react-native";
import { useAuth } from "../../context/AuthContext";
import { Button, Input, H1, Muted, Overline, Screen } from "../../components/ui";
import { apiErr } from "../../api/client";
import { colors, spacing, font } from "../../theme";

export default function OtpScreen({ route }) {
  const email = route.params?.email;
  const { verifyOtp } = useAuth();
  const [otp, setOtp] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const submit = async () => {
    setErr(""); setBusy(true);
    try { await verifyOtp(email, otp.trim()); }
    catch (e) { setErr(apiErr(e)); }
    finally { setBusy(false); }
  };

  return (
    <Screen style={{ paddingTop: spacing(14) }}>
      <Overline>Verify email</Overline>
      <H1 style={{ marginTop: 6, marginBottom: 8 }}>Enter your code</H1>
      <Muted style={{ marginBottom: 20 }}>We sent a 6-digit code to {email}.</Muted>
      {err ? <View style={styles.errBox}><Text style={styles.errTxt}>{err}</Text></View> : null}
      <Input testID="otp-input" icon="key-outline" placeholder="6-digit code" value={otp} onChangeText={setOtp} keyboardType="number-pad" />
      <Button testID="otp-submit" title="Verify & continue" onPress={submit} loading={busy} style={{ marginTop: 18 }} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  errBox: { backgroundColor: colors.danger + "22", borderRadius: 12, padding: 12, marginBottom: 12 },
  errTxt: { color: colors.danger, fontSize: font.small },
});
