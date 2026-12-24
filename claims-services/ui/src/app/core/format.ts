// Display formatting. Pure functions, so the unit tests can pin every case.

const USD = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const COUNT = new Intl.NumberFormat('en-US');

/** 12000 -> "$120.00"; null -> "–". */
export function money(cents: number | null | undefined): string {
  return cents === null || cents === undefined ? '–' : USD.format(cents / 100);
}

/** 1204 -> "1,204". */
export function count(n: number | null | undefined): string {
  return n === null || n === undefined ? '–' : COUNT.format(n);
}

/** "20261101" -> "2026-11-01" (dates are YYYYMMDD in the database and messages). */
export function ymd(text: string | null | undefined): string {
  if (!text) return '–';
  return /^\d{8}$/.test(text) ? `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6)}` : text;
}

/** "2026-11-01" -> "20261101". */
export function toYmd(isoDate: string): string {
  return isoDate.replaceAll('-', '');
}

/** A Date as YYYYMMDD in UTC (the services' calendar, rule V007). */
export function utcYmd(d: Date): string {
  return d.toISOString().slice(0, 10).replaceAll('-', '');
}

function pad(n: number, width = 2): string {
  return String(n).padStart(width, '0');
}

/** Epoch ms -> local "10:01:02.120". */
export function clock(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '–';
  const d = new Date(ms);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}`;
}

/** Epoch ms -> local "2026-11-12 10:01:02". */
export function dateTime(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '–';
  const d = new Date(ms);
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
    `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  );
}

/** Milliseconds -> "820 ms", "1.9 s", "2m 05s". */
export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '–';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}m ${pad(s % 60)}s`;
}

/** Seconds -> "2s", "47s", "3m 05s", "2h 01m". */
export function age(sec: number | null | undefined): string {
  if (sec === null || sec === undefined) return '–';
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${pad(s % 60)}s`;
  return `${Math.floor(s / 3600)}h ${pad(Math.floor((s % 3600) / 60))}m`;
}

/** 0.1234 -> "12.3%". */
export function percent(rate: number | null | undefined): string {
  return rate === null || rate === undefined ? '–' : `${(rate * 100).toFixed(1)}%`;
}

/** "$1,234.56" / "1234.56" / "1234" -> 123456 cents; null if it is not an amount. */
export function parseMoney(text: string): number | null {
  const t = text.replace(/[$,\s]/g, '');
  if (!/^-?\d+(\.\d{1,2})?$/.test(t)) return null;
  const [whole, frac = ''] = t.replace('-', '').split('.');
  const cents = Number(whole) * 100 + Number(frac.padEnd(2, '0'));
  return t.startsWith('-') ? -cents : cents;
}
