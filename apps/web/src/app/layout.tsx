import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Providers } from "./providers";

// Fonts are system stacks (globals.css): the Docker build cannot download web fonts.

export const metadata: Metadata = {
  title: { default: "Finura", template: "%s · Finura" },
  description: "Evidence-grounded fundamental research for PSX-listed companies.",
};

export const viewport: Viewport = {
  themeColor: "#fdfcfa",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
