import type { Metadata } from "next";
import { Inter, Source_Serif_4 } from "next/font/google";
import "./globals.css";
import { ThemeProvider } from "next-themes";
import { Toaster } from "sonner";
import { Analytics } from "@vercel/analytics/next";
import { HighContrastEffect } from "@/components/shared/high-contrast-effect";
import { EnvironmentBanner, isTestEnvironment } from "@/components/shared/environment-banner";

// UI text uses a clean sans; the serif is kept for headings and figures.
const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
  display: "swap",
});

const sourceSerif = Source_Serif_4({
  variable: "--font-source-serif",
  subsets: ["latin"],
  style: ["normal", "italic"],
  display: "swap",
});

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://lawmate.com.ng";
const SHARE_DESCRIPTION = "Keep every case, court date and invoice in one place. Practice management built for Nigerian law firms, solo practitioners and in-house teams. 30-day free trial, no card needed.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: "Lawmate - Practice Management for Nigerian Law Firms",
  description: SHARE_DESCRIPTION,
  manifest: "/manifest.webmanifest",
  keywords: ["Lawmate", "legal management", "law firm", "practice management", "legal operations", "matter management", "case management", "client management"],
  authors: [{ name: "Lawmate Team" }],
  openGraph: {
    title: "Lawmate - Practice Management for Nigerian Law Firms",
    description: SHARE_DESCRIPTION,
    type: "website",
    siteName: "Lawmate",
    locale: "en_NG",
    images: [{ url: "/og-image.png", width: 1200, height: 630, alt: "Lawmate: every case, deadline and invoice in one place" }],
  },
  twitter: {
    card: "summary_large_image",
    title: "Lawmate - Practice Management for Nigerian Law Firms",
    description: SHARE_DESCRIPTION,
    images: ["/og-image.png"],
  },
  // Keep staging and other test builds out of search engines.
  ...(isTestEnvironment() ? { robots: { index: false, follow: false } } : {}),
};

// The desktop build runs on a client's own machine with no Vercel hosting
// behind it — there's nothing for Vercel Analytics to report to, and a
// locally-installed app shouldn't phone home by default.
const isDesktopBuild = process.env.NEXT_PUBLIC_DESKTOP_BUILD === "1";

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`${inter.variable} ${sourceSerif.variable} font-sans antialiased bg-background text-foreground`}>
        <ThemeProvider
          attribute="class"
          defaultTheme="light"
          enableSystem
          disableTransitionOnChange
        >
          <HighContrastEffect />
          <EnvironmentBanner />
          {children}
          <Toaster position="bottom-right" richColors closeButton />
        </ThemeProvider>
        {!isDesktopBuild && <Analytics />}
      </body>
    </html>
  );
}
