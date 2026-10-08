import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import api from "../../api/client";
import { Loading, Empty, Badge, Chip, Overline, money } from "../../components/ui";
import { useAutoRefresh } from "../../hooks/useAutoRefresh";
import { colors, spacing, font, radius } from "../../theme";

const GROUPS = ["upcoming", "completed", "cancelled", "refunded"];

export default function BookingsScreen() {
  const [bookings, setBookings] = useState([]);
  const [group, setGroup] = useState("upcoming");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    return api.get("/bookings").then((r) => setBookings(r.data.bookings || [])).catch(() => {}).finally(() => setLoading(false));
  }, []);
  const { refreshing, onRefresh } = useAutoRefresh(load);

  const filtered = bookings.filter((b) => b.group === group);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={{ padding: spacing(4), paddingBottom: 0 }}>
        <Overline>Orders</Overline>
        <Text style={styles.title}>My bookings</Text>
        <FlatList horizontal data={GROUPS} keyExtractor={(g) => g} showsHorizontalScrollIndicator={false} style={{ marginTop: 12 }}
          renderItem={({ item }) => <Chip label={item} active={group === item} onPress={() => setGroup(item)} />} />
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={filtered}
          keyExtractor={(b) => b.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          refreshing={refreshing}
          onRefresh={onRefresh}
          ListEmptyComponent={<Empty testID="no-bookings" icon="receipt-outline" title={`No ${group} bookings`} />}
          renderItem={({ item }) => (
            <View style={styles.card} testID={`booking-${item.id}`}>
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
                <Text numberOfLines={1} style={styles.evt}>{item.event_title}</Text>
                <Badge
                  label={item.event_status_label || item.status}
                  tone={item.event_lifecycle_status === "cancelled" ? "danger" : item.status === "confirmed" ? "success" : item.status === "refunded" ? "warning" : "muted"}
                />
              </View>
              <Text style={styles.meta}>{item.occurrence_label || item.show_date}</Text>
              <Text style={styles.meta}>Booking ID: {item.id}</Text>
              <Text style={styles.meta}>
                Ticket type: {(item.line_items || []).map((line) => line.name).join(", ") || "—"}
              </Text>
              <View style={styles.foot}>
                <Text style={styles.count}>{item.ticket_count} ticket(s)</Text>
                <Text style={styles.total}>{item.paid ? money(item.total) : "Free"}</Text>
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
  foot: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginTop: 12 },
  count: { color: colors.muted, fontSize: font.small },
  total: { color: colors.primary, fontSize: font.h3, fontWeight: "800" },
});
