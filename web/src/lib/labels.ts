import type { Tone } from "@/components/ui";

export const SEGMENT_TONE: Record<string, Tone> = {
  "Fast movers": "healthy",
  "Consistent sellers": "info",
  "Seasonal products": "watch",
  "Volatile products": "watch",
  "Slow movers": "neutral",
  "Dormant products": "critical",
};
