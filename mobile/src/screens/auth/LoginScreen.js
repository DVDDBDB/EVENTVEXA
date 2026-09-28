import React, { useState } from "react";
import { View, Text, StyleSheet, KeyboardAvoidingView, Platform, ScrollView, TouchableOpacity } from "react-native";
import { Image } from "expo-image";
import { useAuth } from "../../context/AuthContext";
import { Button, Input, H1, Muted, Overline } from "../../components/ui";
import { apiErr } from "../../api/client";
import { colors, spacing, font, LOGO_URL } from "../../theme";
import GoogleButton from "../../components/GoogleButton";

export default function LoginScreen({ navigation }) {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const submit = async () => {
    setErr(""); setBusy(true);
    try { await login(email.trim(), password); }
    catch (e) {
      const d = e?.response?.data?.detail;
      if (d && typeof d === "object" && d.reason === "unverified") {
        navigation.navigate("Otp", { email: d.email || email.trim(), devOtp: d.dev_otp, info: "Please verify your email. A code was sent." });
        return;
      }
      setErr(apiErr(e));
    }
    finally { setBusy(false); }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: colors.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={styles.wrap} keyboardShouldPersistTaps="handled">
        <View style={styles.brand}>
          <Image source={require("../../../assets/eventvexa-logo.png")} style={{ width: 200, height: 60 }} contentFit="contain" />
        </View>
        <Overline>Welcome back</Overline>
        <H1 style={{ marginTop: 6, marginBottom: 20 }}>Book unforgettable{"\n"}experiences.</H1>

        {err ? <View style={styles.errBox}><Text style={styles.errTxt}>{err}</Text></View> : null}

        <View style={{ gap: 12 }}>
          <Input testID="login-email" icon="mail-outline" placeholder="Email" value={email} onChangeText={setEmail} keyboardType="email-address" />
          <Input testID="login-password" icon="lock-closed-outline" placeholder="Password" value={password} onChangeText={setPassword} secureTextEntry />
        </View>

        <Button testID="login-submit" title="Log in" onPress={submit} loading={busy} style={{ marginTop: 18 }} />

        <View style={styles.divider}>
          <View style={styles.line} /><Text style={styles.or}>OR</Text><View style={styles.line} />
        </View>

        <GoogleButton role="customer" />
        <Button testID="login-mobile" title="Continue with Mobile OTP" variant="outline" icon="phone-portrait-outline" onPress={() => navigation.navigate("MobileOtp")} style={{ marginTop: 12 }} />

        <TouchableOpacity testID="go-register" onPress={() => navigation.navigate("Register")} style={{ marginTop: 22, alignItems: "center" }}>
          <Muted>New here? <Text style={{ color: colors.primary, fontWeight: "700" }}>Create an account</Text></Muted>
        </TouchableOpacity>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  wrap: { padding: spacing(6), paddingTop: spacing(16), paddingBottom: spacing(10) },
  brand: { flexDirection: "row", alignItems: "center", gap: 10, marginBottom: 28 },
  logoMark: { width: 34, height: 34, borderRadius: 9, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center" },
  logoTxt: { color: "#fff", fontWeight: "900", fontSize: 20 },
  brandTxt: { color: colors.text, fontSize: 20, fontWeight: "800" },
  errBox: { backgroundColor: colors.danger + "22", borderRadius: 12, padding: 12, marginBottom: 12 },
  errTxt: { color: colors.danger, fontSize: font.small },
  divider: { flexDirection: "row", alignItems: "center", gap: 12, marginVertical: 20 },
  line: { flex: 1, height: 1, backgroundColor: colors.border },
  or: { color: colors.faint, fontSize: font.tiny, fontWeight: "700" },
});
