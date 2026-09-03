import React, { useEffect, useState, useCallback } from "react";
import { View, Text, StyleSheet } from "react-native";
import api from "../../api/client";
import { Screen, Loading, StatCard, Overline, Empty, money } from "../../components/ui";
import { colors, font } from "../../theme";

function humanize(k) { return k.replace(/_/g, " "); }

export default function OrgAnalyticsScreen() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    api.get("/organizer/analytics").then((r) => setData(r.data)).catch(() => {}).finally(() => { setLoading(false); setRefreshing(false); });
  }, []);
  useEffect(() => { load(); }, [load]);

  if (loading) return <Screen><Loading /></Screen>;
  const stats = Object.entries(data || {}).filter(([, v]) => typeof v === "number");
  const money_keys = ["revenue", "gross", "net", "gmv", "settlement"];

  return (
    <Screen scroll refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(); }}>
      <Overline>Organizer</Overline>
      <Text style={styles.title}>Analytics</Text>
      {stats.length ? (
        <View style={styles.grid}>
          {stats.map(([k, v]) => <StatCard key={k} label={humanize(k)} value={money_keys.some((m) => k.includes(m)) ? money(v) : v} />)}
        </View>
      ) : <Empty icon="bar-chart-outline" title="No data yet" subtitle="Analytics appear once you have bookings." />}
    </Screen>
  );
}

const styles = StyleSheet.create({
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5, marginTop: 4 },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 10, marginTop: 20 },
});
