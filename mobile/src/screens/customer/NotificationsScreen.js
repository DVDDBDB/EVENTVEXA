import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet, TouchableOpacity } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import api from "../../api/client";
import { Loading, Empty, Overline } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

const ICON = { booking: "ticket", reminder: "alarm", refund: "cash", approval: "checkmark-circle", waitlist: "hourglass" };

function timeAgo(iso) {
  try {
    const s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
    return `${Math.floor(s / 86400)}d ago`;
  } catch { return ""; }
}

export default function NotificationsScreen({ navigation }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data } = await api.get("/notifications");
      setItems(data.notifications || []);
      if (data.unread) { try { await api.post("/notifications/read-all"); } catch {} }
    } catch {}
    finally { setLoading(false); setRefreshing(false); }
  }, []);
  useEffect(() => { const un = navigation.addListener("focus", load); return un; }, [navigation, load]);

  const open = (n) => {
    const routes = { booking: "BookingsTab", refund: "BookingsTab", reminder: "TicketsTab", waitlist: "TicketsTab", approval: "OrgEvents" };
    const dest = routes[n.type];
    if (dest) { try { navigation.navigate(dest); } catch {} }
  };

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={{ padding: spacing(4), paddingBottom: 0 }}>
        <Overline>Alerts</Overline>
        <Text style={styles.title}>Notifications</Text>
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={items}
          keyExtractor={(n) => n.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          refreshing={refreshing}
          onRefresh={() => { setRefreshing(true); load(); }}
          ListEmptyComponent={<Empty testID="no-notifs" icon="notifications-off-outline" title="No notifications" subtitle="Reminders and ticket alerts will show up here." />}
          renderItem={({ item }) => (
            <TouchableOpacity activeOpacity={0.85} onPress={() => open(item)} style={[styles.card, !item.read && styles.unread]} testID={`notif-${item.id}`}>
              <View style={styles.iconWrap}><Ionicons name={ICON[item.type] || "notifications"} size={18} color={colors.primary} /></View>
              <View style={{ flex: 1 }}>
                <Text style={styles.notTitle}>{item.title}</Text>
                {item.body ? <Text style={styles.body}>{item.body}</Text> : null}
                <Text style={styles.time}>{timeAgo(item.created_at)}</Text>
              </View>
              {!item.read ? <View style={styles.dot} /> : <Ionicons name="chevron-forward" size={16} color={colors.faint} />}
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
  card: { flexDirection: "row", alignItems: "flex-start", gap: 12, backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.lg, padding: 14, marginBottom: 10 },
  unread: { borderColor: colors.primary + "66", backgroundColor: colors.primary + "0D" },
  iconWrap: { width: 36, height: 36, borderRadius: 18, backgroundColor: colors.primary + "1A", alignItems: "center", justifyContent: "center" },
  notTitle: { color: colors.text, fontSize: font.body, fontWeight: "700" },
  body: { color: colors.muted, fontSize: font.small, marginTop: 3, lineHeight: 19 },
  time: { color: colors.faint, fontSize: font.tiny, marginTop: 6 },
  dot: { width: 9, height: 9, borderRadius: 5, backgroundColor: colors.primary, marginTop: 4 },
});
