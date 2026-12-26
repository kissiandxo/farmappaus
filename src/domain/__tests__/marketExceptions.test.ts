import { MARKET_CALENDARS, SATURDAY_BREAKS } from '../../data/marketCalendars';
import { REAL_FARMS } from '../../data/realFarms';
import { DEFAULT_FILTERS, searchFarms } from '../filters';
import { openStatus } from '../hours';
import { marketTimeLabel, nextMarketDate, placeOpenStatus, publishedWeekend } from '../marketDates';

const zone = 'Australia/Sydney';
const carriageworks = 'real-nsw-carriageworks-farmers-market';
const bangalow = 'real-nsw-bangalow-farmers-market';
const newcastle = 'real-nsw-newcastle-city-farmers-market';
const kiama = 'real-nsw-kiama-farmers-market';

function place(id: string) {
  const matches = REAL_FARMS.filter(farm => farm.id === id);
  expect(matches).toHaveLength(1);
  return matches[0]!;
}

function check(id: string, instant: string) {
  const farm = place(id);
  const now = new Date(instant);
  const find = (when: 'now' | 'weekend') => searchFarms([farm], { ...DEFAULT_FILTERS, when }, farm, now);
  const status = placeOpenStatus(farm, now, zone);
  expect(find('now')).toHaveLength(status.isOpen ? 1 : 0);
  return { ...status, weekend: find('weekend')[0]?.weekend };
}

it('keeps one-off cancellations separate from the normal Saturday timetable', () => {
  for (const [id, dates] of [
    [carriageworks, ['2026-12-26', '2027-01-02', '2027-01-09']],
    [bangalow, ['2026-12-26']],
  ] as const) {
    expect(SATURDAY_BREAKS[id]?.dates).toEqual(dates);
    for (const date of dates) {
      const cancelled = check(id, date + 'T09:00:00+11:00');
      expect(cancelled).toMatchObject({ isOpen: false, weeklySessionCancelled: true });
      expect(cancelled.weekend).toBeUndefined();
    }
    // Regression guard only. Outside these dates the underlying weekly rule wins.
    const other = new Date('2027-01-22T22:00:00Z');
    expect(placeOpenStatus(place(id), other, zone)).toEqual(openStatus(place(id).hours, zone, other));
  }
});

it('stops advertising the next Saturday at the last close, then resumes on 16 January', () => {
  expect(check(carriageworks, '2026-12-19T01:59:00Z').isOpen).toBe(true);
  expect(check(carriageworks, '2026-12-19T02:00:00Z').label).toMatch(/returns .*16 Jan/);
  expect(check(carriageworks, '2026-12-22T06:00:00Z').isOpen).toBe(false);
  expect(check(carriageworks, '2027-01-08T22:00:00Z').weekend).toBeUndefined();
  expect(check(carriageworks, '2027-01-15T21:00:00Z').isOpen).toBe(true);
  expect(check(carriageworks, '2027-01-16T02:00:00Z').isOpen).toBe(false);
});

it('uses Newcastle’s published sessions, including the first Sunday back', () => {
  const cal = MARKET_CALENDARS[newcastle]!;
  for (const date of ['2026-12-27', '2027-01-03', '2027-01-31']) {
    const instant = date + 'T09:00:00+11:00';
    expect(check(newcastle, instant)).toMatchObject({ isOpen: false, weekend: undefined });
    const expected = date === '2027-01-31' ? undefined : '2027-01-10';
    expect(nextMarketDate(cal, new Date(instant), zone)).toBe(expected);
  }
  expect(check(newcastle, '2027-01-09T22:00:00Z')).toMatchObject({ isOpen: true, weekend: 'Sun 7:00 am – 1:00 pm' });
  expect(nextMarketDate(cal, new Date('2027-01-24T02:00:00Z'), zone)).toBeUndefined();
});

it('prefers an explicit Newcastle cancellation even if the date is also listed', () => {
  const cal = MARKET_CALENDARS[newcastle]!;
  const overlap = { ...cal, dates: [...cal.dates, '2027-01-31'] };
  const sunday = new Date('2027-01-30T22:00:00Z');
  expect(nextMarketDate(overlap, sunday, zone)).toBeUndefined();
  expect(publishedWeekend(overlap, sunday, zone)).toBeNull();
});

it('uses the correct Kiama window at both daylight saving transitions and at the closing minute', () => {
  const cal = MARKET_CALENDARS[kiama]!;
  expect(cal.dates).toHaveLength(52);
  for (const date of cal.dates) {
    const summer = date >= '2026-10-07' && date <= '2027-03-31';
    expect(marketTimeLabel(cal, date)).toBe(summer ? '3:00 pm – 6:00 pm' : '2:00 pm – 5:00 pm');
    // Both published windows happen to run 04:00–07:00 UTC. Local times change.
    for (const [time, open] of [['03:59', false], ['04:00', true], ['06:59', true], ['07:00', false]] as const) {
      const row = check(kiama, date + 'T' + time + ':00Z');
      expect(row.isOpen).toBe(open);
      expect(row.weekend).toBeUndefined();
    }
    expect(nextMarketDate(cal, new Date(date + 'T06:59:00Z'), zone)).toBe(date);
    expect(nextMarketDate(cal, new Date(date + 'T07:00:00Z'), zone)).not.toBe(date);
  }
});

it('keeps unpublished periods unconfirmed, with no extrapolated weekly session', () => {
  for (const [id, when] of [[newcastle, '2027-02-06T22:00:00Z'], [kiama, '2027-07-07T05:00:00Z']]) {
    expect(check(id, when)).toMatchObject({ kind: 'unconfirmed', isOpen: false, weekend: undefined });
    expect(nextMarketDate(MARKET_CALENDARS[id]!, new Date(when), zone)).toBeUndefined();
  }
});
