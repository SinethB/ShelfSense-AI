import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Card, color, ErrorText, Muted, Title } from "@/components/theme";
import { useAuth } from "@/lib/auth";
import { money, qty } from "@/lib/format";
import type { Dashboard, Notification, StockoutRisk } from "@/lib/types";
import { useQuery } from "@/lib/use-query";

const SHOWN = ["sales", "stock_value", "coverage", "reorder_value"];

export default function Today() {
  const { business, me, signOut } = useAuth();
  const dash = useQuery<Dashboard>("dashboard/summary?days=30");
  const risks = useQuery<StockoutRisk[]>("ml/stockout-risk?level=critical&level=high&limit=200");
  const alerts = useQuery<Notification[]>("notifications?unread_only=true&limit=5");
  const currency = dash.data?.currency ?? business?.base_currency ?? "LKR";
  const urgent = risks.data?.length;

  const refresh = async () => {
    await Promise.all([dash.reload(), risks.reload(), alerts.reload()]);
  };

  return (
    <SafeAreaView edges={["top"]} style={{ flex: 1 }}>
      <ScrollView contentContainerStyle={s.page} refreshControl={<RefreshControl refreshing={dash.refreshing} onRefresh={refresh} />}>
        <Muted>{business?.business_name ?? "No business yet"}</Muted>
        <Title style={{ marginTop: 6 }}>
          {urgent === undefined ? "Loading your shop" : urgent === 0 ? "Nothing is about to run out." : `${urgent} ${urgent === 1 ? "item is" : "items are"} out or about to run out.`}
        </Title>
        <ErrorText error={dash.error ?? risks.error} />

        <View style={s.grid}>
          {SHOWN.map((key) => {
            const k = dash.data?.kpis.find((x) => x.key === key);
            if (!k) return null;
            const value = k.unit === "days" ? `${qty(k.value)} days` : k.unit === "LKR" || k.unit === currency ? money(k.value, currency) : qty(k.value);
            return (
              <View key={key} style={s.kpi}>
                <Text style={s.kpiLabel}>{k.label}</Text>
                <Text style={s.kpiValue}>{value}</Text>
                {k.change_pct !== null && (
                  <Text style={{ color: k.change_pct >= 0 ? color.moss : color.brick, fontSize: 12 }}>
                    {k.change_pct >= 0 ? "Up" : "Down"} {Math.abs(k.change_pct).toFixed(0)}%
                  </Text>
                )}
              </View>
            );
          })}
        </View>

        <Text style={s.section}>Unread alerts</Text>
        {alerts.data?.length === 0 && <Muted>You're up to date.</Muted>}
        {alerts.data?.map((n) => (
          <Card key={n.id} style={{ marginBottom: 8 }}>
            <Text style={{ fontWeight: "600", color: color.ink, fontSize: 15 }}>{n.title}</Text>
            <Muted style={{ marginTop: 4 }}>{n.body}</Muted>
          </Card>
        ))}

        <Pressable accessibilityRole="button" onPress={signOut} style={{ marginTop: 32, paddingVertical: 12 }}>
          <Muted>Sign out {me?.email ?? ""}</Muted>
        </Pressable>
      </ScrollView>
    </SafeAreaView>
  );
}

const s = StyleSheet.create({
  page: { padding: 20, paddingBottom: 40 },
  grid: { flexDirection: "row", flexWrap: "wrap", marginTop: 20, borderTopWidth: 1, borderBottomWidth: 1, borderColor: color.grout },
  kpi: { width: "50%", paddingVertical: 14, paddingRight: 12 },
  kpiLabel: { fontSize: 13, color: color.inkSoft },
  kpiValue: { fontSize: 24, fontWeight: "800", color: color.ink, marginTop: 2, fontVariant: ["tabular-nums"] },
  section: { fontSize: 18, fontWeight: "700", color: color.ink, marginTop: 28, marginBottom: 10 },
});
