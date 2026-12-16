import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Roxa — Where Social Energy Meets Real Chemistry",
  description:
    "Dual-mode Social & Dating discovery feed, AI Vibe Matchmaker, and live local hangouts.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-obsidian text-zinc-100 selection:bg-accent-rose/30 selection:text-white">
        {children}
      </body>
    </html>
  );
}
