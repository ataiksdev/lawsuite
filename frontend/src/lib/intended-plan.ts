// The plan a visitor picked on the pricing page, kept through sign-up so the
// trial banner and billing page can offer it back to them.
import { PLANS, type BillingInterval, type PaidPlanId } from './plans';

const KEY = 'lawmate.intendedPlan';

export interface IntendedPlan {
  plan: PaidPlanId;
  interval: BillingInterval;
}

function isPaidPlan(id: string | null): id is PaidPlanId {
  return !!id && id !== 'free' && PLANS.some((p) => p.id === id);
}

/** Read ?plan=firm&interval=annually from the current hash route and remember it. */
export function captureIntendedPlanFromUrl(): IntendedPlan | null {
  if (typeof window === 'undefined') return null;
  const hash = window.location.hash;
  const params = new URLSearchParams(hash.includes('?') ? hash.split('?')[1] : '');
  const plan = params.get('plan');
  if (!isPaidPlan(plan)) return getIntendedPlan();
  const intended: IntendedPlan = {
    plan,
    interval: params.get('interval') === 'annually' ? 'annually' : 'monthly',
  };
  try {
    localStorage.setItem(KEY, JSON.stringify(intended));
  } catch {
    // Storage can be unavailable (private mode); the choice is then simply not remembered.
  }
  return intended;
}

export function getIntendedPlan(): IntendedPlan | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<IntendedPlan>;
    if (!isPaidPlan(parsed.plan ?? null)) return null;
    return { plan: parsed.plan as PaidPlanId, interval: parsed.interval === 'annually' ? 'annually' : 'monthly' };
  } catch {
    return null;
  }
}

export function clearIntendedPlan(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // ignore
  }
}

export function registerPath(plan?: PaidPlanId, interval?: BillingInterval): string {
  if (!plan) return '/register';
  return `/register?plan=${plan}&interval=${interval ?? 'monthly'}`;
}
