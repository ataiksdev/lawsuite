import { describe, expect, it } from 'vitest';
import { firmLocalInputToIso, isoToFirmLocalInput, formatCalendarDate } from '../datetime';

describe('firm time zone helpers', () => {
  it('reads a form time as Lagos time, whatever the device zone', () => {
    expect(firmLocalInputToIso('2026-12-14T09:30', 'Africa/Lagos')).toBe('2026-12-14T08:30:00.000Z');
  });

  it('turns an instant back into the firm form value', () => {
    expect(isoToFirmLocalInput('2026-12-14T08:30:00.000Z', 'Africa/Lagos')).toBe('2026-12-14T09:30');
  });

  it('shows a date-only value on the same calendar day', () => {
    expect(formatCalendarDate('2026-12-11')).toMatch(/11 Dec 2026/);
  });
});
