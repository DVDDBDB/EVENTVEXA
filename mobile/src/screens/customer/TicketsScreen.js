import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, TouchableOpacity, StyleSheet } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { SafeAreaView } from "react-native-safe-area-context";
import api from "../../api/client";
import { Loading, Empty, Badge, Overline } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

export default function TicketsScreen({ navigation }) {
  const [tickets, setTickets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    api.get("/tickets").then((r) => setTickets(r.data.tickets || [])).catch(() => {}).finally(() => { setLoading(false); setRefreshing(false); });
  }, []);
  useEffect(() => { const un = navigation.addListener("focus", load); return un; }, [navigation, load]);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={{ padding: spacing(4), paddingBottom: 0 }}>
        <Overline>My tickets</Overline>
        <Text style={styles.title}>Your passes</Text>
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={tickets}
          keyExtractor={(t) => t.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          refreshing={refreshing}
          onRefresh={() => { setRefreshing(true); load(); }}
          ListEmptyComponent={<Empty testID="no-tickets" icon="ticket-outline" title="No tickets yet" subtitle="Book an event and your QR passes appear here." />}
          renderItem={({ item }) => (
            <TouchableOpacity testID={`ticket-${item.id}`} activeOpacity={0.85} style={styles.card} onPress={() => navigation.navigate("TicketDetail", { id: item.id })}>
              <View style={{ flex: 1 }}>
                <Text numberOfLines={1} style={styles.evt}>{item.event_title}</Text>
                <Text style={styles.meta}>{item.occurrence_label || item.show_date}</Text>
                <View style={{ flexDirection: "row", gap: 8, marginTop: 8, alignItems: "center" }}>
                  <Badge label={item.category} tone="primary" />
                  <Badge label={item.checked_in ? "used" : item.status} tone={item.checked_in ? "muted" : item.status === "valid" ? "success" : "danger"} />
                </View>
              </View>
              <Ionicons name="qr-code" size={38} color={colors.primary} />
            </TouchableOpacity>
          )}
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5, marginTop: 4 },
  card: { flexDirection: "row", alignItems: "center", backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.lg, padding: 16, marginBottom: 12, gap: 12 },
  evt: { color: colors.text, fontSize: font.h3, fontWeight: "700" },
  meta: { color: colors.muted, fontSize: font.small, marginTop: 3 },
});
