import React from "react";
import { View, Text, TouchableOpacity, StyleSheet } from "react-native";
import { Image } from "expo-image";
import { Ionicons } from "@expo/vector-icons";
import { colors, radius, font } from "../theme";
import { money } from "./ui";

export default function EventCard({ event, onPress, testID }) {
  const img = event.cover || event.banner || (event.gallery && event.gallery[0]);
  const city = event.city || (Array.isArray(event.cities) ? event.cities[0] : null);
  const price = event.min_price;
  return (
    <TouchableOpacity testID={testID} activeOpacity={0.9} onPress={onPress} style={styles.card}>
      <View style={styles.imgWrap}>
        {img ? (
          <Image source={{ uri: img }} style={styles.img} contentFit="cover" transition={200} />
        ) : (
          <View style={[styles.img, styles.imgFallback]}>
            <Ionicons name="calendar" size={30} color={colors.faint} />
          </View>
        )}
        {event.is_featured ? (
          <View style={styles.featured}><Text style={styles.featuredTxt}>FEATURED</Text></View>
        ) : null}
      </View>
      <View style={{ padding: 12 }}>
        <Text numberOfLines={1} style={styles.title}>{event.title}</Text>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 6, marginTop: 4 }}>
          <Ionicons name="location-outline" size={13} color={colors.muted} />
          <Text numberOfLines={1} style={styles.meta}>{city || "Multiple cities"}{event.date ? ` · ${event.date}` : ""}</Text>
        </View>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginTop: 8 }}>
          {event.genre ? <Text style={styles.genre}>{event.genre}</Text> : <View />}
          <Text style={styles.price}>{price > 0 ? `from ${money(price)}` : "Free"}</Text>
        </View>
      </View>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: colors.card, borderRadius: radius.lg, borderWidth: 1, borderColor: colors.border, overflow: "hidden", marginBottom: 14 },
  imgWrap: { position: "relative" },
  img: { width: "100%", height: 150, backgroundColor: colors.cardAlt },
  imgFallback: { alignItems: "center", justifyContent: "center" },
  featured: { position: "absolute", top: 10, left: 10, backgroundColor: colors.primary, borderRadius: radius.pill, paddingHorizontal: 10, paddingVertical: 3 },
  featuredTxt: { color: "#fff", fontSize: font.tiny, fontWeight: "800", letterSpacing: 0.5 },
  title: { color: colors.text, fontSize: font.h3, fontWeight: "700" },
  meta: { color: colors.muted, fontSize: font.small, flex: 1 },
  genre: { color: colors.muted, fontSize: font.tiny, fontWeight: "600", textTransform: "uppercase", letterSpacing: 0.5 },
  price: { color: colors.primary, fontSize: font.body, fontWeight: "800" },
});
