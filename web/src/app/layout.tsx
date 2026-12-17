import type { Metadata, Viewport } from "next";
import { Archivo } from "next/font/google";
import "./globals.css";

// One family, two voices: Archivo's width axis gives a condensed cut for figures and titles.
const archivo = Archivo({ subsets: ["latin"], axes: ["wdth"], variable: "--font-archivo", display: "swap" });

export const metadata: Metadata = {
  title: { default: "ShelfSense", template: "%s | ShelfSense" },
  description: "Inventory decisions for hardware and tile retailers: forecasts, stock risk and reorder suggestions.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { themeColor: "#1c2730" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={archivo.variable}>
      <body>{children}</body>
    </html>
  );
}
