import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Returns & Refunds",
  description: "Manage orders, return requests and refunds.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
