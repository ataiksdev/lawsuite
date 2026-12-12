'use client';

import React, { useEffect, useRef } from 'react';
import { AppShell } from '@/components/layout/app-shell';
import { useCurrentRoute, isAuthRoute, isAppPath, navigate } from '@/lib/router';
import { useAuthStore } from '@/lib/auth-store';
import apiClient from '@/lib/api-client';
import { Scale } from 'lucide-react';

// Auth Pages
import { LoginPage } from '@/components/pages/auth/login-page';
import { RegisterPage } from '@/components/pages/auth/register-page';
import { AcceptInvitePage } from '@/components/pages/auth/accept-invite-page';
import { ForgotPasswordPage } from '@/components/pages/auth/forgot-password-page';
import { ResetPasswordPage } from '@/components/pages/auth/reset-password-page';
import { OnboardingPage } from '@/components/pages/auth/onboarding-page';
import { LandingPage } from '@/components/pages/landing/landing-page';
import { LegalPage, isLegalPath } from '@/components/pages/legal/legal-page';

// Dashboard Page
import { DashboardPage } from '@/components/pages/dashboard/dashboard-page';

// Client Pages
import { ClientListPage } from '@/components/pages/clients/client-list-page';
import { ClientFormPage } from '@/components/pages/clients/client-form-page';
import { ClientDetailPage } from '@/components/pages/clients/client-detail-page';

// Lead Pages
import { LeadListPage } from '@/components/pages/leads/lead-list-page';
import { LeadFormPage } from '@/components/pages/leads/lead-form-page';
import { LeadDetailPage } from '@/components/pages/leads/lead-detail-page';

// Matter Pages
import { MatterListPage } from '@/components/pages/matters/matter-list-page';
import { MatterFormPage } from '@/components/pages/matters/matter-form-page';
import { MatterDetailPage } from '@/components/pages/matters/matter-detail-page';
import { CalendarPage } from '@/components/pages/calendar/calendar-page';
import { NotesPage } from '@/components/pages/notes/notes-page';

// Admin Pages
import { TeamPage } from '@/components/pages/admin/team-page';
import { IntegrationsPage } from '@/components/pages/admin/integrations-page';
import { BillingPage } from '@/components/pages/admin/billing-page';
import { AdminSettingsPage } from '@/components/pages/admin/admin-settings-page';

// Invoice Pages (admin-only)
import { InvoiceListPage } from '@/components/pages/invoices/invoice-list-page';
import { InvoiceDetailPage } from '@/components/pages/invoices/invoice-detail-page';
import { FinanceDashboardPage } from '@/components/pages/finance/finance-dashboard-page';
import { AuditLogPage } from '@/components/pages/admin/audit-log-page';

// Tasks Page
import { KanbanPage } from '@/components/pages/tasks/kanban-page';

// Reports Page
import { ReportsPage } from '@/components/pages/reports/reports-page';

// Documents Page
import { DocumentsPage } from '@/components/pages/documents/documents-page';

// Settings Page
import { UserSettingsPage } from '@/components/pages/settings/user-settings-page';

// Platform Admin Portal
import { PlatformAdminPage } from '@/components/pages/platform/platform-admin-page';

// ============================================================================
// 404 Page Component
// ============================================================================

function NotFoundPage({ route, signedIn = true }: { route: string; signedIn?: boolean }) {
  return (
    <div className="flex flex-col items-center justify-center px-4 py-20 text-center">
      <div className="rounded-2xl bg-emerald-50 dark:bg-emerald-950/20 p-6 mb-6">
        <Scale className="h-12 w-12 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
      </div>
      <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-50 mb-2">
        Page not found
      </h1>
      <p className="text-slate-500 dark:text-slate-400 max-w-md mb-6">
        There is no page at <code className="font-mono break-all bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded">{route}</code>.
      </p>
      <button
        onClick={() => navigate('/')}
        className="px-4 py-2 bg-emerald-600 text-white rounded-lg hover:bg-emerald-700 transition-colors"
      >
        {signedIn ? 'Go to Dashboard' : 'Go to the home page'}
      </button>
    </div>
  );
}

// ============================================================================
// Auth Router — renders the correct auth page based on the current route
// ============================================================================

export const AUTH_ROUTES_EXTRA = [
  '/onboarding',
];

function decodeBase64Url(value: string): string {
  const normalized = value
    .replace(/-/g, '+')
    .replace(/_/g, '/')
    .padEnd(Math.ceil(value.length / 4) * 4, '=');

  return atob(normalized);
}

function AuthRouter({ route, isAuthenticated }: { route: string; isAuthenticated: boolean }) {
  if (isAuthenticated) return null;
  const path = route.split('?')[0];
  if (path === '/' || path === '') return <LandingPage />;
  if (path === '/pricing') return <LandingPage initialSection="pricing" />;
  if (path === '/register') return <RegisterPage />;
  if (path === '/forgot-password') return <ForgotPasswordPage />;
  if (path === '/reset-password') return <ResetPasswordPage />;
  if (path === '/accept-invite') return <AcceptInvitePage />;
  if (path === '/onboarding') return <OnboardingPage />;
  if (path === '/login' || isAppPath(path)) return <LoginPage />;
  return (
    <div className="min-h-screen bg-background">
      <NotFoundPage route={path} signedIn={false} />
    </div>
  );
}

// ============================================================================
// App Router — renders the correct page based on the current route
// ============================================================================

function AppRouter({ route }: { route: string }) {
  // Dashboard
  if (route === '/' || route === '') return <DashboardPage />;

  // Client routes
  if (route === '/clients' || route === '/clients/') return <ClientListPage />;
  if (route === '/clients/new' || route === '/clients/new/') return <ClientFormPage />;
  if (route.match(/^\/clients\/([^/]+)\/edit\/?$/)) return <ClientFormPage />;
  if (route.match(/^\/clients\/([^/]+)\/?$/)) return <ClientDetailPage />;

  // Lead routes
  if (route === '/leads' || route === '/leads/') return <LeadListPage />;
  if (route === '/leads/new' || route === '/leads/new/') return <LeadFormPage />;
  if (route.match(/^\/leads\/([^/]+)\/edit\/?$/)) return <LeadFormPage />;
  if (route.match(/^\/leads\/([^/]+)\/?$/)) return <LeadDetailPage />;

  // Matter routes
  if (route === '/matters' || route === '/matters/') return <MatterListPage />;
  if (route === '/matters/new' || route === '/matters/new/') return <MatterFormPage />;
  if (route.match(/^\/matters\/([^/]+)\/edit\/?$/)) return <MatterFormPage />;
  if (route.match(/^\/matters\/([^/]+)\/?$/)) return <MatterDetailPage />;

  if (route === '/calendar' || route === '/calendar/') return <CalendarPage />;
  if (route === '/notes' || route === '/notes/') return <NotesPage />;

  // Tasks — Kanban board
  if (route === '/tasks' || route === '/tasks/') return <KanbanPage />;

  // Documents — cross-matter document browser
  if (route === '/documents' || route === '/documents/') return <DocumentsPage />;

  // Reports
  if (route === '/reports' || route === '/reports/') return <ReportsPage />;

  // Admin routes
  if (route === '/admin/team' || route === '/admin/team/') return <TeamPage />;
  if (route === '/admin/integrations' || route === '/admin/integrations/') return <IntegrationsPage />;
  if (route === '/admin/billing' || route === '/admin/billing/') return <BillingPage />;
  if (route === '/admin/settings' || route === '/admin/settings/') return <AdminSettingsPage />;
  if (route === '/admin/finance' || route === '/admin/finance/') return <FinanceDashboardPage />;
  if (route === '/admin/audit-log' || route === '/admin/audit-log/') return <AuditLogPage />;
  if (route === '/admin/invoices' || route === '/admin/invoices/') return <InvoiceListPage />;
  if (route.match(/^\/admin\/invoices\/([^/]+)\/?$/)) return <InvoiceDetailPage />;
  if (route.match(/^\/admin\/?$/)) return <TeamPage />;

  // Settings
  if (route === '/settings' || route === '/settings/') return <UserSettingsPage />;
  if (route === '/settings/integrations' || route === '/settings/integrations/') return <IntegrationsPage />;
  if (route === '/settings/billing' || route === '/settings/billing/') return <BillingPage />;
  if (route === '/pricing' || route === '/pricing/') return <BillingPage />;

  // Platform Admin Portal (operator-only)
  if (route === '/platform' || route === '/platform/') return <PlatformAdminPage />;

  // 404
  return <NotFoundPage route={route} />;
}

// ============================================================================
// Main Page — SPA Shell
// ============================================================================

export default function Home() {
  const currentRoute = useCurrentRoute();
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const hasInitializedRef = useRef(false);

  // Initialize auth from storage on mount
  // Also handle Google OAuth callback token payloads before the hash router finishes hydrating.
  useEffect(() => {
    if (!hasInitializedRef.current) {
      hasInitializedRef.current = true;

      const params = new URLSearchParams(window.location.search);
      const hash = window.location.hash;
      const hashParams = new URLSearchParams(hash.includes('?') ? hash.split('?')[1] : '');
      const tokensParam = params.get('tokens') || hashParams.get('tokens');

      if (tokensParam) {
        try {
          const decoded = JSON.parse(decodeBase64Url(tokensParam));
          // The refresh token never travels in the URL — GET /auth/google/callback
          // sets it as an httpOnly cookie directly on this redirect. Only the
          // short-lived access token is here.
          if (decoded.access_token) {
            apiClient.setAccessToken(decoded.access_token);
            // Clear the tokens from the URL then load auth
            window.history.replaceState(null, '', window.location.pathname + window.location.hash.split('?')[0]);
            const store = useAuthStore.getState();
            store.refreshAuth();
            // Force navigate to home after a small delay to ensure store update is reflected
            setTimeout(() => navigate('/'), 0);
            return;
          }
        } catch {
          // Invalid base64 — fall through to normal flow
        }
      }

      // No tokens in the URL — if this browser looks like it was logged in
      // before (persisted by zustand under the 'lawsuite-auth' key), try to
      // silently restore the session from the httpOnly refresh cookie. A
      // fresh/logged-out visitor has isAuthenticated: false persisted, so
      // this skips a wasted round-trip for them.
      if (useAuthStore.getState().isAuthenticated) {
        useAuthStore.getState().loadFromStorage();
      }
    }
  }, []);

  // Terms and Privacy are public and readable whether or not you are signed in
  if (isLegalPath(currentRoute)) {
    return <LegalPage path={currentRoute} />;
  }

  // If on an auth route or not authenticated, show auth pages
  if (!isAuthenticated || isAuthRoute(currentRoute)) {
    // If authenticated and trying to access auth route, redirect to their default landing
    if (isAuthenticated && isAuthRoute(currentRoute)) {
      const { user } = useAuthStore.getState();
      const defaultRoute = user?.role === 'admin' ? '/' : '/tasks';
      setTimeout(() => navigate(defaultRoute), 0);
      return null;
    }
    return <AuthRouter route={currentRoute} isAuthenticated={isAuthenticated} />;
  }

  return (
    <AppShell>
      <AppRouter route={currentRoute} />
    </AppShell>
  );
}
