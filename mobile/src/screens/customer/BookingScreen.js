import React, { useEffect, useState } from "react";
import { View, Text, StyleSheet } from "react-native";
import { Ionicons } from "@expo/vector-icons";
import api, { apiErr } from "../../api/client";
import { Screen, Loading, Button, Input, Card, money } from "../../components/ui";
import { colors, spacing, font } from "../../theme";

function Line({ label, value, strong, negative }) {
  return (
    <View style={styles.line}>
      <Text style={[styles.lineLabel, strong && { color: colors.text, fontWeight: "700", fontSize: font.body }]}>{label}</Text>
      <Text style={[styles.lineValue, strong && { fontSize: font.h3, fontWeight: "800" }, negative && { color: colors.success }]}>{value}</Text>
    </View>
  );
}

export default function BookingScreen({ route, navigation }) {
  const { eventId, occurrenceId, items, eventTitle } = route.params;
  const [quote, setQuote] = useState(null);
  const [coupon, setCoupon] = useState("");
  const [appliedCoupon, setAppliedCoupon] = useState(null);
  const [loading, setLoading] = useState(true);
  const [paying, setPaying] = useState(false);
  const [err, setErr] = useState("");

  const body = { event_id: eventId, occurrence_id: occurrenceId, items, coupon_code: appliedCoupon || null, use_credits: false };

  const loadQuote = async (couponCode) => {
    setLoading(true); setErr("");
    try {
      const { data } = await api.post("/bookings/quote", { ...body, coupon_code: couponCode ?? appliedCoupon ?? null });
      setQuote(data);
    } catch (e) { setErr(apiErr(e)); }
    finally { setLoading(false); }
  };

  useEffect(() => { loadQuote(null); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const applyCoupon = async () => {
    if (!coupon.trim()) return;
    setAppliedCoupon(coupon.trim());
    await loadQuote(coupon.trim());
  };

  const confirm = async () => {
    setPaying(true); setErr("");
    try {
      const { data } = await api.post("/payments/order", body);
      if (data.free || data.enabled === false) {
        const res = await api.post("/bookings", body);
        navigation.replace("BookingSuccess", { booking: res.data });
      } else {
        navigation.navigate("Payment", { order: data, bookingBody: body });
      }
    } catch (e) { setErr(apiErr(e)); }
    finally { setPaying(false); }
  };

  if (loading) return <Screen><Loading label="Calculating your total…" /></Screen>;

  return (
    <Screen scroll>
      <Text style={styles.h1}>Review & pay</Text>
      <Text style={styles.sub}>{eventTitle}</Text>
      {err ? <View style={styles.errBox}><Text style={styles.errTxt}>{err}</Text></View> : null}

      {quote ? (
        <Card style={{ marginTop: 16 }}>
          {(quote.line_items || []).map((li, i) => (
            <Line key={i} label={`${li.name} × ${li.qty}`} value={li.line_total > 0 ? money(li.line_total) : "Free"} />
          ))}
          <View style={styles.sep} />
          {quote.paid ? (
            <>
              <Line label="Subtotal" value={money(quote.subtotal)} />
              {quote.discount > 0 ? <Line label="Discount" value={`- ${money(quote.discount)}`} negative /> : null}
              {quote.convenience_fee > 0 ? <Line label="Convenience fee" value={money(quote.convenience_fee)} /> : null}
              {quote.gst > 0 ? <Line label="GST" value={money(quote.gst)} /> : null}
              {quote.credits_amount > 0 ? <Line label="Credits" value={`- ${money(quote.credits_amount)}`} negative /> : null}
              <View style={styles.sep} />
              <Line label="Total" value={money(quote.total)} strong />
              {quote.earn_points > 0 ? <Text style={styles.earn}><Ionicons name="gift-outline" size={13} color={colors.primary} /> Earn {quote.earn_points} reward points</Text> : null}
            </>
          ) : (
            <Line label="Total" value="Free" strong />
          )}
        </Card>
      ) : null}

      {quote?.paid ? (
        <View style={{ flexDirection: "row", gap: 10, marginTop: 16, alignItems: "center" }}>
          <View style={{ flex: 1 }}><Input testID="coupon-input" icon="pricetag-outline" placeholder="Coupon code" value={coupon} onChangeText={setCoupon} autoCapitalize="characters" /></View>
          <Button testID="apply-coupon" title="Apply" variant="outline" onPress={applyCoupon} style={{ paddingHorizontal: 22 }} />
        </View>
      ) : null}

      <Button testID="confirm-pay" title={quote?.paid ? `Pay ${money(quote.total)}` : "Confirm booking"} onPress={confirm} loading={paying} style={{ marginTop: 22 }} />
      <Text style={styles.note}>Secured by Razorpay. Your tickets with QR are emailed instantly.</Text>
    </Screen>
  );
}

const styles = StyleSheet.create({
  h1: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5 },
  sub: { color: colors.muted, fontSize: font.body, marginTop: 4 },
  line: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginVertical: 5 },
  lineLabel: { color: colors.muted, fontSize: font.small },
  lineValue: { color: colors.text, fontSize: font.small, fontWeight: "600" },
  sep: { height: 1, backgroundColor: colors.border, marginVertical: 10 },
  earn: { color: colors.primary, fontSize: font.small, marginTop: 10, fontWeight: "600" },
  note: { color: colors.faint, fontSize: font.tiny, textAlign: "center", marginTop: 14 },
  errBox: { backgroundColor: colors.danger + "22", borderRadius: 12, padding: 12, marginTop: 12 },
  errTxt: { color: colors.danger, fontSize: font.small },
});
