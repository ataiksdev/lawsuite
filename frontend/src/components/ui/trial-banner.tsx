// ============================================================================
// Lawmate - Trial Banner
// Shows trial status and days remaining at the top of the app shell
// ============================================================================

'use client';

import React from 'react';
import { AlertTriangle, Crown, X } from 'lucide-react';
import { useState } from 'react';
import { cn } from '@/lib/utils';
import { useSubscription } from '@/hooks/use-subscription';
import { navigate } from '@/lib/router';
import { getIntendedPlan } from '@/lib/intended-plan';
import { planName } from '@/lib/plans';

export function TrialBanner() {
  const { subscription, isOnTrial, trialDaysRemaining, isLoading } = useSubscription();
  const [dismissed, setDismissed] = useState(false);

  // Already paid during the trial: the plan starts when the trial ends, nothing to nag about.
  const paidPlanBooked = !!subscription && subscription.plan !== 'free' && subscription.plan !== 'trial';
  if (isLoading || !isOnTrial || trialDaysRemaining === null || dismissed || paidPlanBooked) return null;

  const daysLeft = trialDaysRemaining;
  const intended = getIntendedPlan();
  const isUrgent = daysLeft <= 5;

  return (
    <div
      className={cn(
        'flex items-center justify-between gap-3 px-4 py-1 text-sm',
        isUrgent
          ? 'bg-amber-50 border-b border-amber-200 text-amber-800 dark:bg-amber-950/30 dark:border-amber-800 dark:text-amber-300'
          : 'bg-emerald-50 border-b border-emerald-200 text-emerald-800 dark:bg-emerald-950/30 dark:border-emerald-800 dark:text-emerald-300'
      )}
    >
      <div className="flex items-center gap-2">
        {isUrgent ? (
          <AlertTriangle className="h-4 w-4 shrink-0" />
        ) : (
          <Crown className="h-4 w-4 shrink-0" />
        )}
        <span>
          {daysLeft === 0 ? (
            <>Your free trial <strong>expires today</strong>. Upgrade to keep all features.</>
          ) : (
            <>
              Your free trial ends in{' '}
              <strong>{daysLeft} {daysLeft === 1 ? 'day' : 'days'}</strong>.
              {intended
                ? ` You picked ${planName(intended.plan)}; subscribe any time and you won't lose any trial days.`
                : ' You have every feature until then.'}
            </>
          )}
        </span>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <button
          onClick={() => navigate('/admin/billing')}
          className={cn(
            'min-h-[44px] px-2 text-xs font-semibold underline-offset-2 hover:underline',
            isUrgent ? 'text-amber-900 dark:text-amber-200' : 'text-emerald-900 dark:text-emerald-200'
          )}
        >
          {intended ? `Subscribe to ${planName(intended.plan)}` : 'Choose a plan'}
        </button>
        <button
          onClick={() => setDismissed(true)}
          className="flex h-11 w-11 items-center justify-center text-current opacity-60 hover:opacity-100 transition-opacity"
          aria-label="Hide trial reminder"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}
