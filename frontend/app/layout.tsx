import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import "mapbox-gl/dist/mapbox-gl.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
});

export const metadata: Metadata = {
  title: "15-Minute City Analyzer | Map<>Kathon 2026",
  description:
    "Measure urban walkability using OpenStreetMap data. Find out how many residents can reach essential services within a 15-minute walk in any city worldwide.",
  keywords: [
    "15-minute city",
    "walkability",
    "OpenStreetMap",
    "urban planning",
    "accessibility",
    "geospatial",
  ],
  openGraph: {
    title: "15-Minute City Community Analyzer",
    description:
      "Analyze urban walkability for any neighborhood using live OpenStreetMap data.",
    type: "website",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={inter.variable}>
      <body className="antialiased">{children}</body>
    </html>
  );
}
