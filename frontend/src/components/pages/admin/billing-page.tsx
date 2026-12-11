'use client';

import React, { useEffect, useMemo, useState } from 'react';
import {
  Ban,
  CheckCircle2,
  Crown,
  Receipt,
  Star,
  Loader2,
  Clock,
  AlertTriangle,
} from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/lib/auth-store';
import { SUPPORT_EMAIL, whatsappLink } from '@/lib/contact';
import { clearIntendedPlan, getIntendedPlan } from '@/lib/intended-plan';
import { extractErrorMessage, handleApiError } from '@/lib/error-utils';
import { UserRole } from '@/lib/types';
import {
  cancelSubscription,
  getBillingHistory,
  getSubscription,
  startCheckout,
  type BillingInterval,
  type BillingPlan,
  type BillingTransaction,
  type PaidBillingPlan,
  type SubscriptionSummary,
  verifyCheckout,
} from '@/lib/api/billing';
import { listMembers } from '@/lib/api/members';
import { listMatters } from '@/lib/api/matters';
import { invalidateSubscriptionCache } from '@/hooks/use-subscription';
import { PLANS, planName, planPrice, type PlanEntry } from '@/lib/plans';

import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Progress } from '@/components/ui/progress';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { CardsSkeleton } from '@/components/shared/list-skeleton';

const BADGE_CLASS: Record<string, string> = {
  free: 'bg-slate-100 text-slate-600 border-slate-200',
  trial: 'bg-purple-100 text-purple-700 border-purple-200',
  solo: 'bg-teal-100 text-teal-700 border-teal-200',
  pro: 'bg-emerald-100 text-emerald-700 border-emerald-200',
  firm: 'bg-sky-100 text-sky-700 border-sky-200',
  agency: 'bg-amber-100 text-amber-700 border-amber-200',
};

const PLAN_ORDER: Record<BillingPlan, number> = {
  free: 0,
  trial: 0,
  solo: 1,
  pro: 2,
  firm: 3,
  agency: 4,
};

function formatDate(value: string | null | undefined) {
  if (!value) return '';
  return new Date(value).toLocaleDateString('en-NG', { day: 'numeric', month: 'long', year: 'numeric' });
}

function UsageMeter({
  label,
  current,
  limit,
  unit,
}: {
  label: string;
  current: number;
  limit: number | null;
  unit: string;
}) {
  const percentage = limit && limit > 0 ? Math.min(Math.round((current / limit) * 100), 100) : 0;
  const isNearLimit = percentage >= 80;

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <span className="text-sm text-slate-600 dark:text-slate-400">{label}</span>
        <span className={cn('text-sm font-medium', isNearLimit ? 'text-amber-600' : 'text-slate-900 dark:text-slate-100')}>
          {current} / {limit === null ? 'Unlimited' : limit} {unit}
        </span>
      </div>
      {limit === null ? (
        <div className="rounded-full bg-slate-100 px-3 py-2 text-xs text-slate-500 dark:bg-slate-900 dark:text-slate-400">
          Unlimited on this plan
        </div>
      ) : (
        <Progress value={percentage} className={cn('h-2', isNearLimit ? '[&>div]:bg-amber-500' : '[&>div]:bg-emerald-500')} />
      )}
    </div>
  );
}

function PlanCard({
  plan,
  currentPlan,
  currentInterval,
  interval,
  isBusy,
  isPicked = false,
  onUpgrade,
}: {
  plan: PlanEntry;
  currentPlan: BillingPlan;
  currentInterval: BillingInterval | null;
  interval: BillingInterval;
  isBusy: boolean;
  isPicked?: boolean;
  onUpgrade: (plan: PaidBillingPlan) => Promise<void>;
}) {
  const price = planPrice(plan, interval);
  const comparableCurrentPlan = currentPlan === 'trial' ? 'free' : currentPlan;
  const currentRank = PLAN_ORDER[comparableCurrentPlan];
  const targetRank = PLAN_ORDER[plan.id];
  const onTrial = currentPlan === 'trial';
  const samePlan = plan.id === currentPlan;
  // Same plan on the other interval (e.g. monthly -> annual) is a switch, not "current".
  const isCurrent = samePlan && (plan.id === 'free' || !currentInterval || currentInterval === interval);
  const isDowngrade = targetRank < currentRank;
  const ctaLabel = samePlan
    ? interval === 'annually'
      ? 'Switch to annual'
      : 'Switch to monthly'
    : currentRank === 0
      ? 'Subscribe'
      : 'Upgrade';

  return (
    <Card
      className={cn(
        'relative border-slate-200/80 dark:border-slate-700/80',
        plan.popular && 'border-emerald-300 shadow-lg shadow-emerald-100/50 dark:border-emerald-700 dark:shadow-emerald-900/20',
        isPicked && 'ring-2 ring-emerald-500'
      )}
    >
      {isPicked && !plan.popular && (
        <div className="absolute -top-3 left-1/2 -translate-x-1/2">
          <Badge className="border-emerald-600 bg-emerald-600 px-3 py-0.5 text-xs font-semibold text-white">
            You picked this
          </Badge>
        </div>
      )}
      {plan.popular && (
        <div className="absolute -top-3 left-1/2 -translate-x-1/2">
          <Badge className="border-emerald-600 bg-emerald-600 px-3 py-0.5 text-xs font-semibold text-white">
            <Star className="mr-1 h-3 w-3" />
            Best for teams
          </Badge>
        </div>
      )}
      <CardHeader className="pb-3">
        <div className="mb-1 flex items-center gap-2">
          <Badge className={cn('border text-xs font-semibold', BADGE_CLASS[plan.id])}>{plan.name}</Badge>
        </div>
        <div className="flex items-baseline gap-1">
          <span className="text-2xl font-bold text-slate-900 dark:text-slate-50">{price.label}</span>
          {price.kobo > 0 && <span className="text-sm text-slate-500">{price.per}</span>}
        </div>
        {price.kobo > 0 && interval === 'annually' && (
          <p className="text-xs text-emerald-700 dark:text-emerald-400">2 months free compared with monthly</p>
        )}
        <CardDescription className="text-xs">{plan.tagline}</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="mb-4 space-y-2">
          {plan.highlights.map((feature) => (
            <li key={feature} className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              <span className="text-xs text-slate-600 dark:text-slate-400">{feature}</span>
            </li>
          ))}
        </ul>
        {isCurrent ? (
          <Button variant="outline" className="w-full" disabled>
            Current Plan
          </Button>
        ) : plan.id === 'free' && onTrial ? (
          <Button variant="outline" className="w-full" disabled>
            Yours after the trial if you don&apos;t pick a plan
          </Button>
        ) : plan.id === 'free' || isDowngrade ? (
          <Button variant="outline" className="w-full" asChild>
            <a href={`mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent('Change my Lawmate plan')}`}>
              Email us to downgrade
            </a>
          </Button>
        ) : (
          <Button
            className={cn(
              'w-full text-white',
              plan.popular ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-slate-900 hover:bg-slate-800'
            )}
            onClick={() => void onUpgrade(plan.id as PaidBillingPlan)}
            disabled={isBusy}
          >
            {isBusy ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                Redirecting...
              </>
            ) : (
              <>
                <Crown className="mr-2 h-4 w-4" />
                {ctaLabel}
              </>
            )}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

// Paystack InlineJS v2. resumeTransaction opens the transaction our server
// initialised, so it keeps our plan code (the subscription) and metadata.
// v1's setup() ignored the access code and created a one-off charge instead.
interface PaystackResumeCallbacks {
  onSuccess?: (transaction: { reference: string }) => void;
  onCancel?: () => void;
  onError?: (error: { message: string }) => void;
}

declare global {
  interface Window {
    PaystackPop: new () => {
      resumeTransaction: (accessCode: string, callbacks?: PaystackResumeCallbacks) => unknown;
    };
  }
}

function usePaystackScript() {
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    const script = document.createElement('script');
    script.src = 'https://js.paystack.co/v2/inline.js';
    script.async = true;
    script.onload = () => setLoaded(true);
    document.body.appendChild(script);

    return () => {
      if (document.body.contains(script)) {
        document.body.removeChild(script);
      }
    };
  }, []);

  return loaded;
}

export function BillingPage() {
  const { user, organisation } = useAuthStore();
  const isPaystackLoaded = usePaystackScript();
  const [subscription, setSubscription] = useState<SubscriptionSummary | null>(null);
  const [memberCount, setMemberCount] = useState(0);
  const [matterCount, setMatterCount] = useState(0);
  const [billingHistory, setBillingHistory] = useState<BillingTransaction[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [checkoutPlan, setCheckoutPlan] = useState<PaidBillingPlan | null>(null);
  const [interval, setBillingInterval] = useState<BillingInterval>('monthly');
  const [isCancelling, setIsCancelling] = useState(false);
  const [intendedPlan] = useState(() => getIntendedPlan());
  const [isVerifyingCheckout, setIsVerifyingCheckout] = useState(false);
  const [checkoutMessage, setCheckoutMessage] = useState<{
    tone: 'success' | 'warning' | 'error';
    title: string;
    detail: string;
  } | null>(null);

  const loadBilling = async () => {
    setIsLoading(true);
    setError(null);

    try {
      const [subscriptionResponse, membersResponse, mattersResponse, historyResponse] = await Promise.all([
        getSubscription(),
        listMembers(),
        listMatters({ page_size: 1 }),
        getBillingHistory(),
      ]);

      setSubscription(subscriptionResponse);
      setMemberCount(subscriptionResponse.usage?.seats ?? membersResponse.length);
      setMatterCount(subscriptionResponse.usage?.active_matters ?? mattersResponse.total);
      if (subscriptionResponse.billing_interval) setBillingInterval(subscriptionResponse.billing_interval);
      else if (intendedPlan) setBillingInterval(intendedPlan.interval);
      setBillingHistory(historyResponse);
      return subscriptionResponse;
    } catch (err) {
      setError(extractErrorMessage(err, 'Unable to load billing information right now.'));
      return null;
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    void loadBilling();
  }, []);

  const currentPlanConfig = useMemo(() => {
    if (!subscription) {
      return null;
    }
    return PLANS.find((plan) => plan.id === subscription.plan) ?? PLANS[0];
  }, [subscription]);

  // Paid during the trial: the plan is booked and starts when the trial ends.
  const bookedPlan =
    subscription?.trial_active && subscription.plan !== 'free' && subscription.plan !== 'trial'
      ? subscription.plan
      : null;

  if (user?.role !== UserRole.ADMIN) {
    return (
      <div className="flex flex-col items-center justify-center py-20 text-center">
        <Crown className="mb-4 h-12 w-12 text-slate-300" />
        <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-50">Access Denied</h2>
        <p className="mt-1 text-sm text-slate-500">Only administrators can manage billing.</p>
      </div>
    );
  }

  const handleUpgrade = async (plan: PaidBillingPlan) => {
    if (!subscription) return;
    if (!isPaystackLoaded || !window.PaystackPop) {
      toast.error('Payment system is not ready yet. Please refresh or try again in a few seconds.');
      return;
    }

    setCheckoutPlan(plan);
    try {
      const checkoutData = await startCheckout(plan, interval);
      
      const popup = new window.PaystackPop();
      popup.resumeTransaction(checkoutData.access_code, {
        onSuccess: (transaction) => {
          setIsVerifyingCheckout(true);
          void (async () => {
            try {
              const result = await verifyCheckout(transaction.reference || checkoutData.reference);
              setSubscription(result.subscription);
              invalidateSubscriptionCache();
              const startsLater = !!result.subscription?.trial_active;
              setCheckoutMessage({
                tone: 'success',
                title: startsLater ? `${planName(result.plan)} plan booked` : `${planName(result.plan)} plan activated`,
                detail: startsLater
                  ? `Your payment was confirmed. The plan starts when your free trial ends on ${formatDate(result.subscription?.trial_ends_at)}, so you lose no trial days.`
                  : 'Your payment was confirmed and your subscription is now active.',
              });
              clearIntendedPlan();
              toast.success(
                startsLater
                  ? `Payment confirmed. ${planName(result.plan)} starts when your trial ends.`
                  : `Payment confirmed. Your ${planName(result.plan)} plan is active.`
              );
              await loadBilling();
            } catch (err) {
              console.error('Verification error:', err);
              handleApiError(err, 'Verification failed. We will update your account shortly via webhook.');
            } finally {
              setIsVerifyingCheckout(false);
              setCheckoutPlan(null);
            }
          })();
        },
        onCancel: () => {
          setCheckoutPlan(null);
          toast.info('Checkout closed.');
        },
        onError: (error) => {
          setCheckoutPlan(null);
          toast.error(error?.message || 'Paystack could not open checkout.');
        },
      });
    } catch (err) {
      console.error('Paystack Checkout Error:', err);
      handleApiError(err, 'Unable to start checkout right now.');
      setCheckoutPlan(null);
    }
  };

  const handleCancelSubscription = async () => {
    setIsCancelling(true);
    try {
      const result = await cancelSubscription();
      invalidateSubscriptionCache();
      toast.success('Subscription cancelled', {
        description: result.access_until
          ? `You keep your paid features until ${formatDate(result.access_until)}, then move to the Free plan.`
          : 'Your organisation has been moved to the Free plan.',
      });
      await loadBilling();
    } catch (err) {
      handleApiError(err, 'Unable to cancel your subscription right now.');
    } finally {
      setIsCancelling(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
          Subscription
        </h1>
        <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
          Your firm&apos;s Lawmate plan. Upgrade, renew or change it here. Client invoices are under Invoices.
        </p>
      </div>

      {checkoutMessage && (
        <Card
          className={cn(
            'border',
            checkoutMessage.tone === 'success' && 'border-emerald-200 bg-emerald-50/80 dark:border-emerald-800 dark:bg-emerald-950/20',
            checkoutMessage.tone === 'warning' && 'border-amber-200 bg-amber-50/80 dark:border-amber-800 dark:bg-amber-950/20',
            checkoutMessage.tone === 'error' && 'border-rose-200 bg-rose-50/80 dark:border-rose-800 dark:bg-rose-950/20'
          )}
        >
          <CardContent className="py-4">
            <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">{checkoutMessage.title}</p>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{checkoutMessage.detail}</p>
          </CardContent>
        </Card>
      )}

      {isLoading && !isVerifyingCheckout ? (
        <CardsSkeleton cards={3} label="Loading your subscription" />
      ) : isVerifyingCheckout ? (
        <Card className="border-slate-200/80 dark:border-slate-700/80">
          <CardContent className="flex items-center gap-3 py-10">
            <Loader2 className="h-5 w-5 animate-spin text-emerald-600" />
            <span className="text-sm text-slate-600 dark:text-slate-400">
              Confirming your Paystack payment...
            </span>
          </CardContent>
        </Card>
      ) : error || !subscription || !currentPlanConfig ? (
        <Card className="border-slate-200/80 dark:border-slate-700/80">
          <CardContent className="space-y-4 py-8">
            <p className="text-sm text-slate-600 dark:text-slate-400">
              {error || 'Billing information is currently unavailable.'}
            </p>
            <Button variant="outline" onClick={() => void loadBilling()}>
              Try Again
            </Button>
          </CardContent>
        </Card>
      ) : (
        <>
          <Card className="border-slate-200/80 dark:border-slate-700/80">
            <CardHeader className="pb-3">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <CardTitle className="text-lg">Current Plan</CardTitle>
                  <CardDescription className="mt-0.5">
                    Your subscription details and usage
                  </CardDescription>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {subscription.trial_active ? (
                    <Badge className={cn('border px-3 py-1 text-sm font-semibold', BADGE_CLASS.trial)}>
                      <Clock className="mr-1 h-3.5 w-3.5" />
                      {bookedPlan ? `Free trial, then ${planName(bookedPlan)}` : 'Free trial, all features'}
                    </Badge>
                  ) : (
                    <Badge className={cn('border px-3 py-1 text-sm font-semibold', BADGE_CLASS[currentPlanConfig.id])}>
                      {currentPlanConfig.name}
                    </Badge>
                  )}
                </div>
              </div>
            </CardHeader>
            <CardContent>
              <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5">
                <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-900">
                  <p className="mb-1 text-xs text-slate-500">Organisation</p>
                  <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                    {organisation?.name || 'Current organisation'}
                  </p>
                </div>
                <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-900">
                  <p className="mb-1 text-xs text-slate-500">Price</p>
                  <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                    {subscription.trial_active && !bookedPlan
                      ? 'Nothing to pay during the trial'
                      : subscription.amount_kobo === 0
                      ? 'Free'
                      : `₦${subscription.amount_ngn.toLocaleString('en-NG')}${
                          subscription.billing_interval === 'annually' ? '/year' : '/month'
                        }`}
                  </p>
                  {subscription.current_period_end && !subscription.plan_expires_at && (
                    <p className="mt-0.5 text-xs text-slate-500">Renews {formatDate(subscription.current_period_end)}</p>
                  )}
                </div>
                <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-900">
                  <p className="mb-1 text-xs text-slate-500">Active Features</p>
                  <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                    {[
                      subscription.features?.drive_integration ? 'Drive' : null,
                      subscription.features?.reports ? 'Reports' : null,
                    ]
                      .filter(Boolean)
                      .join(' · ') || 'Core features only'}
                  </p>
                </div>
              </div>

              {bookedPlan && subscription.trial_ends_at && (
                <div className="mb-4 flex items-center gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 dark:border-emerald-800 dark:bg-emerald-950/20">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                  <p className="text-sm text-emerald-800 dark:text-emerald-300">
                    Thank you. Your {planName(bookedPlan)} plan starts when your free trial ends on{' '}
                    {formatDate(subscription.trial_ends_at)}, and your payment covers you until{' '}
                    {formatDate(subscription.current_period_end)}. You keep every trial feature until then.
                  </p>
                </div>
              )}

              {subscription.trial_active && !bookedPlan && subscription.trial_ends_at && (
                <div className="mb-4 flex items-center gap-3 rounded-lg border border-purple-200 bg-purple-50 px-4 py-3 dark:border-purple-800 dark:bg-purple-950/20">
                  <Clock className="h-4 w-4 shrink-0 text-purple-600" />
                  <div className="text-sm">
                    <span className="font-medium text-purple-800 dark:text-purple-300">
                      Your free trial ends {formatDate(subscription.trial_ends_at)}.{' '}
                    </span>
                    <span className="text-purple-700 dark:text-purple-400">
                      Until then you have every feature. Choose a plan below to keep them. If you don&apos;t, the firm
                      moves to the Free plan (1 seat, 5 active matters, no Drive or reports). Nothing is deleted.
                    </span>
                  </div>
                </div>
              )}

              {subscription.plan_expires_at && (
                <div className="mb-4 flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 dark:border-amber-800 dark:bg-amber-950/20">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <p className="text-sm text-amber-800 dark:text-amber-300">
                    {subscription.plan_expiry_reason === 'payment_failed'
                      ? `Your last renewal payment failed. Update your card in Paystack or pay again below before ${formatDate(subscription.plan_expires_at)}, or the account moves to the Free plan.`
                      : `Your subscription is cancelled. You keep ${planName(subscription.plan)} features until ${formatDate(subscription.plan_expires_at)}, then the account moves to the Free plan.`}
                  </p>
                </div>
              )}

              {(subscription.over_limit?.seats || subscription.over_limit?.matters) && (
                <div className="mb-4 flex items-start gap-3 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 dark:border-rose-800 dark:bg-rose-950/20">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                  <p className="text-sm text-rose-800 dark:text-rose-300">
                    You are using more {subscription.over_limit?.seats ? 'seats' : 'active matters'} than the{' '}
                    {planName(subscription.effective_plan ?? subscription.plan)} plan includes. Existing work stays
                    available, but you can&apos;t add more until you upgrade or reduce usage.
                  </p>
                </div>
              )}

              <div className="space-y-4">
                <h4 className="text-sm font-semibold text-slate-900 dark:text-slate-100">Usage</h4>
                <UsageMeter
                  label="Seats"
                  current={memberCount}
                  limit={subscription.limits.max_seats}
                  unit="members"
                />
                <UsageMeter
                  label="Active Matters"
                  current={matterCount}
                  limit={subscription.limits.max_matters}
                  unit="matters"
                />
              </div>
            </CardContent>
          </Card>

          <div>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">Compare Plans</h2>
              <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1 dark:border-slate-700 dark:bg-slate-900">
                {(['monthly', 'annually'] as const).map((value) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setBillingInterval(value)}
                    className={cn(
                      'rounded-md px-3 py-1 text-xs font-medium transition-colors',
                      interval === value
                        ? 'bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-slate-50'
                        : 'text-slate-500 hover:text-slate-700 dark:text-slate-400'
                    )}
                  >
                    {value === 'monthly' ? 'Monthly' : 'Annual (2 months free)'}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5 pt-3">
              {PLANS.map((plan) => (
                <PlanCard
                  key={plan.id}
                  plan={plan}
                  currentPlan={bookedPlan ?? subscription.effective_plan ?? subscription.plan}
                  currentInterval={subscription.billing_interval}
                  interval={interval}
                  isBusy={checkoutPlan === plan.id}
                  isPicked={intendedPlan?.plan === plan.id && subscription.trial_active}
                  onUpgrade={handleUpgrade}
                />
              ))}
            </div>
          </div>

          <p className="text-sm text-slate-600 dark:text-slate-400">
            Questions about plans, or need more than 25 seats? Email{' '}
            <a className="font-medium text-emerald-700 underline dark:text-emerald-400" href={`mailto:${SUPPORT_EMAIL}`}>
              {SUPPORT_EMAIL}
            </a>
            {whatsappLink() && (
              <>
                {' '}or{' '}
                <a
                  className="font-medium text-emerald-700 underline dark:text-emerald-400"
                  href={whatsappLink() ?? undefined}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  message us on WhatsApp
                </a>
              </>
            )}
            .
          </p>

          <Card className="border-slate-200/80 dark:border-slate-700/80">
            <CardHeader className="pb-3">
              <CardTitle className="text-base font-semibold">Billing History</CardTitle>
              <CardDescription className="text-xs">
                Every successful payment on this organisation's account
              </CardDescription>
            </CardHeader>
            <CardContent>
              {billingHistory.length === 0 ? (
                <div className="flex items-start gap-3 rounded-lg bg-slate-50 p-4 dark:bg-slate-900">
                  <Receipt className="mt-0.5 h-5 w-5 shrink-0 text-slate-400" />
                  <p className="text-sm text-slate-500 dark:text-slate-400">
                    No payments yet. Charges will appear here as soon as a plan is activated.
                  </p>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-slate-100 text-left text-xs text-slate-500 dark:border-slate-800">
                        <th className="pb-2 font-medium">Date</th>
                        <th className="pb-2 font-medium">Plan</th>
                        <th className="pb-2 font-medium">Amount</th>
                        <th className="pb-2 font-medium">Status</th>
                        <th className="pb-2 font-medium">Reference</th>
                      </tr>
                    </thead>
                    <tbody>
                      {billingHistory.map((tx) => (
                        <tr key={tx.id} className="border-b border-slate-50 last:border-0 dark:border-slate-800/50">
                          <td className="py-2.5 text-slate-700 dark:text-slate-300">
                            {new Date(tx.paid_at).toLocaleDateString('en-NG', { day: 'numeric', month: 'short', year: 'numeric' })}
                          </td>
                          <td className="py-2.5 text-slate-700 dark:text-slate-300">
                            {tx.plan_name ?? planName(tx.plan)}
                            {tx.billing_interval === 'annually' ? ' (annual)' : ''}
                          </td>
                          <td className="py-2.5 text-slate-900 dark:text-slate-100">
                            ₦{tx.amount_ngn.toLocaleString('en-NG')}
                          </td>
                          <td className="py-2.5">
                            <Badge className="border-emerald-200 bg-emerald-50 text-xs capitalize text-emerald-700">
                              {tx.status}
                            </Badge>
                          </td>
                          <td className="py-2.5 font-mono text-xs text-slate-400">{tx.reference}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>

          {subscription.can_cancel && !subscription.plan_expires_at && (
            <div className="flex flex-wrap gap-3">
              <AlertDialog>
                <AlertDialogTrigger asChild>
                  <Button variant="outline" className="text-red-600 hover:text-red-600" disabled={isCancelling}>
                    <Ban className="mr-2 h-4 w-4" />
                    {isCancelling ? 'Cancelling...' : 'Cancel Subscription'}
                  </Button>
                </AlertDialogTrigger>
                <AlertDialogContent>
                  <AlertDialogHeader>
                    <AlertDialogTitle>Cancel your subscription?</AlertDialogTitle>
                    <AlertDialogDescription>
                      Paystack will stop charging your card. You keep your paid features until the end of
                      the period you have already paid for{subscription.current_period_end
                        ? ` (${formatDate(subscription.current_period_end)})`
                        : ''}, then your organisation moves to the Free plan.
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  <AlertDialogFooter>
                    <AlertDialogCancel>Keep Subscription</AlertDialogCancel>
                    <AlertDialogAction
                      className="bg-red-600 hover:bg-red-700"
                      onClick={() => void handleCancelSubscription()}
                    >
                      Cancel Subscription
                    </AlertDialogAction>
                  </AlertDialogFooter>
                </AlertDialogContent>
              </AlertDialog>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default BillingPage;
