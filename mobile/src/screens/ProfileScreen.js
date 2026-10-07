import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useAuth } from "../context/AuthContext";
import { Screen, Button, Card, Badge, Overline } from "../components/ui";
import { useAutoRefresh } from "../hooks/useAutoRefresh";
import { colors, spacing, font } from "../theme";

export default function ProfileScreen() {
  const { user, logout, refreshUser } = useAuth();
  const { refreshing, onRefresh } = useAutoRefresh(refreshUser);
  if (!user) return null;
  const initials = (user.name || user.email || "?").trim().slice(0, 1).toUpperCase();

  return (
    <Screen scroll refreshing={refreshing} onRefresh={onRefresh}>
      <Overline>Account</Overline>
      <View style={styles.head}>
        <View style={styles.avatar}><Text style={styles.avatarTxt}>{initials}</Text></View>
        <View style={{ flex: 1 }}>
          <Text style={styles.name}>{user.name || "EventVexa user"}</Text>
          <Text style={styles.email}>{user.email}</Text>
          <View style={{ marginTop: 6 }}><Badge label={user.role} tone="primary" /></View>
        </View>
      </View>

      <Card style={{ marginTop: 20 }}>
        <Field icon="call-outline" label="Mobile" value={user.mobile || "Not added"} />
        <Field icon="gift-outline" label="Reward points" value={String(user.rewards_balance ?? 0)} />
        <Field icon="shield-checkmark-outline" label="Email verified" value={user.email_verified ? "Yes" : "No"} />
        {user.google_linked ? <Field icon="logo-google" label="Google" value="Linked" /> : null}
      </Card>

      <Button testID="logout-btn" title="Log out" variant="outline" icon="log-out-outline" onPress={logout} style={{ marginTop: 24 }} />
      <Text style={styles.ver}>EventVexa Mobile · v1.0</Text>
    </Screen>
  );
}

function Field({ icon, label, value }) {
  return (
    <View style={styles.field}>
      <Ionicons name={icon} size={18} color={colors.primary} />
      <Text style={styles.fieldLabel}>{label}</Text>
      <Text style={styles.fieldValue}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  head: { flexDirection: "row", alignItems: "center", gap: 16, marginTop: 16 },
  avatar: { width: 64, height: 64, borderRadius: 32, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center" },
  avatarTxt: { color: "#fff", fontSize: 26, fontWeight: "800" },
  name: { color: colors.text, fontSize: font.h2, fontWeight: "800" },
  email: { color: colors.muted, fontSize: font.small, marginTop: 2 },
  field: { flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: colors.border },
  fieldLabel: { color: colors.muted, fontSize: font.body, flex: 1 },
  fieldValue: { color: colors.text, fontSize: font.body, fontWeight: "600" },
  ver: { color: colors.faint, fontSize: font.tiny, textAlign: "center", marginTop: 20 },
});
