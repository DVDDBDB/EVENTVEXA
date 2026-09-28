import React, { useState } from "react";
import { View, Text, StyleSheet, KeyboardAvoidingView, Platform, ScrollView, TouchableOpacity } from "react-native";
import { useAuth } from "../../context/AuthContext";
import { Button, Input, H1, Muted, Overline, Chip } from "../../components/ui";
import { apiErr } from "../../api/client";
import { colors, spacing, font } from "../../theme";

export default function RegisterScreen({ navigation }) {
  const { register } = useAuth();
  const [form, setForm] = useState({ first_name: "", last_name: "", email: "", password: "", role: "customer" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const submit = async () => {
    setErr(""); setBusy(true);
    try {
      const data = await register({ ...form, email: form.email.trim() });
      navigation.navigate("Otp", { email: form.email.trim(), devOtp: data?.dev_otp });
    } catch (e) { setErr(apiErr(e)); }
    finally { setBusy(false); }
  };

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: colors.bg }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={styles.wrap} keyboardShouldPersistTaps="handled">
        <Overline>Get started</Overline>
        <H1 style={{ marginTop: 6, marginBottom: 20 }}>Create your account</H1>
        {err ? <View style={styles.errBox}><Text style={styles.errTxt}>{err}</Text></View> : null}

        <Text style={styles.label}>I am joining as</Text>
        <View style={{ flexDirection: "row", marginBottom: 16 }}>
          <Chip testID="role-customer" label="Customer" active={form.role === "customer"} onPress={() => set("role", "customer")} />
          <Chip testID="role-organizer" label="Organizer" active={form.role === "organizer"} onPress={() => set("role", "organizer")} />
        </View>

        <View style={{ gap: 12 }}>
          <View style={{ flexDirection: "row", gap: 12 }}>
            <View style={{ flex: 1 }}><Input testID="reg-first" placeholder="First name" value={form.first_name} onChangeText={(v) => set("first_name", v)} autoCapitalize="words" /></View>
            <View style={{ flex: 1 }}><Input testID="reg-last" placeholder="Last name" value={form.last_name} onChangeText={(v) => set("last_name", v)} autoCapitalize="words" /></View>
          </View>
          <Input testID="reg-email" icon="mail-outline" placeholder="Email" value={form.email} onChangeText={(v) => set("email", v)} keyboardType="email-address" />
          <Input testID="reg-password" icon="lock-closed-outline" placeholder="Password (min 8, letters + numbers)" value={form.password} onChangeText={(v) => set("password", v)} secureTextEntry />
        </View>

        <Button testID="reg-submit" title="Create account" onPress={submit} loading={busy} style={{ marginTop: 18 }} />
        <TouchableOpacity testID="go-login" onPress={() => navigation.goBack()} style={{ marginTop: 20, alignItems: "center" }}>
          <Muted>Already have an account? <Text style={{ color: colors.primary, fontWeight: "700" }}>Log in</Text></Muted>
        </TouchableOpacity>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  wrap: { padding: spacing(6), paddingTop: spacing(14), paddingBottom: spacing(10) },
  label: { color: colors.muted, fontSize: font.small, marginBottom: 8, fontWeight: "600" },
  errBox: { backgroundColor: colors.danger + "22", borderRadius: 12, padding: 12, marginBottom: 12 },
  errTxt: { color: colors.danger, fontSize: font.small },
});
