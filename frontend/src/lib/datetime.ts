// ============================================================================
// Lawmate - firm time zone helpers
//
// Court dates and reminders belong to the firm's time zone, not to the device
// a lawyer happens to be holding (a laptop left on London time, a phone
// abroad). Everything here formats and parses in the organisation's zone,
// Africa/Lagos unless the firm chose another.
// ============================================================================

import { useAuthStore } from './auth-store';

export const DEFAULT_TIME_ZONE = 'Africa/Lagos';

export function firmTimeZone(): string {
  const zone = useAuthStore.getState().organisation?.timezone;
  return zone && isValidTimeZone(zone) ? zone : DEFAULT_TIME_ZONE;
}

export function isValidTimeZone(zone: string): boolean {
  try {
    new Intl.DateTimeFormat('en-NG', { timeZone: zone });
    return true;
  } catch {
    return false;
  }
}

/** "11 Dec 2026" in the firm's zone. */
export function formatFirmDate(value: string | Date, zone = firmTimeZone()): string {
  return new Date(value).toLocaleDateString('en-NG', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: zone,
  });
}

/** "11 Dec 2026, 9:30 am" in the firm's zone. */
export function formatFirmDateTime(value: string | Date, zone = firmTimeZone()): string {
  return new Date(value).toLocaleString('en-NG', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: zone,
  });
}

/** "Mon 15 Dec, 9:30 am" — short form for headers and chips. */
export function formatFirmShortDateTime(value: string | Date, zone = firmTimeZone()): string {
  return new Date(value).toLocaleString('en-NG', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: zone,
  });
}

function zoneParts(date: Date, zone: string) {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: zone,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).formatToParts(date);
  const get = (type: string) => Number(parts.find((part) => part.type === type)?.value ?? 0);
  return {
    year: get('year'),
    month: get('month'),
    day: get('day'),
    hour: get('hour') % 24,
    minute: get('minute'),
    second: get('second'),
  };
}

/** Offset of `zone` from UTC at `date`, in minutes (Lagos: +60). */
function zoneOffsetMinutes(date: Date, zone: string): number {
  const p = zoneParts(date, zone);
  const asUtc = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
  return Math.round((asUtc - date.getTime()) / 60000);
}

/**
 * Turn a datetime-local value ("2026-12-15T09:30") typed by the user into an
 * ISO instant, reading the wall-clock time in the firm's zone.
 */
export function firmLocalInputToIso(value: string, zone = firmTimeZone()): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(value);
  if (!match) return new Date(value).toISOString();
  const [, y, mo, d, h, mi] = match.map(Number);
  const guess = Date.UTC(y, mo - 1, d, h, mi);
  // Two passes settle the offset even across a daylight-saving change.
  let offset = zoneOffsetMinutes(new Date(guess), zone);
  offset = zoneOffsetMinutes(new Date(guess - offset * 60000), zone);
  return new Date(guess - offset * 60000).toISOString();
}

/** The inverse: an ISO instant as a datetime-local value in the firm's zone. */
export function isoToFirmLocalInput(value: string, zone = firmTimeZone()): string {
  const p = zoneParts(new Date(value), zone);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`;
}

/** Short label for the zone, e.g. "WAT" or "GMT+1", for form hints. */
export function firmTimeZoneLabel(zone = firmTimeZone()): string {
  const part = new Intl.DateTimeFormat('en-NG', { timeZone: zone, timeZoneName: 'short' })
    .formatToParts(new Date())
    .find((entry) => entry.type === 'timeZoneName');
  return part?.value ?? zone;
}

/**
 * A calendar date with no time ("2026-12-11", like an invoice's issue date)
 * shown as "11 Dec 2026". It is not shifted by any time zone.
 */
export function formatCalendarDate(value: string | null | undefined): string {
  if (!value) return '';
  const day = value.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return value;
  return formatFirmDate(`${day}T12:00:00Z`, 'UTC');
}

/** Today's date in the firm's zone, as a date input value ("2026-12-11"). */
export function firmTodayInput(zone = firmTimeZone()): string {
  return isoToFirmLocalInput(new Date().toISOString(), zone).slice(0, 10);
}
