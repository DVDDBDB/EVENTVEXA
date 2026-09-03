import React, { useEffect, useState } from "react";
import { View, Text, StyleSheet } from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import api from "../../api/client";
import { Screen, Loading, Badge } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

function Row({ icon, label, value }) {
  return (
    <View style={styles.row}>
      <Ionicons name={icon} size={16} color={colors.primary} />
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={styles.rowValue}>{value}</Text>
    </View>
  );
}

export default function TicketDetailScreen({ route }) {
  const { id } = route.params;
  const [t, setT] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => { api.get(`/tickets/${id}`).then((r) => setT(r.data)).finally(() => setLoading(false)); }, [id]);

  if (loading) return <Screen><Loading /></Screen>;
  if (!t) return <Screen><Text style={{ color: colors.text }}>Ticket not found.</Text></Screen>;

  return (
    <Screen scroll>
      <Text style={styles.title}>{t.event_title}</Text>
      <Text style={styles.sub}>{t.occurrence_label || t.show_date}</Text>

      <View style={styles.qrCard}>
        {t.qr ? <Image source={{ uri: t.qr }} style={styles.qr} contentFit="contain" /> : <Ionicons name="qr-code" size={120} color={colors.text} />}
        <Text style={styles.code}>{t.code}</Text>
        <Badge label={t.checked_in ? "used" : t.status} tone={t.checked_in ? "muted" : t.status === "valid" ? "success" : "danger"} />
      </View>

      <View style={styles.infoCard}>
        <Row icon="pricetag-outline" label="Category" value={t.category} />
        <Row icon="calendar-outline" label="When" value={`${t.show_date || ""}${t.show_time ? ` · ${t.show_time}` : ""}`} />
        <Row icon="location-outline" label="Where" value={`${t.venue || ""}${t.city ? `, ${t.city}` : ""}`} />
        {t.holder_name ? <Row icon="person-outline" label="Holder" value={t.holder_name} /> : null}
      </View>

      {t.access_checkpoints?.length ? (
        <View style={styles.infoCard}>
          <Text style={styles.accTitle}>Access</Text>
          {t.access_checkpoints.map((a, i) => (
            <View key={i} style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 }}>
              <Ionicons name="checkmark-circle" size={16} color={colors.success} /><Text style={{ color: colors.muted }}>{a}</Text>
            </View>
          ))}
        </View>
      ) : null}
      <Text style={styles.note}>Show this QR at the entry gate. Screenshot recommended for offline access.</Text>
    </Screen>
  );
}

const styles = StyleSheet.create({
  title: { color: colors.text, fontSize: font.h2, fontWeight: "800" },
  sub: { color: colors.muted, fontSize: font.body, marginTop: 4, marginBottom: 18 },
  qrCard: { backgroundColor: "#fff", borderRadius: radius.xl, padding: 24, alignItems: "center", gap: 12 },
  qr: { width: 220, height: 220 },
  code: { color: "#0A0A0B", fontSize: font.h3, fontWeight: "800", letterSpacing: 2 },
  infoCard: { backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.lg, padding: 16, marginTop: 14 },
  row: { flexDirection: "row", alignItems: "center", gap: 8, marginVertical: 5 },
  rowLabel: { color: colors.muted, fontSize: font.small, width: 74 },
  rowValue: { color: colors.text, fontSize: font.small, fontWeight: "600", flex: 1, textAlign: "right" },
  accTitle: { color: colors.text, fontWeight: "700", fontSize: font.body },
  note: { color: colors.faint, fontSize: font.tiny, textAlign: "center", marginTop: 16 },
});
