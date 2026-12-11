// ============================================================================
// Lawmate - Dashboard Page
// Wired to live backend API — replaces mock data
// ============================================================================

'use client';

import { useEffect, useState, useCallback } from 'react';
import {
  Briefcase,
  CheckSquare,
  AlertTriangle,
  Users,
  TrendingUp,
  ArrowRight,
  Loader2,
  RefreshCw,
} from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/lib/auth-store';
import { navigate } from '@/lib/router';
import apiClient, { ApiClientError } from '@/lib/api-client';

import { listMatters } from '@/lib/api/matters';
import { listOverdueTasks, listMatterTasks } from '@/lib/api/tasks';
import { listMembers } from '@/lib/api/members';
import { listClients } from '@/lib/api/clients';
import { listNotes } from '@/lib/api/notes';
import { listCalendarEvents } from '@/lib/api/calendar';

import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { SetupChecklist } from '@/components/onboarding/setup-checklist';
import { UserRole } from '@/lib/types';
import { firmTimeZone } from '@/lib/datetime';

// ============================================================================
// Types
// ============================================================================

interface DashboardStats {
  openMatters: number;
  totalMatters: number;
  overdueTasks: number;
  pendingTasks: number;
  totalMembers: number;
  totalClients: number;
}

const ACTIVE_MATTER_STATUSES = ['intake', 'open', 'pending', 'in_review'] as const;

interface ActivityEntry {
  id: string;
  event_type: string;
  payload: Record<string, unknown>;
  actor_id: string | null;
  created_at: string;
  matter_id: string | null;
  // synthetic fields for non-matter-activity items
  _synthetic?: boolean;
}

interface OverdueTaskEntry {
  id: string;
  matter_id: string;
  matter_title: string;
  matter_reference_no: string;
  title: string;
  priority: 'low' | 'medium' | 'high';
  due_date: string;
}

// ============================================================================
// Helpers
// ============================================================================

function getPriorityColor(priority: string) {
  switch (priority) {
    case 'high': return 'bg-emerald-100 text-emerald-800 border-emerald-200';
    default: return 'bg-slate-100 text-slate-600 border-slate-200';
  }
}

function formatRelative(dateStr: string): string {
  const now = Date.now();
  const ts = new Date(dateStr).getTime();
  const diff = now - ts;
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return new Date(dateStr).toLocaleDateString('en-NG', { day: 'numeric', month: 'short' });
}

function formatEventType(type: string): string {
  return type
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function getEventColor(type: string): string {
  if (type.startsWith('matter')) return 'bg-emerald-500';
  if (type.startsWith('task')) return 'bg-blue-500';
  if (type.startsWith('document')) return 'bg-purple-500';
  if (type.startsWith('email') || type.startsWith('note')) return 'bg-amber-500';
  if (type.startsWith('status')) return 'bg-rose-500';
  return 'bg-slate-400';
}


// ============================================================================
// Stat Card
// ============================================================================

function StatCard({
  label,
  value,
  sub,
  onClick,
  loading,
}: {
  label: string;
  value: number | string;
  sub?: string;
  onClick?: () => void;
  loading?: boolean;
}) {
  return (
    <Card
      className={cn(
        'border-2 transition-all',
        onClick && 'cursor-pointer hover:border-primary/40'
      )}
      onClick={onClick}
    >
      <CardContent className="p-4">
        <p className="text-xs font-semibold uppercase tracking-wider text-primary truncate">{label}</p>
        {loading ? (
          <Skeleton className="h-7 w-16 mt-1.5" />
        ) : (
          <p className="text-[26px] leading-tight font-semibold text-foreground tabular-nums mt-0.5">{value}</p>
        )}
        {sub && !loading && (
          <p className="text-xs text-muted-foreground truncate mt-1">{sub}</p>
        )}
      </CardContent>
    </Card>
  );
}

// ============================================================================
// Dashboard Page
// ============================================================================

/** "Barr. Abbas" when a title is set in Settings, otherwise the first name. */
function greetingName(user: { title?: string; first_name?: string; last_name?: string } | null | undefined): string {
  if (!user) return 'there';
  const title = user.title?.trim();
  const surname = user.last_name || user.first_name || '';
  // SAN follows the name ("Okafor, SAN"); every other title comes before it.
  if (title && /^SAN$/i.test(title)) return surname ? `${surname}, SAN` : 'there';
  if (title) return `${title} ${surname}`.trim();
  return user.first_name || 'there';
}

export function DashboardPage() {
  const { user, organisation } = useAuthStore();

  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [overdueTasks, setOverdueTasks] = useState<OverdueTaskEntry[]>([]);
  const [recentActivity, setRecentActivity] = useState<ActivityEntry[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) setIsLoading(true);
    else setIsRefreshing(true);
    setError(null);

    try {
      // Fetch stats in parallel
      const [mattersRes, overdueRes, membersRes, clientsRes] = await Promise.all([
        listMatters({ page_size: 1 }),
        listOverdueTasks({ page_size: 5 }),
        listMembers(),
        listClients({ page_size: 1 }),
      ]);

      // Count active matters: everything not closed or archived, intake included
      const activeCounts = await Promise.all(
        ACTIVE_MATTER_STATUSES.map((status) => listMatters({ status, page_size: 1 }))
      );
      const activeMatters = activeCounts.reduce((sum, res) => sum + res.total, 0);

      // Count pending tasks across all matters (approximation via overdue endpoint)
      const pendingRes = await listOverdueTasks({ page_size: 100 });

      setStats({
        openMatters: activeMatters,
        totalMatters: mattersRes.total,
        overdueTasks: overdueRes.total,
        pendingTasks: pendingRes.total,
        totalMembers: membersRes.length,
        totalClients: clientsRes.total,
      });

      setOverdueTasks(overdueRes.items.slice(0, 5));

      // Build activity feed from three sources in parallel:
      // 1. Matter activity logs from the most recently updated active matters
      // 2. Recent notes (note_created synthetic entries)
      // 3. Upcoming calendar events (calendar_event synthetic entries)
      const allActivity: ActivityEntry[] = [];

      // Source 1 — matter activity logs
      if (activeMatters > 0) {
        const recent = await listMatters({ page_size: 20 });
        const recentActive = recent.items
          .filter((m) => (ACTIVE_MATTER_STATUSES as readonly string[]).includes(m.status))
          .slice(0, 5);
        const activityResults = await Promise.allSettled(
          recentActive.map((m) =>
            apiClient.get<{ items: ActivityEntry[]; total: number }>(
              `/matters/${m.id}/activity`,
              { page_size: 8 }
            )
          )
        );
        activityResults
          .filter((r): r is PromiseFulfilledResult<{ items: ActivityEntry[]; total: number }> => r.status === 'fulfilled')
          .flatMap((r) => r.value.items)
          .forEach((e) => allActivity.push(e));
      }

      // Source 2 — recent notes
      try {
        const recentNotes = await listNotes({ limit: 5 });
        recentNotes.forEach((n) => {
          allActivity.push({
            id: `note-${n.id}`,
            event_type: 'note_created',
            payload: { title: n.title, note_type: n.note_type },
            actor_id: n.author_id ?? null,
            created_at: n.created_at,
            matter_id: n.matter_id ?? null,
            _synthetic: true,
          });
        });
      } catch { /* non-fatal */ }

      // Source 3 — upcoming calendar events (next 7 days)
      try {
        const now = new Date();
        const week = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000);
        const calRes = await listCalendarEvents({
          starts_from: now.toISOString(),
          ends_before: week.toISOString(),
        });
        calRes.items.slice(0, 5).forEach((ev) => {
          allActivity.push({
            id: `cal-${ev.id}`,
            event_type: 'calendar_event_upcoming',
            payload: { title: ev.title, event_type: ev.event_type, starts_at: ev.starts_at },
            actor_id: ev.created_by ?? null,
            created_at: ev.starts_at,
            matter_id: ev.matter_id,
            _synthetic: true,
          });
        });
      } catch { /* non-fatal */ }

      // Sort newest first, cap at 10
      allActivity.sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime());
      setRecentActivity(allActivity.slice(0, 10));
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.detail : 'Could not load dashboard data.';
      setError(msg);
      if (!silent) toast.error(msg);
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const greeting = () => {
    const h = Number(
      new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone: firmTimeZone() }).format(new Date())
    );
    if (h < 12) return 'Good morning';
    if (h < 17) return 'Good afternoon';
    return 'Good evening';
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-[26px] font-semibold tracking-tight text-foreground">
            {greeting()}, {greetingName(user)}
          </h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {organisation?.name} ·{' '}
            {new Date().toLocaleDateString('en-NG', { weekday: 'long', day: 'numeric', month: 'long', timeZone: firmTimeZone() })}
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void load(true)}
          disabled={isRefreshing}
        >
          <RefreshCw className={cn('h-4 w-4 mr-2', isRefreshing && 'animate-spin')} />
          Refresh
        </Button>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700 dark:border-red-800 dark:bg-red-950/20 dark:text-red-400">
          {error}{' '}
          <button onClick={() => void load()} className="underline font-medium">Retry</button>
        </div>
      )}

      <SetupChecklist
        clients={stats?.totalClients ?? 0}
        matters={stats?.totalMatters ?? 0}
        members={stats?.totalMembers ?? 0}
        isAdmin={user?.role === UserRole.ADMIN}
        loading={isLoading || !stats}
      />

      {/* Stats Grid: hidden for a brand-new firm, where every tile would read 0 */}
      <div
        className={cn(
          'grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6',
          !isLoading && stats && stats.totalMatters === 0 && stats.totalClients === 0 && 'hidden'
        )}
      >
        <StatCard
          label="Active Matters"
          value={stats?.openMatters ?? 0}
          loading={isLoading}
          onClick={() => navigate('/matters')}
        />
        <StatCard
          label="Total Matters"
          value={stats?.totalMatters ?? 0}
          loading={isLoading}
          onClick={() => navigate('/matters')}
        />
        <StatCard
          label="Overdue Tasks"
          value={stats?.overdueTasks ?? 0}
          loading={isLoading}
          onClick={() => navigate('/tasks')}
        />
        <StatCard
          label="Pending Tasks"
          value={stats?.pendingTasks ?? 0}
          loading={isLoading}
          onClick={() => navigate('/tasks')}
        />
        <StatCard
          label="Team Members"
          value={stats?.totalMembers ?? 0}
          loading={isLoading}
          onClick={() => navigate('/admin/team')}
        />
        <StatCard
          label="Clients"
          value={stats?.totalClients ?? 0}
          loading={isLoading}
          onClick={() => navigate('/clients')}
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Overdue Tasks */}
        <Card className="border-slate-200/80 dark:border-slate-700/80">
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-primary" />
                <CardTitle className="text-base font-semibold">Overdue Tasks</CardTitle>
              </div>
              <Button variant="ghost" size="sm" className="h-7 text-xs" onClick={() => navigate('/tasks')}>
                View all <ArrowRight className="h-3 w-3 ml-1" />
              </Button>
            </div>
            <CardDescription className="text-xs">Tasks past their due date across all matters</CardDescription>
          </CardHeader>
          <CardContent>
            {isLoading ? (
              <div className="space-y-3">
                {[1, 2, 3].map((i) => <Skeleton key={i} className="h-12 w-full" />)}
              </div>
            ) : overdueTasks.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 text-center">
                <CheckSquare className="h-10 w-10 text-emerald-300 mb-2" />
                <p className="text-sm font-medium text-slate-600 dark:text-slate-400">No overdue tasks</p>
                <p className="text-xs text-slate-400 mt-0.5">You&apos;re all caught up!</p>
              </div>
            ) : (
              <div className="space-y-2">
                {overdueTasks.map((task) => {
                  const daysOverdue = Math.floor(
                    (Date.now() - new Date(task.due_date).getTime()) / (1000 * 60 * 60 * 24)
                  );
                  return (
                    <div
                      key={task.id}
                      className="flex items-start gap-3 rounded-md border border-border p-2.5 cursor-pointer hover:border-primary/40 transition-colors"
                      onClick={() => navigate(`/matters/${task.matter_id}`)}
                    >
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-foreground truncate">{task.title}</p>
                        <p className="text-[12.5px] text-muted-foreground truncate">
                          {task.matter_reference_no} · {task.matter_title}
                        </p>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <Badge className={cn('border text-xs font-semibold px-1.5 py-0', getPriorityColor(task.priority))}>
                          {task.priority}
                        </Badge>
                        <span className="text-xs text-emerald-700 dark:text-primary font-medium whitespace-nowrap">
                          {daysOverdue}d late
                        </span>
                      </div>
                    </div>
                  );
                })}
                {(stats?.overdueTasks ?? 0) > 5 && (
                  <button
                    className="w-full pt-1 text-xs text-emerald-600 hover:text-emerald-700 dark:text-emerald-400 text-center"
                    onClick={() => navigate('/tasks')}
                  >
                    + {(stats?.overdueTasks ?? 0) - 5} more overdue tasks
                  </button>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Recent Activity */}
        <Card className="border-slate-200/80 dark:border-slate-700/80">
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-primary" />
                <CardTitle className="text-base font-semibold">Recent Activity</CardTitle>
              </div>
            </div>
            <CardDescription className="text-xs">Latest events across matters, notes, and upcoming calendar items</CardDescription>
          </CardHeader>
          <CardContent>
            {isLoading ? (
              <div className="space-y-4">
                {[1, 2, 3, 4].map((i) => (
                  <div key={i} className="flex items-start gap-3">
                    <Skeleton className="h-2 w-2 rounded-full mt-1.5 shrink-0" />
                    <div className="space-y-1 flex-1">
                      <Skeleton className="h-4 w-3/4" />
                      <Skeleton className="h-3 w-1/2" />
                    </div>
                  </div>
                ))}
              </div>
            ) : recentActivity.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 text-center">
                <TrendingUp className="h-10 w-10 text-slate-200 mb-2" />
                <p className="text-sm font-medium text-slate-600 dark:text-slate-400">No recent activity</p>
                <p className="text-xs text-slate-400 mt-0.5">Events will appear here as you work on matters</p>
              </div>
            ) : (
              <div className="space-y-1">
                {recentActivity.map((entry) => (
                  <div
                    key={entry.id}
                    className="flex items-start gap-3 rounded-lg p-2 hover:bg-slate-50 dark:hover:bg-slate-900/50 cursor-pointer transition-colors"
                    onClick={() => {
                      if (entry.event_type === 'note_created') { navigate('/notes'); }
                      else if (entry.matter_id) { navigate(`/matters/${entry.matter_id}`); }
                    }}
                  >
                    <div className={cn('mt-1.5 h-2 w-2 rounded-full shrink-0', getEventColor(entry.event_type))} />
                    <div className="min-w-0 flex-1">
                      <p className="text-sm text-slate-700 dark:text-slate-300">
                        {formatEventType(entry.event_type)}
                        {Boolean(entry.payload?.title) && (
                          <span className="text-slate-500"> · {String(entry.payload.title)}</span>
                        )}
                      </p>
                      <p className="text-xs text-slate-400">{formatRelative(entry.created_at)}</p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Quick Actions */}
      <Card className="border-slate-200/80 dark:border-slate-700/80">
        <CardHeader className="pb-3">
          <CardTitle className="text-base font-semibold">Quick Actions</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap gap-3">
            <Button onClick={() => navigate('/matters/new')}>
              <Briefcase className="h-4 w-4 mr-2" />
              New Matter
            </Button>
            <Button variant="outline" onClick={() => navigate('/clients/new')}>
              <Users className="h-4 w-4 mr-2" />
              New Client
            </Button>
            <Button variant="outline" onClick={() => navigate('/tasks')}>
              <CheckSquare className="h-4 w-4 mr-2" />
              View Tasks
            </Button>
            <Button variant="outline" onClick={() => navigate('/reports')}>
              <TrendingUp className="h-4 w-4 mr-2" />
              Generate Report
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

export default DashboardPage;
