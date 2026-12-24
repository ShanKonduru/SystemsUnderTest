import { age, clock, count, dateTime, duration, money, parseMoney, percent, toYmd, utcYmd, ymd } from './format';

describe('format', () => {
  it('money shows dollars from cents', () => {
    expect(money(12000)).toBe('$120.00');
    expect(money(3600)).toBe('$36.00');
    expect(money(123456789)).toBe('$1,234,567.89');
    expect(money(0)).toBe('$0.00');
    expect(money(null)).toBe('–');
    expect(money(undefined)).toBe('–');
  });

  it('count groups thousands', () => {
    expect(count(1204)).toBe('1,204');
    expect(count(0)).toBe('0');
    expect(count(null)).toBe('–');
  });

  it('ymd and toYmd convert between the database and date inputs', () => {
    expect(ymd('20261101')).toBe('2026-11-01');
    expect(ymd('bad')).toBe('bad');
    expect(ymd('')).toBe('–');
    expect(toYmd('2026-11-01')).toBe('20261101');
    expect(utcYmd(new Date(Date.UTC(2026, 10, 12, 23, 59)))).toBe('20261112');
  });

  it('clock and dateTime use local time', () => {
    const t = new Date(2026, 10, 12, 10, 1, 2, 120).getTime();
    expect(clock(t)).toBe('10:01:02.120');
    expect(dateTime(t)).toBe('2026-11-12 10:01:02');
    expect(clock(null)).toBe('–');
    expect(dateTime(null)).toBe('–');
  });

  it('duration picks ms, s or minutes', () => {
    expect(duration(4)).toBe('4 ms');
    expect(duration(820)).toBe('820 ms');
    expect(duration(1900)).toBe('1.9 s');
    expect(duration(125_000)).toBe('2m 05s');
    expect(duration(null)).toBe('–');
  });

  it('age shows seconds, minutes and hours', () => {
    expect(age(2)).toBe('2s');
    expect(age(47.4)).toBe('47s');
    expect(age(185)).toBe('3m 05s');
    expect(age(7260)).toBe('2h 01m');
    expect(age(-1)).toBe('0s');
    expect(age(null)).toBe('–');
  });

  it('percent', () => {
    expect(percent(0.1234)).toBe('12.3%');
    expect(percent(null)).toBe('–');
  });

  it('parseMoney reads dollar amounts as exact cents', () => {
    expect(parseMoney('150')).toBe(15000);
    expect(parseMoney('150.5')).toBe(15050);
    expect(parseMoney('$1,234.56')).toBe(123456);
    expect(parseMoney('0.29')).toBe(29); // no floating-point drift
    expect(parseMoney('-1.00')).toBe(-100);
    expect(parseMoney('1.234')).toBeNull();
    expect(parseMoney('abc')).toBeNull();
    expect(parseMoney('')).toBeNull();
  });
});
