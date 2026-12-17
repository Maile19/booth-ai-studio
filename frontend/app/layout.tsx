import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

import { SessionBootstrap } from "@/components/SessionBootstrap";
import { LoadingProvider } from "@/lib/loading";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Booth AI Studio — Virtual Exhibition Designer",
  description: "Rancang booth pameran skala nyata, render dengan AI eksternal.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="id"
      className={`dark ${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <LoadingProvider>
          <SessionBootstrap />
          {children}
        </LoadingProvider>
      </body>
    </html>
  );
}
