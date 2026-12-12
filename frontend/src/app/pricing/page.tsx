import type { Metadata } from 'next';
import Home from '../page';

export const metadata: Metadata = {
  title: 'Pricing - Lawmate',
  description: 'Lawmate plans for Nigerian law firms, from solo practitioners to chambers. 30-day free trial, no card needed.',
  alternates: { canonical: '/pricing' },
};

export default function PricingRoute() {
  return <Home />;
}
