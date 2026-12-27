/** Explicit dates published by organisers or regional authorities. Local dates are never extrapolated. */
export interface MarketCalendar {
  source: string;
  publisher: string;
  opens: string;
  closes: string;
  dates: string[];
  specials?: Record<string, string>;
  /** Use only published sessions. Silence after the last date means check again. */
  publishedOnly?: true;
  cancelled?: string[];
  hoursByDate?: Partial<Record<string, readonly [string, string]>>;
}

// These otherwise weekly Saturday markets have one-off closures, not annual holidays.
// The Tuesday Twilight Christmas Market is a separate event.
export const SATURDAY_BREAKS: Readonly<Partial<Record<string, {
  dates: string[];
  resumes?: string;
  source: string;
}>>> = {
  'real-nsw-carriageworks-farmers-market': {
    dates: ['2026-12-26', '2027-01-02', '2027-01-09'],
    resumes: '2027-01-16',
    source: 'https://carriageworks.com.au/events/carriageworks-farmers-market/',
  },
  'real-nsw-bangalow-farmers-market': {
    dates: ['2026-12-26'],
    source: 'https://www.echo.net.au/2026/12/make-your-christmas-feast-a-local-one/',
  },
};

// Explicit NSW event sessions, checked 26 Dec 2026. No recurrence beyond the published dates.
const kiamaStandardTime = [
  '2026-07-08', '2026-07-15', '2026-07-22', '2026-07-29', '2026-08-05', '2026-08-12',
  '2026-08-19', '2026-08-26', '2026-09-02', '2026-09-09', '2026-09-16', '2026-09-23',
  '2026-09-30', '2027-04-07', '2027-04-14', '2027-04-21', '2027-04-28', '2027-05-05',
  '2027-05-12', '2027-05-19', '2027-05-26', '2027-06-02', '2027-06-09', '2027-06-16',
  '2027-06-23', '2027-06-30',
];
const kiamaDaylightTime = [
  '2026-10-07', '2026-10-14', '2026-10-21', '2026-10-28', '2026-11-04', '2026-11-11',
  '2026-11-18', '2026-11-25', '2026-12-02', '2026-12-09', '2026-12-16', '2026-12-23',
  '2026-12-30', '2027-01-06', '2027-01-13', '2027-01-20', '2027-01-27', '2027-02-03',
  '2027-02-10', '2027-02-17', '2027-02-24', '2027-03-03', '2027-03-10', '2027-03-17',
  '2027-03-24', '2027-03-31',
];

export const MARKET_CALENDARS: Readonly<Partial<Record<string, MarketCalendar>>> = {
  'real-nsw-newcastle-city-farmers-market': {
    publisher: 'Newcastle City Farmers Market',
    source: 'https://newcastlecityfarmersmarket.com.au/market-calendar/',
    // Venue hours and holiday break: https://www.nec.net.au/events/newcastle_city_farmers_markets
    // The operator's February section is for 2026, not 2027.
    publishedOnly: true,
    opens: '07:00', closes: '13:00',
    dates: ['2026-12-06', '2026-12-13', '2026-12-20', '2027-01-10', '2027-01-17', '2027-01-24'],
    cancelled: ['2026-12-27', '2027-01-03', '2027-01-31'],
  },
  'real-nsw-kiama-farmers-market': {
    publisher: 'NSW Government',
    source: 'https://www.nsw.gov.au/visiting-and-exploring-nsw/nsw-events/kiama-farmers-market',
    publishedOnly: true,
    opens: '15:00', closes: '18:00',
    dates: [...kiamaStandardTime, ...kiamaDaylightTime].sort(),
    hoursByDate: Object.fromEntries(kiamaStandardTime.map(date => [date, ['14:00', '17:00'] as const])),
  },
  'real-nsw-bellingen-growers-market': {
    publisher: 'NSW Government',
    source: 'https://www.nsw.gov.au/visiting-and-exploring-nsw/nsw-events/bellingen-growers-market',
    opens: '07:30', closes: '11:30',
    dates: [
      '2026-11-28', '2026-12-05', '2026-12-12', '2026-12-26',
      '2027-01-02', '2027-01-09', '2027-01-23', '2027-01-30',
      '2027-02-06', '2027-02-13', '2027-02-27',
      '2027-03-06', '2027-03-13', '2027-03-27',
      '2027-04-03', '2027-04-10', '2027-04-24',
      '2027-05-01', '2027-05-08', '2027-05-22', '2027-05-29',
      '2027-06-05', '2027-06-12', '2027-06-26',
    ],
  },
  'real-wa-mundaring-garden-and-farmers-market': {
    publisher: 'Shire of Mundaring',
    source: 'https://www.mundaring.wa.gov.au/events/mundaring-garden-and-farmers-market/1135',
    opens: '08:00', closes: '12:00',
    dates: ['2026-11-28', '2026-12-05', '2026-12-12', '2026-12-19'],
  },
  'real-tas-bream-creek-farmers-market': {
    publisher: 'Bream Creek Farmers Market',
    source: 'https://breamcreekfarmersmarket.com.au/market-dates/',
    opens: '09:00', closes: '13:00',
    dates: ['2026-12-06'],
    specials: { '2026-12-06': 'Christmas Special Market' },
  },
  'real-nsw-orange-farmers-market': {
    publisher: 'Orange360',
    source: 'https://www.orange360.com.au/Things-to-do/Shopping-Markets/Local-Produce-Markets-Stores/View/64de0c078c8194677f9e2dd6/Orange-Farmers-Market',
    opens: '08:30', closes: '12:00',
    // May uses a different venue. This set ends before that change.
    dates: ['2026-12-12', '2027-01-09', '2027-02-13', '2027-03-13', '2027-04-10'],
  },
};
