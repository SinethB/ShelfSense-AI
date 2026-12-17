import { useState } from "react";
import { Alert, FlatList, RefreshControl, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Button, Card, color, ErrorText, Muted, Title } from "@/components/theme";
import { useApi, useAuth } from "@/lib/auth";
import { money, qty } from "@/lib/format";
import type { Page, Recommendation } from "@/lib/types";
import { useQuery } from "@/lib/use-query";

export default function Reorders() {
  const api = useApi();
  const { business } = useAuth();
  const canDecide = business?.role !== "viewer";
  const list = useQuery<Page<Recommendation>>("recommendations?status=pending&limit=50");
  const [busy, setBusy] = useState<string | null>(null);

  async function decide(rec: Recommendation, decision: "approve" | "dismiss") {
    setBusy(rec.id);
    try {
      await api(`recommendations/${rec.id}/${decision}`, { method: "POST", body: {} });
      await list.reload();
    } catch (e) {
      Alert.alert("Not saved", e instanceof Error ? e.message : "Try again.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <SafeAreaView edges={["top"]} style={{ flex: 1 }}>
      <FlatList
        data={list.data?.items ?? []}
        keyExtractor={(r) => r.id}
        refreshControl={<RefreshControl refreshing={list.refreshing} onRefresh={list.reload} />}
        contentContainerStyle={{ padding: 20, gap: 10 }}
        ListHeaderComponent={
          <View style={{ marginBottom: 6 }}>
            <Title>Reorders</Title>
            <Muted style={{ marginTop: 6 }}>
              {list.data ? `${list.data.total} suggestions waiting. ` : ""}Approving records your decision; nothing is ordered automatically.
            </Muted>
            <ErrorText error={list.error} />
          </View>
        }
        ListEmptyComponent={list.data ? <Muted>Nothing to decide right now.</Muted> : undefined}
        renderItem={({ item }) => (
          <Card>
            <Text style={s.kind}>{item.rec_type === "transfer" ? `Transfer from ${item.source_branch_code}` : "Purchase"}</Text>
            <Text style={s.name}>{item.name}</Text>
            <Muted>
              {item.sku} for {item.branch_code}
            </Muted>
            <View style={s.figures}>
              <Text style={s.big}>{qty(item.suggested_quantity)} units</Text>
              {item.rec_type === "reorder" && <Text style={s.cost}>{money(item.estimated_cost, business?.base_currency)}</Text>}
            </View>
            <Muted style={{ marginBottom: 12 }}>{item.explanation}</Muted>
            {canDecide && (
              <View style={{ flexDirection: "row", gap: 8 }}>
                <Button label="Approve" onPress={() => decide(item, "approve")} busy={busy === item.id} style={{ flex: 1 }} />
                <Button label="Dismiss" kind="secondary" onPress={() => decide(item, "dismiss")} disabled={busy === item.id} style={{ flex: 1 }} />
              </View>
            )}
          </Card>
        )}
      />
    </SafeAreaView>
  );
}

const s = StyleSheet.create({
  kind: { fontSize: 12, color: color.inkFaint, marginBottom: 2 },
  name: { fontSize: 16, fontWeight: "600", color: color.ink },
  figures: { flexDirection: "row", alignItems: "baseline", justifyContent: "space-between", marginVertical: 10 },
  big: { fontSize: 22, fontWeight: "800", color: color.ink },
  cost: { fontSize: 15, fontWeight: "600", color: color.inkSoft },
});
