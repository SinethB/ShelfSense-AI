import type { ReactNode } from "react";
import { ActivityIndicator, Pressable, type PressableProps, StyleSheet, Text, type TextStyle, View, type ViewStyle } from "react-native";

/** Same palette as the web dashboard: porcelain, slate ink, grout, cobalt glaze. */
export const color = {
  porcelain: "#edf0ee",
  glaze: "#fafbfa",
  ink: "#1c2730",
  inkSoft: "#4a5862",
  inkFaint: "#75838c",
  grout: "#cbd2ce",
  groutSoft: "#dfe4e1",
  cobalt: "#1f4fd1",
  cobaltPale: "#dbe4fa",
  moss: "#2e7d5b",
  mossPale: "#d7ebe1",
  ochre: "#b97c0e",
  ochrePale: "#f6e8c8",
  brick: "#c0392b",
  brickPale: "#f6dad6",
};

export const RISK = {
  critical: { bg: color.brickPale, fg: color.brick, tile: color.brick },
  high: { bg: color.brickPale, fg: color.brick, tile: "#e0857a" },
  medium: { bg: color.ochrePale, fg: "#8a5c08", tile: "#d9a33a" },
  low: { bg: color.mossPale, fg: color.moss, tile: color.moss },
} as const;

export function Title({ children, style }: { children: ReactNode; style?: TextStyle }) {
  return <Text style={[s.title, style]}>{children}</Text>;
}

export function Muted({ children, style }: { children: ReactNode; style?: TextStyle }) {
  return <Text style={[s.muted, style]}>{children}</Text>;
}

export function Card({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  return <View style={[s.card, style]}>{children}</View>;
}

export function Pill({ label, bg, fg }: { label: string; bg: string; fg: string }) {
  return (
    <View style={[s.pill, { backgroundColor: bg }]}>
      <Text style={[s.pillText, { color: fg }]}>{label}</Text>
    </View>
  );
}

export function Button({
  label,
  onPress,
  kind = "primary",
  busy,
  disabled,
  ...rest
}: { label: string; kind?: "primary" | "secondary" | "quiet"; busy?: boolean } & Omit<PressableProps, "children">) {
  const off = disabled || busy;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: !!off, busy: !!busy }}
      onPress={onPress}
      disabled={off}
      style={({ pressed }) => [s.button, s[kind], (pressed || off) && { opacity: 0.7 }]}
      {...rest}
    >
      {busy ? <ActivityIndicator color={kind === "primary" ? "#fff" : color.ink} /> : <Text style={[s.buttonText, kind === "primary" ? { color: "#fff" } : { color: color.ink }]}>{label}</Text>}
    </Pressable>
  );
}

export function ErrorText({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <Text accessibilityRole="alert" style={s.error}>
      {error.message}
    </Text>
  );
}

const s = StyleSheet.create({
  title: { fontSize: 32, lineHeight: 34, fontWeight: "800", color: color.ink, letterSpacing: -0.5 },
  muted: { fontSize: 14, color: color.inkSoft, lineHeight: 20 },
  card: { backgroundColor: color.glaze, borderColor: color.grout, borderWidth: StyleSheet.hairlineWidth * 2, borderRadius: 10, padding: 16 },
  pill: { alignSelf: "flex-start", borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2 },
  pillText: { fontSize: 12, fontWeight: "600" },
  button: { minHeight: 44, borderRadius: 6, paddingHorizontal: 16, alignItems: "center", justifyContent: "center" },
  primary: { backgroundColor: color.cobalt },
  secondary: { backgroundColor: color.glaze, borderWidth: 1, borderColor: color.grout },
  quiet: { backgroundColor: "transparent" },
  buttonText: { fontSize: 15, fontWeight: "600" },
  error: { color: color.brick, fontSize: 14, marginVertical: 8 },
});
