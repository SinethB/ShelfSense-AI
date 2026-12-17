import { FlatList, RefreshControl, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { color, ErrorText, Muted, Pill, RISK, Title } from "@/components/theme";
import { lasts, qty } from "@/lib/format";
import type { StockoutRisk } from "@/lib/types";
import { useQuery } from "@/lib/use-query";

export default function Risks() {
  const risks = useQuery<StockoutRisk[]>("ml/stockout-risk?level=critical&level=high&level=medium&limit=200");
  return (
    <SafeAreaView edges={["top"]} style={{ flex: 1 }}>
      <FlatList
        data={risks.data ?? []}
        keyExtractor={(r) => `${r.product_id}-${r.branch_id}`}
        refreshControl={<RefreshControl refreshing={risks.refreshing} onRefresh={risks.reload} />}
        contentContainerStyle={{ padding: 20 }}
        ListHeaderComponent={
          <View style={{ marginBottom: 16 }}>
            <Title>Running out</Title>
            <Muted style={{ marginTop: 6 }}>Chance of each product running out at a branch in the next 7 days.</Muted>
            <ErrorText error={risks.error} />
          </View>
        }
        ListEmptyComponent={risks.data ? <Muted>Nothing is likely to run out this week.</Muted> : undefined}
        renderItem={({ item }) => {
          const tone = RISK[item.risk_level];
          return (
            <View style={s.row} accessible accessibilityLabel={`${item.name} at ${item.branch_code}, ${Math.round(item.probability * 100)} percent chance of running out`}>
              <View style={[s.tile, { backgroundColor: tone.tile }]} />
              <View style={{ flex: 1 }}>
                <Text style={s.name}>{item.name}</Text>
                <Muted>
                  {item.sku} at {item.branch_code}, {qty(item.available_stock)} in stock, {lasts(item.days_of_cover, item.available_stock).toLowerCase()}
                </Muted>
              </View>
              <Pill label={`${Math.round(item.probability * 100)}%`} bg={tone.bg} fg={tone.fg} />
            </View>
          );
        }}
      />
    </SafeAreaView>
  );
}

const s = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 12, borderBottomWidth: 1, borderColor: color.groutSoft },
  tile: { width: 14, height: 14, borderRadius: 3 },
  name: { fontSize: 15, fontWeight: "600", color: color.ink },
});
