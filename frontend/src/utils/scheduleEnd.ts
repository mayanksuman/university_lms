// A schedule end picked as a date alone closes at the end of that day: the picker
// fills 00:00, so a first pick at 00:00 becomes 23:59. A later change keeps its time.
// shortcut: judged on the picker's value in the site's zone, so with a browser in
// another zone a date-only pick isn't 00:00 there and keeps the picker's time.
export const endOfDayIfNew = (
	previous: string | null | undefined,
	next: string,
): string =>
	!previous && next?.endsWith(' 00:00:00')
		? next.replace(/ 00:00:00$/, ' 23:59:00')
		: next
