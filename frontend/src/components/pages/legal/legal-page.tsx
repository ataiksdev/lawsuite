'use client';

import { navigate } from '@/lib/router';
import { Button } from '@/components/ui/button';
import {
  LEGAL_EFFECTIVE_DATE,
  LEGAL_VERSION,
  PRIVACY_POLICY,
  TERMS_OF_SERVICE,
  type LegalDocument,
} from '@/lib/legal-content';

export const LEGAL_PATHS = ['/terms', '/privacy'] as const;

export function isLegalPath(path: string): boolean {
  return (LEGAL_PATHS as readonly string[]).includes(path.split('?')[0].replace(/\/$/, ''));
}

/** Public page for the Terms of Service or Privacy Policy, readable signed in or out. */
export function LegalPage({ path }: { path: string }) {
  const doc: LegalDocument = path.startsWith('/privacy') ? PRIVACY_POLICY : TERMS_OF_SERVICE;
  const other = doc === PRIVACY_POLICY
    ? { label: 'Terms of Service', path: '/terms' }
    : { label: 'Privacy Policy', path: '/privacy' };

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b border-border">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-6 py-4">
          <button className="flex items-center gap-2 font-semibold" onClick={() => navigate('/')}>
            <img src="/logo.svg" alt="" className="h-5 w-5" />
            Lawmate
          </button>
          <Button variant="ghost" size="sm" onClick={() => window.history.length > 1 ? window.history.back() : navigate('/')}>
            Back
          </Button>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-10">
        <h1 className="text-3xl font-bold tracking-tight">{doc.title}</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Version {LEGAL_VERSION} · Effective {LEGAL_EFFECTIVE_DATE}
        </p>
        <p className="mt-6 leading-relaxed">{doc.intro}</p>

        {doc.sections.map((section) => (
          <section key={section.heading} className="mt-8">
            <h2 className="text-lg font-semibold">{section.heading}</h2>
            {section.blocks.map((block, i) =>
              Array.isArray(block) ? (
                <ul key={i} className="mt-3 list-disc space-y-2 pl-6 leading-relaxed">
                  {block.map((item) => <li key={item}>{item}</li>)}
                </ul>
              ) : (
                <p key={i} className="mt-3 leading-relaxed">{block}</p>
              )
            )}
          </section>
        ))}

        <div className="mt-12 border-t border-border pt-6 text-sm text-muted-foreground">
          See also our{' '}
          <a href={`#${other.path}`} className="font-medium text-primary hover:underline">{other.label}</a>.
        </div>
      </main>
    </div>
  );
}
