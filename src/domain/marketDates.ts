import { MARKET_CALENDARS, SATURDAY_BREAKS, type MarketCalendar } from '../data/marketCalendars';
import { formatMinutes, formatRanges, openStatus, parseMinutes, type OpenStatus } from './hours';
import type { Farm } from './types';

const clocks = new Map<string, Intl.DateTimeFormat>();

/** Compare civil dates/times at the venue, even when the phone is in a different country. */
function localClock(now: Date, timeZone: string) {
  let clock = clocks.get(timeZone);
  if (!clock) {
    clock = new Intl.DateTimeFormat('en-AU', {
      timeZone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    });
    clocks.set(timeZone, clock);
  }
  const value = Object.fromEntries(clock.formatToParts(now).map(part => [part.type, part.value]));
  return { date: `${value.year}-${value.month}-${value.day}`, time: `${value.hour}:${value.minute}` };
}

function sessionHours(calendar: MarketCalendar, date?: string) {
  return (date ? calendar.hoursByDate?.[date] : undefined) ?? ([calendar.opens, calendar.closes] as const);
}

function sessionRemaining(calendar: MarketCalendar, date: string, local: ReturnType<typeof localClock>) {
  return !calendar.cancelled?.includes(date) &&
    (date > local.date || (date === local.date && local.time < sessionHours(calendar, date)[1]));
}

export function nextMarketDate(calendar: MarketCalendar, now: Date, zone: string): string | undefined {
  const local = localClock(now, zone);
  return calendar.dates.find(date => sessionRemaining(calendar, date, local));
}

const dateFormatter = new Intl.DateTimeFormat('en-AU', {
  timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
});

export function publishedDateLabel(date: string): string {
  return dateFormatter.format(new Date(date + 'T12:00:00Z'));
}

export function marketTimeLabel(calendar: MarketCalendar, date?: string): string {
  return formatRanges([sessionHours(calendar, date)]);
}

type Market = Pick<Farm, 'id' | 'hours'>;

/** Before a cancelled Saturday, suppress stale weekly promises as well as the open badge. */
function saturdayBreak(farm: Market, now: Date, zone: string): OpenStatus | undefined {
  const pause = SATURDAY_BREAKS[farm.id];
  if (!pause || farm.hours.kind !== 'weekly') return;
  const local = localClock(now, zone);
  const day = new Date(local.date + 'T12:00:00Z');
  const todayCancelled = pause.dates.includes(local.date);
  // After a regular Saturday ends, the weekly label already points to the next one.
  const finished = day.getUTCDay() === 6 && !todayCancelled &&
    farm.hours.days.sat?.every(([, end]) => local.time >= end);
  day.setUTCDate(day.getUTCDate() + (finished ? 7 : 6 - day.getUTCDay()));
  const saturday = day.toISOString().slice(0, 10);
  if (!pause.dates.includes(saturday)) return;
  const when = todayCancelled ? 'today' : publishedDateLabel(saturday);
  const start = farm.hours.days.sat?.[0]?.[0];
  const time = start ? ' at ' + formatMinutes(parseMinutes(start)) : '';
  const next = pause.resumes ? ' · returns ' + publishedDateLabel(pause.resumes) + time : '';
  return { kind: 'closed', isOpen: false, weeklySessionCancelled: true, label: 'No market ' + when + next };
}

export function placeOpenStatus(farm: Market, now: Date, zone: string): OpenStatus {
  const calendar = MARKET_CALENDARS[farm.id];
  if (!calendar) return saturdayBreak(farm, now, zone) ?? openStatus(farm.hours, zone, now);

  const local = localClock(now, zone);
  const cancelled = calendar.cancelled?.includes(local.date);
  if (!cancelled && calendar.dates.includes(local.date)) {
    const [opens, closes] = sessionHours(calendar, local.date);
    if (local.time < opens) return {
      kind: 'closed', isOpen: false, opensToday: true, label: `Opens today ${formatMinutes(parseMinutes(opens))}`,
    };
    if (local.time < closes) return {
      kind: 'open', isOpen: true, label: `Open now · closes ${formatMinutes(parseMinutes(closes))}`,
    };
    return { kind: 'closed', isOpen: false, label: 'Closed for today' };
  }
  if (calendar.publishedOnly || cancelled) {
    const next = calendar.dates.find(date => sessionRemaining(calendar, date, local));
    const label = next ? 'Next published market ' + publishedDateLabel(next) : 'Check next market date';
    return {
      kind: cancelled || next ? 'closed' : 'unconfirmed',
      isOpen: false,
      label: cancelled ? 'No market today · ' + label : label,
    };
  }
  return openStatus(farm.hours, zone, now);
}

export function publishedWeekend(calendar: MarketCalendar, now: Date, zone: string): string | null {
  const local = localClock(now, zone);
  // UTC arithmetic on a local calendar date keeps DST shifts out of the day calculation.
  const day = new Date(local.date + 'T12:00:00Z');
  const dayOfWeek = day.getUTCDay();
  const daysToSaturday = (6 - dayOfWeek + 7) % 7;
  const offset = dayOfWeek === 0 ? 0 : daysToSaturday;
  day.setUTCDate(day.getUTCDate() + offset);
  const start = day.toISOString().slice(0, 10);
  if (dayOfWeek !== 0) day.setUTCDate(day.getUTCDate() + 1);
  const end = day.toISOString().slice(0, 10);
  const dates = calendar.dates.filter(date => date >= start && date <= end && sessionRemaining(calendar, date, local));
  if (!dates.length) return null;
  return dates.map(date => {
    const weekday = new Date(date + 'T12:00:00Z').getUTCDay() === 6 ? 'Sat' : 'Sun';
    return weekday + ' ' + marketTimeLabel(calendar, date);
  }).join(' · ');
}
