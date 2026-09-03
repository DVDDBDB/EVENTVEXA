import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import api from "../../api/client";
import { Loading, Empty, Badge, Overline } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

export default function OrgEventsScreen() {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    api.get("/organizer/events").then((r) => setEvents(r.data.events || r.data || [])).catch(() => {}).finally(() => { setLoading(false); setRefreshing(false); });
  }, []);
  useEffect(() => { load(); }, [load]);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={{ padding: spacing(4), paddingBottom: 0 }}>
        <Overline>Organizer</Overline>
        <Text style={styles.title}>My events</Text>
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={events}
          keyExtractor={(e) => e.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          refreshing={refreshing}
          onRefresh={() => { setRefreshing(true); load(); }}
          ListEmptyComponent={<Empty testID="no-org-events" icon="calendar-outline" title="No events" subtitle="Create events from the web console." />}
          renderItem={({ item }) => (
            <View style={styles.card} testID={`org-event-${item.id}`}>
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
                <Text numberOfLines={1} style={styles.evt}>{item.title}</Text>
                <Badge label={item.status} tone={item.status === "published" ? "success" : "muted"} />
              </View>
              <View style={{ flexDirection: "row", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
                {item.moderation_status ? <Badge label={`AI: ${item.moderation_status}`} tone={item.moderation_status === "approved" ? "success" : "warning"} /> : null}
                {item.is_featured ? <Badge label="featured" tone="primary" /> : null}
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
  card: { backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.lg, padding: 16, marginBottom: 12 },
  evt: { color: colors.text, fontSize: font.h3, fontWeight: "700", flex: 1, marginRight: 10 },
});
