import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { Screen, Button, money } from "../../components/ui";
import { colors, font } from "../../theme";

export default function BookingSuccessScreen({ route, navigation }) {
  const b = route.params?.booking || {};
  return (
    <Screen style={{ alignItems: "center", justifyContent: "center" }}>
      <View style={styles.badge}><Ionicons name="checkmark" size={44} color="#fff" /></View>
      <Text style={styles.title}>Booking confirmed!</Text>
      <Text style={styles.sub}>{b.ticket_count || 0} ticket(s) for {b.event_title}</Text>
      {b.paid ? <Text style={styles.paid}>Paid {money(b.total)}</Text> : null}
      <Text style={styles.note}>Your QR tickets have been emailed and are available under My Tickets.</Text>
      <Button testID="go-tickets" title="View my tickets" onPress={() => navigation.navigate("TicketsTab")} style={{ marginTop: 26, alignSelf: "stretch" }} />
      <Button title="Back to discover" variant="ghost" onPress={() => navigation.navigate("DiscoverHome")} style={{ marginTop: 10, alignSelf: "stretch" }} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  badge: { width: 84, height: 84, borderRadius: 42, backgroundColor: colors.success, alignItems: "center", justifyContent: "center", marginBottom: 22 },
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800" },
  sub: { color: colors.muted, fontSize: font.body, marginTop: 8, textAlign: "center" },
  paid: { color: colors.primary, fontSize: font.h3, fontWeight: "800", marginTop: 8 },
  note: { color: colors.faint, fontSize: font.small, textAlign: "center", marginTop: 16, paddingHorizontal: 20 },
});
