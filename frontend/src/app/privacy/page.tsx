import type { Metadata } from 'next';
import Home from '../page';

export const metadata: Metadata = {
  title: 'Privacy Policy - Lawmate',
  description: 'How Lawmate collects, uses and protects your firm and client data.',
  alternates: { canonical: '/privacy' },
};

export default function PrivacyRoute() {
  return <Home />;
}
