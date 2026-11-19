// Quiz marks are stored with two decimal places (partial credit such as 2 of 3
// correct options on a 1-mark question is 0.67), so values from the server
// already show as 0.67, 2.5, 3. A total the browser adds up itself can pick up
// floating-point noise (0.1 + 0.2 = 0.30000000000000004); this rounds it the
// same way the server stores it.
export const MARKS_DECIMALS = 2

export function displayMarks(value: number | string | null | undefined): number {
	const n = Number(value)
	if (value === null || value === undefined || value === '' || !Number.isFinite(n)) return 0
	const scale = 10 ** MARKS_DECIMALS
	const rounded = Math.round((Math.abs(n) + Number.EPSILON) * scale) / scale
	// Normalises -0 to 0.
	return n < 0 && rounded ? -rounded : rounded
}
