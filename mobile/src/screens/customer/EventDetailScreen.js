import React, { useEffect, useState } from "react";
import { View, Text, StyleSheet, TouchableOpacity } from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import api from "../../api/client";
import { Screen, Loading, Button, Badge, Chip, money } from "../../components/ui";
import { useAutoRefresh } from "../../hooks/useAutoRefresh";
import { colors, spacing, font, radius } from "../../theme";

function catPrice(c) { return c.price || 0; }

export default function EventDetailScreen({ route, navigation }) {
  const { id } = route.params;
  const [ev, setEv] = useState(null);
  const [occId, setOccId] = useState(null);
  const [qty, setQty] = useState({}); // category_id -> qty
  const [loading, setLoading] = useState(true);

  const load = () => api.get(`/events/${id}`).then((r) => {
    setEv(r.data);
    const occs = r.data.occurrences || [];
    setOccId((prev) => prev || occs[0]?.id || null);
  }).catch(() => {}).finally(() => setLoading(false));
  const { refreshing, onRefresh } = useAutoRefresh(load);

  if (loading) return <Screen><Loading /></Screen>;
  if (!ev) return <Screen><Text style={{ color: colors.text }}>Event not found.</Text></Screen>;

  const occ = (ev.occurrences || []).find((o) => o.id === occId) || (ev.occurrences || [])[0];
  const categories = occ?.ticket_categories || [];
  const img = ev.cover || ev.banner || (ev.gallery && ev.gallery[0]);
  const unavailableStatus = ev.customer_status === "cancelled" || occ?.availability === "cancelled"
    ? "cancelled"
    : ev.customer_status === "ended" || occ?.availability === "ended"
      ? "ended"
      : null;
  const closed = ev.closed?.tickets || !!unavailableStatus;

  const items = Object.entries(qty).filter(([, q]) => q > 0).map(([category_id, q]) => ({ category_id, qty: q }));
  const total = categories.reduce((s, c) => s + catPrice(c) * (qty[c.id] || 0), 0);
  const step = (cid, d) => setQty((p) => ({ ...p, [cid]: Math.max(0, (p[cid] || 0) + d) }));

  const proceed = () => {
    if (unavailableStatus) return;
    navigation.navigate("Booking", { eventId: ev.id, occurrenceId: occ.id, items, eventTitle: ev.title });
  };

  return (
    <Screen scroll style={{ padding: 0 }} refreshing={refreshing} onRefresh={onRefresh}>
      <View style={{ position: "relative" }}>
        {img ? <Image source={{ uri: img }} style={styles.hero} contentFit="cover" /> : <View style={[styles.hero, { alignItems: "center", justifyContent: "center" }]}><Ionicons name="image-outline" size={40} color={colors.faint} /></View>}
        <TouchableOpacity style={styles.back} onPress={() => navigation.goBack()}>
          <Ionicons name="chevron-back" size={22} color="#fff" />
        </TouchableOpacity>
      </View>

      <View style={{ padding: spacing(4) }}>
        <Text style={styles.title}>{ev.title}</Text>
        <View style={{ flexDirection: "row", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
          {ev.genre ? <Badge label={ev.genre} tone="primary" /> : null}
          {ev.rating?.count ? <Badge label={`★ ${ev.rating.average} (${ev.rating.count})`} tone="warning" /> : null}
          {unavailableStatus ? <Badge label={unavailableStatus === "cancelled" ? "Event cancelled" : "Event ended"} tone="danger" /> : null}
          {!unavailableStatus && closed ? <Badge label="Sales closed" tone="danger" /> : null}
        </View>
        {ev.organizer_name ? <Text style={styles.by}>By {ev.organizer_name}</Text> : null}

        {unavailableStatus ? (
          <View style={styles.statusBox} testID="event-unavailable-status">
            <Text style={styles.statusTitle}>{unavailableStatus === "cancelled" ? "Event Cancelled" : "Event ended"}</Text>
            <Text style={styles.statusText}>
              {unavailableStatus === "cancelled"
                ? "This event is no longer accepting bookings."
                : "This event has finished and is no longer accepting bookings."}
            </Text>
          </View>
        ) : null}

        {ev.description ? <Text style={styles.desc}>{ev.description}</Text> : null}

        {ev.occurrences?.length > 1 ? (
          <>
            <Text style={styles.section}>Select show</Text>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              {ev.occurrences.map((o) => (
                <Chip key={o.id} label={o.label || `${o.city || ""} · ${o.date || ""}`} active={o.id === occId} onPress={() => { setOccId(o.id); setQty({}); }} />
              ))}
            </View>
          </>
        ) : null}

        {occ ? (
          <View style={styles.occBox}>
            <Row icon="calendar-outline" text={`${occ.date || "TBA"}${occ.time ? ` · ${occ.time}` : ""}`} />
            <Row icon="location-outline" text={`${occ.venue || ""}${occ.city ? `, ${occ.city}` : ""}`} />
          </View>
        ) : null}

        <Text style={styles.section}>Tickets</Text>
        {categories.length === 0 ? <Text style={{ color: colors.muted }}>No tickets available for this show.</Text> : categories.map((c) => {
          const avail = (c.quantity || 0) - (c.sold || 0);
          const soldOut = avail <= 0;
          return (
            <View key={c.id} style={styles.catRow} testID={`cat-${c.id}`}>
              <View style={{ flex: 1 }}>
                <Text style={styles.catName}>{c.name}</Text>
                <Text style={styles.catPrice}>{catPrice(c) > 0 ? money(catPrice(c)) : "Free"}{soldOut ? " · Sold out" : avail < 10 ? ` · ${avail} left` : ""}</Text>
              </View>
              {soldOut || closed ? <Badge label={soldOut ? "Sold out" : "Closed"} tone="danger" /> : (
                <View style={styles.stepper}>
                  <TouchableOpacity testID={`minus-${c.id}`} onPress={() => step(c.id, -1)} style={styles.stepBtn}><Ionicons name="remove" size={18} color={colors.text} /></TouchableOpacity>
                  <Text style={styles.qty}>{qty[c.id] || 0}</Text>
                  <TouchableOpacity testID={`plus-${c.id}`} onPress={() => step(c.id, 1)} style={styles.stepBtn}><Ionicons name="add" size={18} color={colors.text} /></TouchableOpacity>
                </View>
              )}
            </View>
          );
        })}
      </View>

      {items.length > 0 && !closed ? (
        <View style={styles.footer}>
          <View>
            <Text style={{ color: colors.muted, fontSize: font.tiny }}>Total</Text>
            <Text style={{ color: colors.text, fontSize: font.h3, fontWeight: "800" }}>{total > 0 ? money(total) : "Free"}</Text>
          </View>
          <Button testID="proceed-book" title="Proceed to book" onPress={proceed} style={{ flex: 1, marginLeft: 16 }} />
        </View>
      ) : null}
    </Screen>
  );
}

function Row({ icon, text }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 10, marginBottom: 6 }}>
      <Ionicons name={icon} size={16} color={colors.primary} />
      <Text style={{ color: colors.muted, fontSize: font.body, flex: 1 }}>{text}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  hero: { width: "100%", height: 240, backgroundColor: colors.cardAlt },
  back: { position: "absolute", top: 44, left: 16, width: 38, height: 38, borderRadius: 19, backgroundColor: "#00000088", alignItems: "center", justifyContent: "center" },
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5 },
  by: { color: colors.muted, fontSize: font.small, marginTop: 8 },
  desc: { color: colors.muted, fontSize: font.body, lineHeight: 22, marginTop: 14 },
  section: { color: colors.text, fontSize: font.h3, fontWeight: "700", marginTop: 22, marginBottom: 12 },
  occBox: { backgroundColor: colors.card, borderRadius: radius.lg, borderWidth: 1, borderColor: colors.border, padding: 14, marginTop: 16 },
  statusBox: { backgroundColor: colors.danger + "22", borderColor: colors.danger + "66", borderWidth: 1, borderRadius: radius.md, padding: 14, marginTop: 16 },
  statusTitle: { color: colors.danger, fontSize: font.body, fontWeight: "800" },
  statusText: { color: colors.muted, fontSize: font.small, lineHeight: 19, marginTop: 4 },
  catRow: { flexDirection: "row", alignItems: "center", backgroundColor: colors.card, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, padding: 14, marginBottom: 10 },
  catName: { color: colors.text, fontSize: font.body, fontWeight: "600" },
  catPrice: { color: colors.muted, fontSize: font.small, marginTop: 3 },
  stepper: { flexDirection: "row", alignItems: "center", gap: 14 },
  stepBtn: { width: 34, height: 34, borderRadius: 17, backgroundColor: colors.cardAlt, alignItems: "center", justifyContent: "center" },
  qty: { color: colors.text, fontSize: font.body, fontWeight: "700", minWidth: 18, textAlign: "center" },
  footer: { flexDirection: "row", alignItems: "center", padding: spacing(4), borderTopWidth: 1, borderTopColor: colors.border, backgroundColor: colors.surface },
});
