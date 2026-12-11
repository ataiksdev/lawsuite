// Price list shown in the app and on the landing page.
// The numbers live in plans.json so the backend test suite can check them
// against what the backend actually charges (backend/tests/test_billing.py).
import catalogue from './plans.json';

export type PlanId = 'free' | 'solo' | 'pro' | 'firm' | 'agency';
export type PaidPlanId = Exclude<PlanId, 'free'>;
export type BillingInterval = 'monthly' | 'annually';

export interface PlanEntry {
  id: PlanId;
  name: string;
  tagline: string;
  monthly_kobo: number;
  annual_kobo: number;
  max_seats: number | null;
  max_matters: number | null;
  popular?: boolean;
  highlights: string[];
}

export const PLANS = catalogue.plans as PlanEntry[];

export function planName(id: string | null | undefined): string {
  if (id === 'trial') return 'Free Trial';
  return PLANS.find((p) => p.id === id)?.name ?? 'Free';
}

export function formatNaira(kobo: number): string {
  return `₦${(kobo / 100).toLocaleString('en-NG', { maximumFractionDigits: 0 })}`;
}

export function planPrice(plan: PlanEntry, interval: BillingInterval) {
  const kobo = interval === 'annually' ? plan.annual_kobo : plan.monthly_kobo;
  return { kobo, label: formatNaira(kobo), per: interval === 'annually' ? '/ year' : '/ month' };
}
