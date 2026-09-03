import React, { useEffect, useState, useCallback } from "react";
import { View, Text, FlatList, StyleSheet } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import api from "../../api/client";
import { Loading, Empty, Badge, Chip, Overline } from "../../components/ui";
import { colors, spacing, font, radius } from "../../theme";

const STATUSES = ["all", "sent", "delivered", "bounced", "failed", "blocked"];
const toneFor = (s) => ({ delivered: "success", sent: "info", bounced: "danger", failed: "danger", complained: "warning", blocked: "muted" }[s] || "muted");

export default function AdminEmailsScreen() {
  const [logs, setLogs] = useState([]);
  const [stats, setStats] = useState({});
  const [status, setStatus] = useState("all");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    const params = status === "all" ? {} : { status };
    api.get("/admin/email-logs", { params }).then((r) => { setLogs(r.data.logs || []); setStats(r.data.stats || {}); }).catch(() => {}).finally(() => setLoading(false));
  }, [status]);
  useEffect(() => { load(); }, [load]);

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={{ padding: spacing(4), paddingBottom: 0 }}>
        <Overline>Deliverability</Overline>
        <Text style={styles.title}>Email log</Text>
        <Text style={styles.stats}>{stats.total || 0} total · {stats.sent || 0} sent · {stats.delivered || 0} delivered · {stats.bounced || 0} bounced · {stats.failed || 0} failed</Text>
        <FlatList horizontal data={STATUSES} keyExtractor={(s) => s} showsHorizontalScrollIndicator={false} style={{ marginTop: 12 }}
          renderItem={({ item }) => <Chip label={item} active={status === item} onPress={() => setStatus(item)} />} />
      </View>
      {loading ? <Loading /> : (
        <FlatList
          data={logs}
          keyExtractor={(l) => l.id}
          contentContainerStyle={{ padding: spacing(4), paddingBottom: spacing(10) }}
          ListEmptyComponent={<Empty icon="mail-outline" title="No emails" subtitle="Sent emails and delivery status appear here." />}
          renderItem={({ item }) => (
            <View style={styles.card} testID={`email-${item.id}`}>
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
                <Text numberOfLines={1} style={styles.subj}>{item.subject}</Text>
                <Badge label={item.status} tone={toneFor(item.status)} />
              </View>
              <Text style={styles.to}>{item.to}</Text>
              <View style={{ flexDirection: "row", justifyContent: "space-between", marginTop: 6 }}>
                <Badge label={item.kind} tone="muted" />
                <Text style={styles.rid}>{item.resend_id || (item.error ? "error" : "—")}</Text>
              </View>
              {item.error ? <Text numberOfLines={2} style={styles.err}>{item.error}</Text> : null}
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
  stats: { color: colors.muted, fontSize: font.small, marginTop: 8 },
  card: { backgroundColor: colors.card, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, padding: 14, marginBottom: 10 },
  subj: { color: colors.text, fontSize: font.body, fontWeight: "600", flex: 1, marginRight: 10 },
  to: { color: colors.muted, fontSize: font.small, marginTop: 3 },
  rid: { color: colors.faint, fontSize: font.tiny, fontFamily: "monospace" },
  err: { color: colors.danger, fontSize: font.tiny, marginTop: 6 },
});
