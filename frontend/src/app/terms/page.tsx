import type { Metadata } from 'next';
import Home from '../page';

// A real address for the Terms, so search engines and link previews see a
// page of its own. The single-page app reads the path and shows the Terms.
export const metadata: Metadata = {
  title: 'Terms of Service - Lawmate',
  description: 'The terms that apply when your firm uses Lawmate.',
  alternates: { canonical: '/terms' },
};

export default function TermsRoute() {
  return <Home />;
}
