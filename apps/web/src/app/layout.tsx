import type { Metadata } from "next";
import "./globals.css";
import { Providers } from "./providers";

// Inter: designed for on-screen reading, with tabular figures for financial tables.
// const inter = Inter({
//   variable: "--font-inter",
//   subsets: ["latin"],
// });

// const geistMono = Geist_Mono({
//   variable: "--font-geist-mono",
//   subsets: ["latin"],
// });

export const metadata: Metadata = {
  title: "Finura",
  description: "Evidence-grounded fundamental research for PSX-listed companies.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`h-full antialiased`}
    >
      <body className="font-sans flex min-h-full flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
