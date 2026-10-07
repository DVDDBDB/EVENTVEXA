import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet, TextInput } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import api from "../../api/client";
import EventCard from "../../components/EventCard";
import { Chip, Loading, Empty, Overline } from "../../components/ui";
import { useAutoRefresh } from "../../hooks/useAutoRefresh";
import { colors, spacing, font, radius } from "../../theme";

export default function DiscoverScreen({ navigation }) {
  const [events, setEvents] = useState([]);
  const [cities, setCities] = useState([]);
  const [city, setCity] = useState("all");
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const params = {};
      if (city && city !== "all") params.city = city;
      if (q.trim()) params.q = q.trim();
      const [ev, ci] = await Promise.all([
        api.get("/events", { params }),
        cities.length ? Promise.resolve({ data: cities }) : api.get("/cities"),
      ]);
      setEvents(ev.data.events || []);
      if (!cities.length) setCities(ci.data || []);
    } catch {}
    finally { setLoading(false); }
  }, [city, q, cities.length]);

  const { refreshing, onRefresh } = useAutoRefresh(load);
  useEffect(() => { load(); }, [city]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={styles.header}>
        <Overline>Discover</Overline>
        <Text style={styles.title}>What's happening</Text>
        <View style={styles.search}>
          <Ionicons name="search" size={18} color={colors.faint} />
          <TextInput
            testID="discover-search"
            style={styles.searchInput}
            placeholder="Search events, artists, tags…"
            placeholderTextColor={colors.faint}
            value={q}
            onChangeText={setQ}
            returnKeyType="search"
            onSubmitEditing={load}
          />
        </View>
        <FlatList
          horizontal
          data={[{ name: "all" }, ...cities]}
          keyExtractor={(c) => c.name}
          showsHorizontalScrollIndicator={false}
          style={{ marginTop: 12, marginHorizontal: -spacing(4), paddingHorizontal: spacing(4) }}
          renderItem={({ item }) => (
            <Chip testID={`city-${item.name}`} label={item.name === "all" ? "All cities" : item.name} active={city === item.name} onPress={() => setCity(item.name)} />
          )}
        />
      </View>

      {loading ? <Loading /> : (
        <FlatList
          data={events}
          keyExtractor={(e) => e.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          onRefresh={onRefresh}
          refreshing={refreshing}
          ListEmptyComponent={<Empty testID="no-events" icon="calendar-outline" title="No events found" subtitle="Try a different city or search." />}
          renderItem={({ item }) => (
            <EventCard testID={`event-${item.id}`} event={item} onPress={() => navigation.navigate("EventDetail", { id: item.id, title: item.title })} />
          )}
        />
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.bg },
  header: { paddingHorizontal: spacing(4), paddingTop: spacing(2) },
  title: { color: colors.text, fontSize: font.h1, fontWeight: "800", letterSpacing: -0.5, marginTop: 4, marginBottom: 14 },
  search: { flexDirection: "row", alignItems: "center", gap: 10, backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, paddingHorizontal: 14, height: 48 },
  searchInput: { flex: 1, color: colors.text, fontSize: font.body, height: "100%" },
});
