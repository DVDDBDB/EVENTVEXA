import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import api from "../../api/client";
import { Loading, Empty, Badge, Overline } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

export default function AdminEventsScreen() {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    api.get("/admin/events").then((r) => setEvents(r.data.events || [])).catch(() => {}).finally(() => { setLoading(false); setRefreshing(false); });
  }, []);
  useEffect(() => { load(); }, [load]);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={{ padding: spacing(4), paddingBottom: 0 }}>
        <Overline>Admin</Overline>
        <Text style={styles.title}>Events</Text>
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={events}
          keyExtractor={(e) => e.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          refreshing={refreshing}
          onRefresh={() => { setRefreshing(true); load(); }}
          ListEmptyComponent={<Empty icon="calendar-outline" title="No events" />}
          renderItem={({ item }) => (
            <View style={styles.card} testID={`admin-event-${item.id}`}>
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
                <Text numberOfLines={1} style={styles.evt}>{item.title}</Text>
                <Badge label={item.status} tone={item.status === "published" ? "success" : "muted"} />
              </View>
              <Text style={styles.meta}>{item.organizer_name || item.organizer_id || ""}</Text>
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
  meta: { color: colors.muted, fontSize: font.small, marginTop: 4 },
});
