// Descriptive statistics for the gradebook (spec-batch-gradebook.md §9), defined as
// Excel and LibreOffice define them, so the export's formulas give the same numbers.

export interface Stats {
	n: number
	mean: number | null
	median: number | null
	sd: number | null
	se: number | null
	skew: number | null
	kurt: number | null
}

const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length

export function median(xs: number[]): number | null {
	if (!xs.length) return null
	const s = [...xs].sort((a, b) => a - b)
	const mid = Math.floor(s.length / 2)
	return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2
}

/** Sample standard deviation (STDEV, n − 1). */
export function sampleSd(xs: number[]): number | null {
	if (xs.length < 2) return null
	const m = mean(xs)
	return Math.sqrt(xs.reduce((a, x) => a + (x - m) ** 2, 0) / (xs.length - 1))
}

/** PERCENTILE.INC: linear interpolation between closest ranks. */
export function percentileInc(xs: number[], p: number): number | null {
	if (!xs.length) return null
	const s = [...xs].sort((a, b) => a - b)
	const h = (s.length - 1) * p
	const lo = Math.floor(h)
	return s[lo] + (h - lo) * ((s[lo + 1] ?? s[lo]) - s[lo])
}

export function describe(xs: number[]): Stats {
	const n = xs.length
	const sd = sampleSd(xs)
	const m = n ? mean(xs) : null
	const z = (k: number) =>
		sd ? xs.reduce((a, x) => a + ((x - (m as number)) / sd) ** k, 0) : 0
	return {
		n,
		mean: m,
		median: median(xs),
		sd,
		se: sd == null ? null : sd / Math.sqrt(n),
		// SKEW: n / ((n−1)(n−2)) Σ z³
		skew: n >= 3 && sd ? (n / ((n - 1) * (n - 2))) * z(3) : null,
		// KURT (excess): n(n+1) / ((n−1)(n−2)(n−3)) Σ z⁴ − 3(n−1)² / ((n−2)(n−3))
		kurt:
			n >= 4 && sd
				? ((n * (n + 1)) / ((n - 1) * (n - 2) * (n - 3))) * z(4) -
				  (3 * (n - 1) ** 2) / ((n - 2) * (n - 3))
				: null,
	}
}
