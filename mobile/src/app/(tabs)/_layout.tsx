import { Tabs } from "expo-router/tabs";
import { View } from "react-native";
import { color } from "@/components/theme";

/** Tab icon: a single tile, filled when active, echoing the shelf wall on the web dashboard. */
function TileIcon({ focused, tint }: { focused: boolean; tint: string }) {
  return <View style={{ width: 16, height: 16, borderRadius: 3, borderWidth: 2, borderColor: tint, backgroundColor: focused ? tint : "transparent" }} />;
}

export default function TabsLayout() {
  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: color.ink,
        tabBarInactiveTintColor: color.inkFaint,
        tabBarStyle: { backgroundColor: color.glaze, borderTopColor: color.grout },
        tabBarIcon: ({ focused, color: tint }) => <TileIcon focused={focused} tint={String(tint)} />,
        sceneStyle: { backgroundColor: color.porcelain },
      }}
    >
      <Tabs.Screen name="index" options={{ title: "Today" }} />
      <Tabs.Screen name="risks" options={{ title: "Running out" }} />
      <Tabs.Screen name="reorders" options={{ title: "Reorders" }} />
      <Tabs.Screen name="ask" options={{ title: "Ask" }} />
    </Tabs>
  );
}
