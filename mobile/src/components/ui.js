import React from "react";
import {
  View, Text, TouchableOpacity, ActivityIndicator, TextInput,
  StyleSheet, ScrollView, RefreshControl,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import { LinearGradient } from "expo-linear-gradient";
import { colors, radius, font, spacing, gradient } from "../theme";

export function money(n, symbol = "₹") {
  const v = Number(n || 0);
  const s = v.toFixed(v % 1 === 0 ? 0 : 2);
  const [int, dec] = s.split(".");
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return symbol + grouped + (dec ? "." + dec : "");
}

export function Screen({ children, scroll, refreshing, onRefresh, style, edges }) {
  const body = scroll ? (
    <ScrollView
      contentContainerStyle={[{ padding: spacing(4), paddingBottom: spacing(10) }, style]}
      showsVerticalScrollIndicator={false}
      refreshControl={onRefresh ? (
        <RefreshControl refreshing={!!refreshing} onRefresh={onRefresh} tintColor={colors.primary} />
      ) : undefined}
    >
      {children}
    </ScrollView>
  ) : (
    <View style={[{ flex: 1, padding: spacing(4) }, style]}>{children}</View>
  );
  return (
    <SafeAreaView style={styles.safe} edges={edges || ["top", "left", "right"]}>
      {body}
    </SafeAreaView>
  );
}

export function Button({ title, onPress, loading, disabled, variant = "primary", icon, style, testID }) {
  const isPrimary = variant === "primary";
  const brd = variant === "outline" || variant === "ghost" ? colors.border : "transparent";
  const txt = isPrimary ? "#fff" : colors.text;
  const content = loading ? <ActivityIndicator color={txt} /> : (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
      {icon ? <Ionicons name={icon} size={18} color={txt} /> : null}
      {title ? <Text style={[styles.btnTxt, { color: txt }]}>{title}</Text> : null}
    </View>
  );
  if (isPrimary) {
    return (
      <TouchableOpacity testID={testID} activeOpacity={0.85} onPress={onPress} disabled={disabled || loading}
        style={[{ borderRadius: radius.pill, overflow: "hidden", opacity: disabled ? 0.5 : 1 }, style]}>
        <LinearGradient colors={gradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0 }} style={[styles.btn, { width: "100%" }]}>
          {content}
        </LinearGradient>
      </TouchableOpacity>
    );
  }
  const bg = variant === "ghost" ? "transparent" : colors.cardAlt;
  return (
    <TouchableOpacity testID={testID} activeOpacity={0.85} onPress={onPress} disabled={disabled || loading}
      style={[styles.btn, { backgroundColor: bg, borderColor: brd, borderWidth: brd === "transparent" ? 0 : 1, opacity: disabled ? 0.5 : 1 }, style]}>
      {content}
    </TouchableOpacity>
  );
}

export function Input({ value, onChangeText, placeholder, secureTextEntry, keyboardType, autoCapitalize, icon, testID, editable }) {
  return (
    <View style={styles.inputWrap}>
      {icon ? <Ionicons name={icon} size={18} color={colors.faint} /> : null}
      <TextInput
        testID={testID}
        style={styles.input}
        value={value}
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor={colors.faint}
        secureTextEntry={secureTextEntry}
        keyboardType={keyboardType}
        autoCapitalize={autoCapitalize || "none"}
        editable={editable !== false}
      />
    </View>
  );
}

export function Card({ children, style, onPress, testID }) {
  const C = onPress ? TouchableOpacity : View;
  return <C testID={testID} activeOpacity={0.85} onPress={onPress} style={[styles.card, style]}>{children}</C>;
}

export function Chip({ label, active, onPress, testID }) {
  return (
    <TouchableOpacity testID={testID} activeOpacity={0.8} onPress={onPress}
      style={[styles.chip, { backgroundColor: active ? colors.primary : colors.card, borderColor: active ? colors.primary : colors.border }]}>
      <Text style={{ color: active ? "#fff" : colors.muted, fontSize: font.small, fontWeight: "600" }}>{label}</Text>
    </TouchableOpacity>
  );
}

export function Badge({ label, tone = "muted" }) {
  const map = { success: colors.success, warning: colors.warning, danger: colors.danger, info: colors.info, muted: colors.faint, primary: colors.primary };
  const c = map[tone] || colors.faint;
  return (
    <View style={{ alignSelf: "flex-start", backgroundColor: c + "22", borderRadius: radius.pill, paddingHorizontal: 10, paddingVertical: 3 }}>
      <Text style={{ color: c, fontSize: font.tiny, fontWeight: "700", textTransform: "capitalize" }}>{String(label || "").replace(/_/g, " ")}</Text>
    </View>
  );
}

export function Loading({ label }) {
  return (
    <View style={styles.center}>
      <ActivityIndicator color={colors.primary} size="large" />
      {label ? <Text style={{ color: colors.muted, marginTop: 10 }}>{label}</Text> : null}
    </View>
  );
}

export function Empty({ icon = "sad-outline", title, subtitle, testID }) {
  return (
    <View testID={testID} style={[styles.center, { padding: spacing(8) }]}>
      <Ionicons name={icon} size={40} color={colors.faint} />
      <Text style={{ color: colors.text, fontSize: font.h3, fontWeight: "700", marginTop: 12 }}>{title}</Text>
      {subtitle ? <Text style={{ color: colors.muted, textAlign: "center", marginTop: 6 }}>{subtitle}</Text> : null}
    </View>
  );
}

export function H1({ children, style }) {
  return <Text style={[{ color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5 }, style]}>{children}</Text>;
}
export function H2({ children, style }) {
  return <Text style={[{ color: colors.text, fontSize: font.h2, fontWeight: "700" }, style]}>{children}</Text>;
}
export function Muted({ children, style }) {
  return <Text style={[{ color: colors.muted, fontSize: font.body }, style]}>{children}</Text>;
}
export function Overline({ children }) {
  return <Text style={{ color: colors.primary, fontSize: font.tiny, fontWeight: "800", letterSpacing: 1.5, textTransform: "uppercase" }}>{children}</Text>;
}

export function StatCard({ label, value, tone }) {
  return (
    <View style={[styles.card, { flex: 1, minWidth: 140 }]}>
      <Text style={{ color: tone || colors.text, fontSize: 26, fontWeight: "800" }}>{value}</Text>
      <Text style={{ color: colors.muted, fontSize: font.small, marginTop: 2, textTransform: "capitalize" }}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  center: { flex: 1, alignItems: "center", justifyContent: "center" },
  btn: { height: 52, borderRadius: radius.pill, alignItems: "center", justifyContent: "center", paddingHorizontal: 20 },
  btnTxt: { fontSize: font.body, fontWeight: "700" },
  inputWrap: { flexDirection: "row", alignItems: "center", gap: 10, backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, paddingHorizontal: 14, height: 52 },
  input: { flex: 1, color: colors.text, fontSize: font.body, height: "100%" },
  card: { backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.lg, padding: spacing(4) },
  chip: { borderWidth: 1, borderRadius: radius.pill, paddingHorizontal: 14, paddingVertical: 8, marginRight: 8 },
});
