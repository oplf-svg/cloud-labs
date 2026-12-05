// /proof/ 4: when the evidence on file is too old to stand on without a warning. Also read by the page's script, so it holds
// no data of its own.

/** After this many days, the page warns that a date of its evidence is old. */
export const STALE_DAYS = 7;
const DAY = 24 * 60 * 60 * 1000;

/** Whether a run of this date is more than `days` days before `now`. A date that cannot be read counts as old. */
export const isStale = (date: string, now: number, days = STALE_DAYS): boolean => {
  const at = Date.parse(date);
  return Number.isNaN(at) || now - at > days * DAY;
};
