import { describe, expect, it } from 'vitest';
import { PLANS, formatNaira, planName, planPrice } from '@/lib/plans';

describe('plan catalogue', () => {
  it('lists Free and the four paid tiers in price order', () => {
    expect(PLANS.map((p) => p.id)).toEqual(['free', 'solo', 'pro', 'firm', 'agency']);
    const monthly = PLANS.map((p) => p.monthly_kobo);
    expect([...monthly].sort((a, b) => a - b)).toEqual(monthly);
  });

  it('prices every annual plan at 10 months', () => {
    for (const plan of PLANS) expect(plan.annual_kobo).toBe(plan.monthly_kobo * 10);
  });

  it('matches the agreed monthly prices in naira', () => {
    const naira = Object.fromEntries(PLANS.map((p) => [p.id, p.monthly_kobo / 100]));
    expect(naira).toEqual({ free: 0, solo: 5000, pro: 15000, firm: 40000, agency: 75000 });
  });

  it('gives Solo one seat and 20 matters', () => {
    const solo = PLANS.find((p) => p.id === 'solo')!;
    expect(solo.max_seats).toBe(1);
    expect(solo.max_matters).toBe(20);
  });
});

describe('plan helpers', () => {
  it('names plans, including trial and unknown ids', () => {
    expect(planName('pro')).toBe('Professional');
    expect(planName('agency')).toBe('Chambers');
    expect(planName('trial')).toBe('Free Trial');
    expect(planName(undefined)).toBe('Free');
  });

  it('formats kobo as whole naira', () => {
    expect(formatNaira(1_500_000)).toBe('₦15,000');
  });

  it('labels monthly and annual prices', () => {
    const pro = PLANS.find((p) => p.id === 'pro')!;
    expect(planPrice(pro, 'monthly')).toEqual({ kobo: 1_500_000, label: '₦15,000', per: '/ month' });
    expect(planPrice(pro, 'annually')).toEqual({ kobo: 15_000_000, label: '₦150,000', per: '/ year' });
  });
});
