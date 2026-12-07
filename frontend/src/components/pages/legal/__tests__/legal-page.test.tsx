import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { LegalPage, isLegalPath } from '../legal-page';

describe('isLegalPath', () => {
  it('matches the public legal routes, with or without a trailing slash or query', () => {
    expect(isLegalPath('/terms')).toBe(true);
    expect(isLegalPath('/privacy/')).toBe(true);
    expect(isLegalPath('/privacy?ref=footer')).toBe(true);
  });

  it('does not match app routes', () => {
    expect(isLegalPath('/')).toBe(false);
    expect(isLegalPath('/matters')).toBe(false);
    expect(isLegalPath('/terms-and-more')).toBe(false);
  });
});

describe('LegalPage', () => {
  it('renders the Privacy Policy with a link to the Terms', () => {
    render(<LegalPage path="/privacy" />);
    expect(screen.getByRole('heading', { level: 1, name: /privacy policy/i })).toBeTruthy();
    expect(screen.getAllByText(/terms of service/i).length).toBeGreaterThan(0);
  });

  it('renders the Terms of Service with a link to the Privacy Policy', () => {
    render(<LegalPage path="/terms" />);
    expect(screen.getByRole('heading', { level: 1, name: /terms of service/i })).toBeTruthy();
    expect(screen.getAllByText(/privacy policy/i).length).toBeGreaterThan(0);
  });
});
