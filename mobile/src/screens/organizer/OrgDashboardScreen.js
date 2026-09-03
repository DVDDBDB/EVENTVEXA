import React, { useEffect, useState, useCallback } from "react";
import { View, Text, StyleSheet } from "react-native";
import api from "../../api/client";
import { Screen, Loading, StatCard, Badge, Overline, money } from "../../components/ui";
import { colors, font } from "../../theme";

function humanize(k) { return k.replace(/_/g, " "); }

export default function OrgDashboardScreen() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    api.get("/organizer/dashboard").then((r) => setData(r.data)).catch(() => {}).finally(() => { setLoading(false); setRefreshing(false); });
  }, []);
  useEffect(() => { load(); }, [load]);

  if (loading) return <Screen><Loading /></Screen>;
  const a = data?.analytics || {};
  const money_keys = ["revenue", "gross", "net", "gmv", "settlement"];
  const stats = Object.entries(a).filter(([, v]) => typeof v === "number");

  return (
    <Screen scroll refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(); }}>
      <Overline>Organizer</Overline>
      <Text style={styles.title}>Dashboard</Text>
      <View style={{ flexDirection: "row", gap: 8, marginTop: 8 }}>
        <Badge label={`Status: ${data?.profile_status || "n/a"}`} tone="info" />
        {data?.pending_approvals ? <Badge label={`${data.pending_approvals} pending approvals`} tone="warning" /> : null}
      </View>

      <View style={styles.grid}>
        {stats.length ? stats.map(([k, v]) => (
          <StatCard key={k} label={humanize(k)} value={money_keys.some((m) => k.includes(m)) ? money(v) : v} />
        )) : <Text style={{ color: colors.muted }}>No analytics yet. Publish an event to see stats.</Text>}
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5, marginTop: 4 },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 10, marginTop: 20 },
});
