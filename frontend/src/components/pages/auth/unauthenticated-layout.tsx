// ============================================================================
// Lawmate - Unauthenticated Layout
// Wrapper layout for all authentication pages
// ============================================================================

'use client';

import React from 'react';
import { ThemeToggle } from '@/components/ui/theme-toggle';

interface UnauthenticatedLayoutProps {
  children: React.ReactNode;
}

export function UnauthenticatedLayout({ children }: UnauthenticatedLayoutProps) {
  return (
    <div className="relative min-h-screen flex flex-col items-center justify-center bg-background text-foreground p-4 overflow-hidden">
      {/* Theme Toggle */}
      <div className="absolute top-4 right-4 z-50">
        <ThemeToggle />
      </div>

      {/* Background decorative elements */}
      <div className="absolute inset-0 overflow-hidden pointer-events-none">
        {/* Soft brand-coloured glow, the same brown as the landing page */}
        <div className="absolute -top-40 -right-40 w-96 h-96 rounded-full bg-primary/10 blur-3xl" />
        <div className="absolute -bottom-40 -left-40 w-96 h-96 rounded-full bg-primary/5 blur-3xl" />
      </div>

      {/* Main content area */}
      <div className="relative z-10 flex flex-col items-center w-full max-w-md">
        {/* Logo / Branding */}
        <a href="/" className="flex flex-col items-center mb-8 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label="Lawmate home page">
          <img src="/logo.svg" alt="" className="h-16 w-16 mb-4 shadow-lg shadow-black/10 rounded-2xl" />
          <span className="text-2xl font-bold text-foreground tracking-tight">Lawmate</span>
          <span className="text-sm text-muted-foreground mt-1 text-center">
            Keep every case, deadline and invoice in one place
          </span>
        </a>

        {/* Page content (Card) */}
        <div className="w-full">
          {children}
        </div>

        {/* Footer */}
        <div className="mt-8 text-center space-y-1">
          <p className="text-xs text-slate-400 dark:text-slate-500">
            &copy; {new Date().getFullYear()} Lawmate. All rights reserved.
          </p>
          <p className="text-xs text-slate-400 dark:text-slate-500">
            Built for Nigerian legal practice.
          </p>
        </div>
      </div>
    </div>
  );
}

export default UnauthenticatedLayout;
