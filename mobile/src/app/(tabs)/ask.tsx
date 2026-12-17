import { useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, type ScrollViewInstance, StyleSheet, Text, TextInput, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Button, color, Muted, Title } from "@/components/theme";
import { useApi } from "@/lib/auth";
import type { ChatReply } from "@/lib/types";
import { useQuery } from "@/lib/use-query";

type Message = { from: "me" | "shelfsense" | "error"; text: string };

/** Strip the light markdown the advisor uses; React Native renders plain text. */
const plain = (t: string) => t.replace(/\*\*/g, "").replace(/^\s*-\s+/gm, "• ");

export default function Ask() {
  const api = useApi();
  const suggestions = useQuery<string[]>("assistant/suggestions");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [conversation, setConversation] = useState<string | undefined>();
  const scroll = useRef<ScrollViewInstance>(null);

  async function ask(text: string) {
    const q = text.trim();
    if (q.length < 2 || busy) return;
    setDraft("");
    setBusy(true);
    setMessages((m) => [...m, { from: "me", text: q }]);
    try {
      const reply = await api<ChatReply>("assistant/chat", { method: "POST", body: { message: q, conversation_id: conversation } });
      setConversation(reply.conversation_id);
      setMessages((m) => [...m, { from: "shelfsense", text: plain(reply.answer) }]);
    } catch (e) {
      setMessages((m) => [...m, { from: "error", text: e instanceof Error ? e.message : "No answer came back." }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView edges={["top"]} style={{ flex: 1 }}>
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : undefined} style={{ flex: 1 }}>
        <ScrollView ref={scroll} contentContainerStyle={{ padding: 20, gap: 12 }} onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}>
          <Title>Ask ShelfSense</Title>
          <Muted>Answers come from your own sales and stock figures.</Muted>
          {messages.length === 0 &&
            suggestions.data?.slice(0, 4).map((s) => (
              <Pressable key={s} accessibilityRole="button" onPress={() => ask(s)} style={st.chip}>
                <Text style={{ color: color.inkSoft }}>{s}</Text>
              </Pressable>
            ))}
          {messages.map((m, i) => (
            <View key={i} style={m.from === "me" ? st.mine : m.from === "error" ? st.error : st.theirs}>
              <Text style={{ color: m.from === "me" ? color.glaze : m.from === "error" ? color.brick : color.ink, fontSize: 15, lineHeight: 21 }}>{m.text}</Text>
            </View>
          ))}
          {busy && <Muted>Looking at your figures…</Muted>}
        </ScrollView>
        <View style={st.composer}>
          <TextInput
            value={draft}
            onChangeText={setDraft}
            placeholder="Ask about stock, sales or reorders"
            maxLength={1000}
            style={st.input}
            onSubmitEditing={() => ask(draft)}
            returnKeyType="send"
            accessibilityLabel="Your question"
          />
          <Button label="Ask" onPress={() => ask(draft)} disabled={draft.trim().length < 2} busy={busy} />
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const st = StyleSheet.create({
  chip: { borderWidth: 1, borderColor: color.grout, backgroundColor: color.glaze, borderRadius: 999, paddingHorizontal: 14, paddingVertical: 8, alignSelf: "flex-start" },
  mine: { alignSelf: "flex-end", backgroundColor: color.ink, borderRadius: 10, borderBottomRightRadius: 3, padding: 12, maxWidth: "85%" },
  theirs: { backgroundColor: color.glaze, borderColor: color.grout, borderWidth: 1, borderRadius: 10, padding: 14 },
  error: { padding: 4 },
  composer: { flexDirection: "row", gap: 8, padding: 12, borderTopWidth: 1, borderColor: color.grout, backgroundColor: color.glaze },
  input: { flex: 1, minHeight: 44, borderRadius: 6, borderWidth: 1, borderColor: color.grout, paddingHorizontal: 12, fontSize: 15, color: color.ink },
});
