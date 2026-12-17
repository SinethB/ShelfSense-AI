import { useState } from "react";
import { KeyboardAvoidingView, Platform, StyleSheet, Text, TextInput, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Button, color, ErrorText, Muted } from "@/components/theme";
import { useAuth } from "@/lib/auth";
import { config } from "@/lib/config";

export default function Login() {
  const { signIn } = useAuth();
  const [email, setEmail] = useState(config.authMode === "local" ? "demo@shelfsense.dev" : "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await signIn(email, password);
    } catch (e) {
      setError(e instanceof Error ? e : new Error("Sign-in failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: color.ink }}>
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : undefined} style={s.wrap}>
        <View style={s.wall} accessible={false}>
          {Array.from({ length: 24 }, (_, i) => (
            <View key={i} style={[s.tile, { backgroundColor: i === 7 ? color.brick : i === 15 || i === 20 ? "#d9a33a" : color.moss }]} />
          ))}
        </View>
        <Text style={s.brand}>ShelfSense</Text>
        <Text style={s.lede}>Know which shelves will run empty before your customers do.</Text>
        <View style={s.form}>
          <Text style={s.label}>Email</Text>
          <TextInput
            value={email}
            onChangeText={setEmail}
            autoCapitalize="none"
            autoComplete="email"
            keyboardType="email-address"
            textContentType="username"
            style={s.input}
            accessibilityLabel="Email"
          />
          {config.authMode === "supabase" && (
            <>
              <Text style={s.label}>Password</Text>
              <TextInput value={password} onChangeText={setPassword} secureTextEntry textContentType="password" style={s.input} accessibilityLabel="Password" />
            </>
          )}
          <ErrorText error={error} />
          <Button label="Sign in" onPress={submit} busy={busy} disabled={!email} />
          {config.authMode === "local" && <Muted style={{ color: "#aab5bb", marginTop: 12 }}>Development sign-in: any email works.</Muted>}
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const s = StyleSheet.create({
  wrap: { flex: 1, padding: 24, justifyContent: "center" },
  wall: { flexDirection: "row", flexWrap: "wrap", gap: 4, width: 208, padding: 4, backgroundColor: "#2a3842", borderRadius: 6, marginBottom: 28 },
  tile: { width: 30, height: 30, borderRadius: 3 },
  brand: { color: color.porcelain, fontSize: 40, fontWeight: "800", letterSpacing: -1 },
  lede: { color: "#c5ced2", fontSize: 17, lineHeight: 24, marginTop: 6, marginBottom: 32 },
  form: { gap: 8 },
  label: { color: "#c5ced2", fontSize: 13 },
  input: { backgroundColor: color.glaze, borderRadius: 6, minHeight: 46, paddingHorizontal: 12, fontSize: 16, color: color.ink, marginBottom: 8 },
});
