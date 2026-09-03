import React, { useEffect, useState, useCallback } from "react";
import { View, Text, StyleSheet } from "react-native";
import api from "../../api/client";
import { Screen, Loading, StatCard, Overline, money } from "../../components/ui";
import { colors, font } from "../../theme";

export default function AdminDashboardScreen() {
  const [d, setD] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    api.get("/admin/dashboard").then((r) => setD(r.data)).catch(() => {}).finally(() => { setLoading(false); setRefreshing(false); });
  }, []);
  useEffect(() => { load(); }, [load]);

  if (loading) return <Screen><Loading /></Screen>;

  return (
    <Screen scroll refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(); }}>
      <Overline>Admin console</Overline>
      <Text style={styles.title}>Overview</Text>
      <View style={styles.grid}>
        <StatCard label="Customers" value={d?.customers ?? 0} />
        <StatCard label="Organizers" value={d?.organizers ?? 0} />
        <StatCard label="Published events" value={d?.published_events ?? 0} />
        <StatCard label="Bookings" value={d?.bookings ?? 0} />
        <StatCard label="GMV" value={money(d?.gmv ?? 0)} tone={colors.primary} />
        <StatCard label="Commission" value={money(d?.platform_commission ?? 0)} tone={colors.success} />
        <StatCard label="Pending approvals" value={d?.pending_approvals ?? 0} tone={colors.warning} />
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5, marginTop: 4 },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 10, marginTop: 20 },
});
