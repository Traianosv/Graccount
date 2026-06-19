import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'Graccount - Digital Compliance Assistant',
  description: 'Monitor Greek regulatory changes in real-time. AI-powered compliance monitoring for accountants.',
  manifest: '/manifest.json',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="el">
      <body className="antialiased min-h-screen">
        {children}
      </body>
    </html>
  );
}