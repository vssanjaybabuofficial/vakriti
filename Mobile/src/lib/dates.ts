/**
 * Backend timestamps are UTC, but rows read back from SQLite lose the offset
 * ("2026-12-05T20:57:57.600860"). Treat an ISO date-time without a zone as UTC so
 * "5 min ago" is not off by the phone's UTC offset.
 */
const HAS_ZONE = /([zZ]|[+-]\d{2}:?\d{2})$/;

export function parseServerDate(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const s = /T\d{2}:\d{2}/.test(iso) && !HAS_ZONE.test(iso) ? `${iso}Z` : iso;
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Milliseconds since epoch, 0 when missing or unreadable (handy for sorting). */
export function serverTime(iso: string | null | undefined): number {
  return parseServerDate(iso)?.getTime() ?? 0;
}
