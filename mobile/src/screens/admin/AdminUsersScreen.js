import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import api from "../../api/client";
import { Loading, Empty, Badge, Chip, Overline } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

const ROLES = ["all", "customer", "organizer", "admin"];

export default function AdminUsersScreen() {
  const [users, setUsers] = useState([]);
  const [role, setRole] = useState("all");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    const params = role === "all" ? {} : { role };
    api.get("/admin/users", { params }).then((r) => setUsers(r.data.users || [])).catch(() => {}).finally(() => setLoading(false));
  }, [role]);
  useEffect(() => { load(); }, [load]);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={{ padding: spacing(4), paddingBottom: 0 }}>
        <Overline>Admin</Overline>
        <Text style={styles.title}>Users</Text>
        <FlatList horizontal data={ROLES} keyExtractor={(r) => r} showsHorizontalScrollIndicator={false} style={{ marginTop: 12 }}
          renderItem={({ item }) => <Chip label={item} active={role === item} onPress={() => setRole(item)} />} />
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={users}
          keyExtractor={(u) => u.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          ListEmptyComponent={<Empty icon="people-outline" title="No users" />}
          renderItem={({ item }) => (
            <View style={styles.row} testID={`user-${item.id}`}>
              <View style={{ flex: 1 }}>
                <Text style={styles.name}>{item.name || item.email}</Text>
                <Text style={styles.email}>{item.email}</Text>
              </View>
              <View style={{ alignItems: "flex-end", gap: 6 }}>
                <Badge label={item.role} tone="primary" />
                <Badge label={item.status || "active"} tone={item.status === "blocked" ? "danger" : "success"} />
              </View>
            </View>
          )}
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5, marginTop: 4 },
  row: { flexDirection: "row", alignItems: "center", backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, padding: 14, marginBottom: 10, gap: 12 },
  name: { color: colors.text, fontSize: font.body, fontWeight: "600" },
  email: { color: colors.muted, fontSize: font.small, marginTop: 2 },
});
