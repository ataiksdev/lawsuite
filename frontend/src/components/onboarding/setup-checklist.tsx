'use client';

// "Get set up" card shown at the top of the dashboard until a new firm has
// done the few things that make Lawmate useful. Hidden for good once every
// step is done or the user dismisses it.

import { useEffect, useState } from 'react';
import { CheckCircle2, Circle, X } from 'lucide-react';
import { navigate } from '@/lib/router';
import { listCalendarEvents } from '@/lib/api/calendar';
import { getGoogleIntegrationStatus } from '@/lib/api/integrations';
import { useAuthStore } from '@/lib/auth-store';
import { PLANS } from '@/lib/plans';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';

const DISMISS_KEY = 'lawmate.setupChecklistDismissed';

interface Props {
  clients: number;
  matters: number;
  members: number;
  isAdmin: boolean;
  loading: boolean;
}

interface Step {
  id: string;
  label: string;
  hint: string;
  done: boolean;
  action: string;
  path: string;
}

function readDismissed(): boolean {
  try {
    return localStorage.getItem(DISMISS_KEY) === '1';
  } catch {
    return false;
  }
}

export function SetupChecklist({ clients, matters, members, isAdmin, loading }: Props) {
  const [dismissed, setDismissed] = useState(readDismissed);
  const plan = useAuthStore((state) => state.organisation?.plan);
  // Only suggest inviting a colleague when the plan has room for one.
  const maxSeats = PLANS.find((entry) => entry.id === plan)?.max_seats;
  const canInvite = maxSeats !== 1;
  const [eventFound, setHasEvent] = useState<boolean | null>(null);
  const [driveConnected, setDriveConnected] = useState<boolean | null>(null);
  // A court date needs a matter, so with no matters there is nothing to look up.
  const hasEvent = matters === 0 ? false : eventFound;

  useEffect(() => {
    if (dismissed || loading || matters === 0) return;
    listCalendarEvents()
      .then((res) => setHasEvent(res.total > 0))
      .catch(() => setHasEvent(false));
  }, [dismissed, loading, matters]);

  useEffect(() => {
    if (dismissed || !isAdmin) return;
    getGoogleIntegrationStatus()
      .then((res) => setDriveConnected(res.connected))
      .catch(() => setDriveConnected(false));
  }, [dismissed, isAdmin]);

  if (dismissed || loading || hasEvent === null) return null;

  const steps: Step[] = [
    { id: 'client', label: 'Add your first client', hint: 'Every matter belongs to a client.', done: clients > 0, action: 'Add client', path: '/clients/new' },
    { id: 'matter', label: 'Open a matter', hint: 'Tasks, documents, notes and dates attach to it.', done: matters > 0, action: 'New matter', path: '/matters/new' },
    { id: 'event', label: 'Add a court date or deadline', hint: 'Open a matter, then use Add court date on its Court dates tab.', done: hasEvent, action: 'Open matters', path: '/matters' },
  ];
  if (canInvite && isAdmin) {
    steps.push({ id: 'team', label: 'Invite a colleague', hint: 'Give them Admin, Member or Viewer access.', done: members > 1, action: 'Invite', path: '/admin/team' });
  }
  if (isAdmin && driveConnected !== null) {
    steps.push({
      id: 'drive',
      label: 'Connect Google Drive',
      hint: 'Keep each matter’s documents in your firm’s Drive.',
      done: driveConnected,
      action: 'Connect',
      path: '/admin/integrations',
    });
  }

  const doneCount = steps.filter((s) => s.done).length;
  if (doneCount === steps.length) return null;

  const dismiss = () => {
    setDismissed(true);
    try {
      localStorage.setItem(DISMISS_KEY, '1');
    } catch {
      // ignore
    }
  };

  return (
    <Card className="border-emerald-200 dark:border-emerald-900/50">
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle className="text-base font-semibold">Get set up</CardTitle>
            <CardDescription>
              {doneCount} of {steps.length} done. These take about five minutes.
            </CardDescription>
          </div>
          <button
            type="button"
            onClick={dismiss}
            aria-label="Hide the setup checklist"
            className="-m-2 flex h-11 w-11 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </CardHeader>
      <CardContent>
        <ol className="divide-y divide-border">
          {steps.map((step) => (
            <li key={step.id} className="flex items-center gap-3 py-2.5">
              {step.done ? (
                <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" aria-hidden="true" />
              ) : (
                <Circle className="h-5 w-5 shrink-0 text-muted-foreground" aria-hidden="true" />
              )}
              <div className="min-w-0 flex-1">
                <p className={step.done ? 'text-sm text-muted-foreground line-through' : 'text-sm font-medium text-foreground'}>
                  {step.label}
                  <span className="sr-only">{step.done ? ' (done)' : ' (to do)'}</span>
                </p>
                {!step.done && <p className="text-xs text-muted-foreground">{step.hint}</p>}
              </div>
              {!step.done && (
                <Button size="sm" variant="outline" className="h-9 shrink-0" onClick={() => navigate(step.path)}>
                  {step.action}
                </Button>
              )}
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}
