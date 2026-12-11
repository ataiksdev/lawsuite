import { describe, expect, it } from 'vitest';
import { isAppPath, PUBLIC_PATHS } from '../router';

describe('isAppPath', () => {
  it('knows the pages of the signed-in app', () => {
    expect(isAppPath('/matters/abc')).toBe(true);
    expect(isAppPath('/admin/invoices')).toBe(true);
    expect(isAppPath('/settings/integrations?google=connected')).toBe(true);
  });

  it('does not treat a mistyped address as an app page', () => {
    expect(isAppPath('/matterz')).toBe(false);
    expect(isAppPath('/blog/hello')).toBe(false);
  });

  it('lists the public pages served at real addresses', () => {
    expect(PUBLIC_PATHS).toEqual(['/pricing', '/terms', '/privacy']);
  });
});
