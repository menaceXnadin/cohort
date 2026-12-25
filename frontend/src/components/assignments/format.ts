import { format, parse } from 'date-fns';

/** The API sends university time with its offset. The clock time in it is what counts, wherever the reader is. */
export const wallTime = (iso: string) => parse(iso.slice(0, 16), "yyyy-MM-dd'T'HH:mm", new Date());

/** "Mon, Dec 8, 17:00" */
export const showMoment = (iso: string) => format(wallTime(iso), 'EEE, MMM d, HH:mm');
