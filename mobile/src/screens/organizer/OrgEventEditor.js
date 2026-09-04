import React, { useEffect, useState, useCallback } from "react";
import { View, Text, StyleSheet, TouchableOpacity, Switch, Alert, ActivityIndicator } from "react-native";
import { Image } from "expo-image";
import * as ImagePicker from "expo-image-picker";
import { Ionicons } from "@expo/vector-icons";
import api, { apiErr } from "../../api/client";
import { API_URL } from "../../config";
import { Screen, Loading, Button, Input, Card, Chip, Badge, H2, Muted } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

const blankCat = () => ({ name: "", price: "", quantity: "" });
const blankOcc = () => ({ city: "", venue: "", date: "", time: "19:00", is_free: false, ticket_categories: [blankCat()] });

function Label({ children }) { return <Text style={styles.label}>{children}</Text>; }

export default function OrgEventEditor({ route, navigation }) {
  const eventId = route.params?.eventId;
  const [id, setId] = useState(eventId || null);
  const [status, setStatus] = useState("draft");
  const [genres, setGenres] = useState([]);
  const [loading, setLoading] = useState(!!eventId);
  const [saving, setSaving] = useState(false);
  const [busyPub, setBusyPub] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [galUploading, setGalUploading] = useState(false);
  const [form, setForm] = useState({ title: "", description: "", genre: "", banner: "", gallery: [], occurrences: [blankOcc()] });
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const pickBanner = async () => {
    const perm = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) { Alert.alert("Permission needed", "Allow photo access to pick a banner image."); return; }
    const res = await ImagePicker.launchImageLibraryAsync({ quality: 0.8, allowsEditing: true, aspect: [16, 9] });
    if (res.canceled || !res.assets?.length) return;
    const asset = res.assets[0];
    setUploading(true);
    try {
      const name = asset.fileName || `banner_${Date.now()}.jpg`;
      const type = asset.mimeType || "image/jpeg";
      const fd = new FormData();
      fd.append("file", { uri: asset.uri, name, type });
      const { data } = await api.post("/media/upload", fd, { headers: { "Content-Type": "multipart/form-data" }, timeout: 120000 });
      const url = String(data.url || "").startsWith("http") ? data.url : `${API_URL}${data.url}`;
      set("banner", url);
    } catch (e) { Alert.alert("Upload failed", apiErr(e)); }
    finally { setUploading(false); }
  };

  const pickGallery = async () => {
    const perm = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) { Alert.alert("Permission needed", "Allow photo access to add gallery images."); return; }
    const res = await ImagePicker.launchImageLibraryAsync({ allowsMultipleSelection: true, selectionLimit: 8, quality: 0.8 });
    if (res.canceled || !res.assets?.length) return;
    setGalUploading(true);
    try {
      const urls = [];
      for (const asset of res.assets) {
        const fd = new FormData();
        fd.append("file", { uri: asset.uri, name: asset.fileName || `img_${Date.now()}.jpg`, type: asset.mimeType || "image/jpeg" });
        const { data } = await api.post("/media/upload", fd, { headers: { "Content-Type": "multipart/form-data" }, timeout: 120000 });
        urls.push(String(data.url || "").startsWith("http") ? data.url : `${API_URL}${data.url}`);
      }
      setForm((f) => ({ ...f, gallery: [...f.gallery, ...urls] }));
    } catch (e) { Alert.alert("Upload failed", apiErr(e)); }
    finally { setGalUploading(false); }
  };

  const removeGalleryItem = (i) => setForm((f) => ({ ...f, gallery: f.gallery.filter((_, x) => x !== i) }));

  useEffect(() => {
    api.get("/genres").then((r) => setGenres(r.data || [])).catch(() => {});
  }, []);

  useEffect(() => {
    if (!eventId) return;
    api.get(`/organizer/events/${eventId}`).then((r) => {
      const e = r.data;
      setStatus(e.status || "draft");
      setForm({
        title: e.title || "", description: e.description || "", genre: e.genre || "", banner: e.banner || "",
        gallery: (e.gallery || []).map((g) => (typeof g === "string" ? g : (g && g.url ? (String(g.url).startsWith("http") ? g.url : `${API_URL}${g.url}`) : null))).filter(Boolean),
        occurrences: (e.occurrences || []).map((o) => ({
          id: o.id, city: o.city || "", venue: o.venue || "", date: o.date || "", time: o.time || "19:00",
          is_free: !!o.is_free,
          ticket_categories: (o.ticket_categories || []).map((c) => ({ id: c.id, name: c.name || "", price: String(c.price ?? ""), quantity: String(c.quantity ?? "") })),
        })),
      });
    }).catch((e) => Alert.alert("Error", apiErr(e))).finally(() => setLoading(false));
  }, [eventId]);

  const setOcc = (i, patch) => setForm((f) => { const occ = [...f.occurrences]; occ[i] = { ...occ[i], ...patch }; return { ...f, occurrences: occ }; });
  const addOcc = () => setForm((f) => ({ ...f, occurrences: [...f.occurrences, blankOcc()] }));
  const removeOcc = (i) => setForm((f) => ({ ...f, occurrences: f.occurrences.filter((_, x) => x !== i) }));
  const setCat = (oi, ci, patch) => setForm((f) => { const occ = [...f.occurrences]; const cats = [...occ[oi].ticket_categories]; cats[ci] = { ...cats[ci], ...patch }; occ[oi] = { ...occ[oi], ticket_categories: cats }; return { ...f, occurrences: occ }; });
  const addCat = (oi) => setForm((f) => { const occ = [...f.occurrences]; occ[oi] = { ...occ[oi], ticket_categories: [...occ[oi].ticket_categories, blankCat()] }; return { ...f, occurrences: occ }; });
  const removeCat = (oi, ci) => setForm((f) => { const occ = [...f.occurrences]; occ[oi] = { ...occ[oi], ticket_categories: occ[oi].ticket_categories.filter((_, x) => x !== ci) }; return { ...f, occurrences: occ }; });

  const buildPayload = () => ({
    title: form.title.trim() || "Untitled Event",
    description: form.description,
    genre: form.genre || null,
    banner: form.banner.trim() || null,
    gallery: form.gallery,
    occurrences: form.occurrences.map((o) => ({
      id: o.id, city: o.city.trim(), venue: o.venue.trim(), date: o.date.trim(), time: o.time.trim() || "19:00",
      mode: "public", is_free: o.is_free, requires_payment: !o.is_free,
      ticket_categories: o.is_free ? [] : o.ticket_categories
        .filter((c) => c.name.trim())
        .map((c) => ({ id: c.id, name: c.name.trim(), price: Number(c.price) || 0, quantity: Number(c.quantity) || 0 })),
    })),
  });

  const save = useCallback(async () => {
    if (!form.title.trim()) { Alert.alert("Missing title", "Please give your event a title."); return; }
    setSaving(true);
    try {
      const payload = buildPayload();
      let res;
      if (id) res = await api.put(`/organizer/events/${id}`, payload);
      else res = await api.post("/organizer/events", payload);
      const saved = res.data;
      setId(saved.id);
      setStatus(saved.status || "draft");
      navigation.setParams({ eventId: saved.id });
      Alert.alert("Saved", "Your event draft has been saved.");
    } catch (e) { Alert.alert("Could not save", apiErr(e)); }
    finally { setSaving(false); }
  }, [form, id]); // eslint-disable-line react-hooks/exhaustive-deps

  const publish = async () => {
    if (!id) { Alert.alert("Save first", "Save the event before publishing."); return; }
    setBusyPub(true);
    try {
      const { data } = await api.post(`/organizer/events/${id}/publish`);
      setStatus(data.status || "published");
      Alert.alert("Published", data.message || "Event is live!");
    } catch (e) { Alert.alert("Cannot publish", apiErr(e)); }
    finally { setBusyPub(false); }
  };

  const unpublish = async () => {
    setBusyPub(true);
    try { const { data } = await api.post(`/organizer/events/${id}/unpublish`); setStatus(data.status || "unpublished"); }
    catch (e) { Alert.alert("Error", apiErr(e)); }
    finally { setBusyPub(false); }
  };

  if (loading) return <Screen><Loading /></Screen>;

  return (
    <Screen scroll>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
        <H2>{id ? "Edit event" : "New event"}</H2>
        <Badge label={status} tone={status === "published" ? "success" : "muted"} />
      </View>

      <Label>Title</Label>
      <Input testID="ev-title" placeholder="Event title" value={form.title} onChangeText={(v) => set("title", v)} autoCapitalize="sentences" />
      <Label>Description</Label>
      <Input testID="ev-desc" placeholder="What's this event about?" value={form.description} onChangeText={(v) => set("description", v)} autoCapitalize="sentences" />
      <Label>Banner image</Label>
      {form.banner ? <Image source={{ uri: form.banner }} style={styles.bannerPreview} contentFit="cover" /> : null}
      <View style={{ flexDirection: "row", gap: 10, alignItems: "flex-start" }}>
        <View style={{ flex: 1 }}><Input testID="ev-banner" placeholder="Paste URL or upload →" value={form.banner} onChangeText={(v) => set("banner", v)} /></View>
        <Button testID="ev-banner-upload" title={uploading ? "" : "Upload"} loading={uploading} variant="outline" icon="image-outline" onPress={pickBanner} style={{ paddingHorizontal: 16, height: 52 }} />
      </View>

      <Label>Photo gallery</Label>
      <View style={styles.galGrid}>
        {form.gallery.map((g, i) => (
          <View key={i} style={styles.galItem} testID={`gallery-${i}`}>
            <Image source={{ uri: g }} style={styles.galImg} contentFit="cover" />
            <TouchableOpacity style={styles.galRemove} onPress={() => removeGalleryItem(i)} testID={`gallery-remove-${i}`}>
              <Ionicons name="close" size={14} color="#fff" />
            </TouchableOpacity>
          </View>
        ))}
        <TouchableOpacity testID="add-gallery" style={styles.galAdd} onPress={pickGallery} disabled={galUploading}>
          {galUploading ? <ActivityIndicator color={colors.primary} /> : <Ionicons name="add" size={26} color={colors.faint} />}
        </TouchableOpacity>
      </View>

      <Label>Genre</Label>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        {genres.map((g) => <Chip key={g.id || g.name} label={g.name} active={form.genre === g.name} onPress={() => set("genre", g.name)} />)}
      </View>

      <View style={styles.divider} />
      <H2>Shows</H2>
      <Muted style={{ marginTop: 2, marginBottom: 8 }}>Each show is a date + venue + city with its own tickets.</Muted>

      {form.occurrences.map((o, oi) => (
        <Card key={oi} style={{ marginBottom: 14 }} testID={`occ-${oi}`}>
          <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
            <Text style={styles.occTitle}>Show {oi + 1}</Text>
            {form.occurrences.length > 1 ? (
              <TouchableOpacity testID={`remove-occ-${oi}`} onPress={() => removeOcc(oi)}><Ionicons name="trash-outline" size={18} color={colors.danger} /></TouchableOpacity>
            ) : null}
          </View>
          <View style={{ gap: 10, marginTop: 10 }}>
            <Input testID={`occ-city-${oi}`} icon="location-outline" placeholder="City" value={o.city} onChangeText={(v) => setOcc(oi, { city: v })} autoCapitalize="words" />
            <Input testID={`occ-venue-${oi}`} icon="business-outline" placeholder="Venue" value={o.venue} onChangeText={(v) => setOcc(oi, { venue: v })} autoCapitalize="words" />
            <View style={{ flexDirection: "row", gap: 10 }}>
              <View style={{ flex: 1 }}><Input testID={`occ-date-${oi}`} placeholder="Date YYYY-MM-DD" value={o.date} onChangeText={(v) => setOcc(oi, { date: v })} /></View>
              <View style={{ flex: 1 }}><Input testID={`occ-time-${oi}`} placeholder="Time HH:MM" value={o.time} onChangeText={(v) => setOcc(oi, { time: v })} /></View>
            </View>
            <View style={styles.switchRow}>
              <Text style={{ color: colors.text, fontSize: font.body }}>Free show (no tickets)</Text>
              <Switch value={o.is_free} onValueChange={(v) => setOcc(oi, { is_free: v })} trackColor={{ true: colors.primary, false: colors.border }} thumbColor="#fff" testID={`occ-free-${oi}`} />
            </View>

            {!o.is_free ? (
              <View>
                <Text style={styles.catHdr}>Ticket categories</Text>
                {o.ticket_categories.map((c, ci) => (
                  <View key={ci} style={styles.catRow} testID={`cat-${oi}-${ci}`}>
                    <View style={{ flex: 2 }}><Input testID={`cat-name-${oi}-${ci}`} placeholder="Name (e.g. VIP)" value={c.name} onChangeText={(v) => setCat(oi, ci, { name: v })} autoCapitalize="words" /></View>
                    <View style={{ flex: 1 }}><Input testID={`cat-price-${oi}-${ci}`} placeholder="₹" value={c.price} onChangeText={(v) => setCat(oi, ci, { price: v })} keyboardType="numeric" /></View>
                    <View style={{ flex: 1 }}><Input testID={`cat-qty-${oi}-${ci}`} placeholder="Qty" value={c.quantity} onChangeText={(v) => setCat(oi, ci, { quantity: v })} keyboardType="numeric" /></View>
                    {o.ticket_categories.length > 1 ? (
                      <TouchableOpacity onPress={() => removeCat(oi, ci)} style={{ padding: 4 }}><Ionicons name="close-circle" size={20} color={colors.faint} /></TouchableOpacity>
                    ) : null}
                  </View>
                ))}
                <TouchableOpacity testID={`add-cat-${oi}`} onPress={() => addCat(oi)} style={styles.addLink}>
                  <Ionicons name="add-circle-outline" size={18} color={colors.primary} /><Text style={styles.addTxt}>Add category</Text>
                </TouchableOpacity>
              </View>
            ) : null}
          </View>
        </Card>
      ))}

      <TouchableOpacity testID="add-occ" onPress={addOcc} style={styles.addOcc}>
        <Ionicons name="add" size={18} color={colors.primary} /><Text style={styles.addTxt}>Add another show</Text>
      </TouchableOpacity>

      <Button testID="ev-save" title={id ? "Save changes" : "Save draft"} onPress={save} loading={saving} style={{ marginTop: 22 }} />
      {id && status !== "published" ? <Button testID="ev-publish" title="Publish event" variant="outline" icon="rocket-outline" onPress={publish} loading={busyPub} style={{ marginTop: 12 }} /> : null}
      {id && status === "published" ? <Button testID="ev-unpublish" title="Unpublish" variant="outline" onPress={unpublish} loading={busyPub} style={{ marginTop: 12 }} /> : null}
      <Text style={styles.note}>Publishing runs an AI safety review and requires a banner, date, city and at least one ticket per paid show.</Text>
    </Screen>
  );
}

const styles = StyleSheet.create({
  label: { color: colors.muted, fontSize: font.small, fontWeight: "600", marginTop: 16, marginBottom: 8 },
  bannerPreview: { width: "100%", height: 150, borderRadius: radius.md, marginBottom: 10, backgroundColor: colors.cardAlt },
  galGrid: { flexDirection: "row", flexWrap: "wrap", gap: 10 },
  galItem: { position: "relative" },
  galImg: { width: 84, height: 84, borderRadius: radius.md, backgroundColor: colors.cardAlt },
  galRemove: { position: "absolute", top: -6, right: -6, width: 22, height: 22, borderRadius: 11, backgroundColor: colors.danger, alignItems: "center", justifyContent: "center" },
  galAdd: { width: 84, height: 84, borderRadius: radius.md, borderWidth: 1, borderStyle: "dashed", borderColor: colors.border, alignItems: "center", justifyContent: "center" },
  divider: { height: 1, backgroundColor: colors.border, marginVertical: 22 },
  occTitle: { color: colors.text, fontSize: font.h3, fontWeight: "700" },
  switchRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingVertical: 4 },
  catHdr: { color: colors.muted, fontSize: font.small, fontWeight: "600", marginTop: 8, marginBottom: 8 },
  catRow: { flexDirection: "row", alignItems: "center", gap: 6, marginBottom: 8 },
  addLink: { flexDirection: "row", alignItems: "center", gap: 6, marginTop: 4 },
  addOcc: { flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 6, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, borderStyle: "dashed", paddingVertical: 14, marginTop: 4 },
  addTxt: { color: colors.primary, fontWeight: "700", fontSize: font.small },
  note: { color: colors.faint, fontSize: font.tiny, textAlign: "center", marginTop: 16 },
});
