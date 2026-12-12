import apiClient from '../api-client';

export type BillingPlan = 'free' | 'solo' | 'pro' | 'firm' | 'agency' | 'trial';
export type PaidBillingPlan = 'solo' | 'pro' | 'firm' | 'agency';
export type BillingInterval = 'monthly' | 'annually';

// Feature flags — mirrors backend PLAN_FEATURES keys
export interface PlanFeatures {
  drive_integration: boolean;
  reports: boolean;
  mfa: boolean;
  advanced_tasks: boolean;
  api_access: boolean;
  // Leads module: Professional, Firm, Chambers and the free trial.
  leads?: boolean;
}

export interface SubscriptionLimits {
  max_matters: number | null;
  max_seats: number | null;
}

// FIX: Full response shape returned by GET /billing/subscription
export interface SubscriptionSummary {
  // Stored plan (free / pro / agency)
  plan: BillingPlan;
  // Resolved plan after applying trial and feature flag overrides
  effective_plan: BillingPlan;
  plan_name: string;
  amount_kobo: number;
  amount_ngn: number;
  // Trial window
  trial_active: boolean;
  trial_ends_at: string | null;
  // Server-computed so the count can't drift from the client's own clock
  trial_days_remaining: number | null;
  // What the org can actually do right now
  features: PlanFeatures;
  limits: SubscriptionLimits;
  paystack_customer_code: string | null;
  paystack_public_key: string;
  // Whether we hold enough Paystack subscription info to cancel in-app
  can_cancel: boolean;
  billing_interval: BillingInterval | null;
  current_period_end: string | null;
  // Set when a paid plan is ending (cancelled, or a failed renewal in grace)
  plan_expires_at: string | null;
  plan_expiry_reason: 'cancelled' | 'payment_failed' | null;
  usage?: { seats: number; active_matters: number };
  over_limit?: { seats: boolean; matters: boolean };
}

export interface CheckoutResponse {
  authorization_url: string;
  reference: string;
  access_code: string;
  amount_kobo: number;
  interval?: BillingInterval;
}

export interface VerifyCheckoutResponse {
  verified: boolean;
  reference: string;
  status: string;
  plan: PaidBillingPlan;
  subscription: SubscriptionSummary;
}

export interface BillingTransaction {
  id: string;
  reference: string;
  plan: BillingPlan;
  plan_name?: string;
  billing_interval?: BillingInterval | null;
  amount_kobo: number;
  amount_ngn: number;
  status: string;
  paid_at: string;
}

export interface CancelSubscriptionResponse {
  cancelled: boolean;
  plan: BillingPlan;
  access_until?: string | null;
}

export async function getSubscription() {
  return apiClient.get<SubscriptionSummary>('/billing/subscription');
}

export async function startCheckout(
  plan: PaidBillingPlan,
  interval: BillingInterval = 'monthly'
) {
  return apiClient.post<CheckoutResponse>('/billing/checkout', { plan, interval });
}

export async function verifyCheckout(reference: string) {
  return apiClient.get<VerifyCheckoutResponse>('/billing/verify', { reference });
}

export async function getBillingHistory() {
  return apiClient.get<BillingTransaction[]>('/billing/history');
}

export async function cancelSubscription() {
  return apiClient.post<CancelSubscriptionResponse>('/billing/cancel', {});
}
