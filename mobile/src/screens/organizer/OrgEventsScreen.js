import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet, TouchableOpacity } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import api from "../../api/client";
import { Loading, Empty, Badge, Overline } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

export default function OrgEventsScreen({ navigation }) {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    api.get("/organizer/events").then((r) => setEvents(r.data.events || [])).catch(() => {}).finally(() => { setLoading(false); setRefreshing(false); });
  }, []);
  useEffect(() => { const un = navigation.addListener("focus", load); return un; }, [navigation, load]);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={styles.header}>
        <View>
          <Overline>Organizer</Overline>
          <Text style={styles.title}>My events</Text>
        </View>
        <TouchableOpacity testID="new-event-btn" style={styles.newBtn} onPress={() => navigation.navigate("OrgEventEditor", {})}>
          <Ionicons name="add" size={18} color="#fff" />
          <Text style={styles.newTxt}>New</Text>
        </TouchableOpacity>
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={events}
          keyExtractor={(e) => e.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          refreshing={refreshing}
          onRefresh={() => { setRefreshing(true); load(); }}
          ListEmptyComponent={<Empty testID="no-org-events" icon="calendar-outline" title="No events yet" subtitle="Tap New to create your first event." />}
          renderItem={({ item }) => (
            <TouchableOpacity activeOpacity={0.85} style={styles.card} testID={`org-event-${item.id}`} onPress={() => navigation.navigate("OrgEventEditor", { eventId: item.id })}>
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
                <Text numberOfLines={1} style={styles.evt}>{item.title}</Text>
                <Badge label={item.status} tone={item.status === "published" ? "success" : "muted"} />
              </View>
              <Text style={styles.meta}>{(item.cities || []).join(", ") || "No cities"} · {item.occurrence_count || 0} show(s) · {item.sold || 0} sold</Text>
              <View style={{ flexDirection: "row", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
                {item.moderation_status ? <Badge label={`AI: ${item.moderation_status}`} tone={item.moderation_status === "approved" ? "success" : "warning"} /> : null}
                {item.is_featured ? <Badge label="featured" tone="primary" /> : null}
              </View>
            </TouchableOpacity>
          )}
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  header: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", padding: spacing(4), paddingBottom: 0 },
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5, marginTop: 4 },
  newBtn: { flexDirection: "row", alignItems: "center", gap: 4, backgroundColor: colors.primary, borderRadius: radius.pill, paddingHorizontal: 16, paddingVertical: 10 },
  newTxt: { color: "#fff", fontWeight: "700", fontSize: font.small },
  card: { backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.lg, padding: 16, marginBottom: 12 },
  evt: { color: colors.text, fontSize: font.h3, fontWeight: "700", flex: 1, marginRight: 10 },
  meta: { color: colors.muted, fontSize: font.small, marginTop: 4 },
});
