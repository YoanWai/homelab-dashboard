import type { Metadata, Viewport } from "next";
import { Sora } from "next/font/google";
import { PALETTE, PALETTE_CSS_VARIABLES } from "@/lib/palette";
import "./globals.css";

const sora = Sora({
  variable: "--font-sora",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Homelab Dashboard",
  description: "Live home server dashboard",
};

export const viewport: Viewport = {
  themeColor: PALETTE.night,
  colorScheme: "dark",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${sora.variable} antialiased`} style={PALETTE_CSS_VARIABLES}>
      <body className="min-h-dvh">{children}</body>
    </html>
  );
}
