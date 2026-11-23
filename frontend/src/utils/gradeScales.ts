// Suggested grade scales and grade assignment (spec-batch-gradebook.md §8.4–8.9), as
// pure functions over the students' final marks (out of 100). Instructors only: the
// grade list never reaches a TA's or a learner's page.

import { percentileInc, sampleSd } from '@/utils/gradebookStats'
import { round2 } from '@/utils/gradebook'

export interface Grade {
	grade: string
	grade_point: number
	is_fail: boolean
	min_marks: number
}

export interface Reference {
	id: number
	cite: string
	url: string
}

/** The single source of the citations, for the scale interface and the export (§8.9). */
export const GRADE_SCALE_REFERENCES: Reference[] = [
	{
		id: 1,
		cite: 'Chan 2014, Teaching and Learning in Medicine 26(4):364–365',
		url: 'https://doi.org/10.1080/10401334.2014.945031',
	},
	{
		id: 2,
		cite: 'Fisher 1958, J. American Statistical Association 53(284):789–798',
		url: 'https://doi.org/10.1080/01621459.1958.10501479',
	},
	{
		id: 3,
		cite: 'Jenks 1967, International Yearbook of Cartography 7:186–190',
		url: 'https://exhibits.lib.ku.edu/exhibits/show/george-jenks/published-articles-and-selecte',
	},
	{
		id: 4,
		cite: 'Cohen-Schotanus & van der Vleuten 2010, Medical Teacher 32(2):154–160',
		url: 'https://doi.org/10.3109/01421590903196979',
	},
	{
		id: 5,
		cite: 'Taylor 2011, Medical Teacher 33(12):e678–e682',
		url: 'https://doi.org/10.3109/0142159X.2011.611192',
	},
	{
		id: 6,
		cite: 'Shaban, Zafar & Magzoub 2026, BMC Medical Education',
		url: 'https://doi.org/10.1186/s12909-026-10414-4',
	},
	{
		id: 7,
		cite: 'Bigoni, Fort, Nardotto & Reggiani 2015, B.E. J. Economic Analysis & Policy 15(4):1753–1792',
		url: 'https://doi.org/10.1515/bejeap-2014-0109',
	},
	{
		id: 8,
		cite: 'Boeck, Sieg & Westphal 2026, Innovative Higher Education 51(6):3305–3330',
		url: 'https://doi.org/10.1007/s10755-026-09951-z',
	},
	{
		id: 10,
		cite: 'Sharma, Vaze & Bhandari 2026, J. Engineering Education Transformations 39(3):107–117',
		url: 'https://doi.org/10.16920/jeet/2026/v39i3/26085',
	},
	{
		id: 11,
		cite: 'Sanghi 2011, How do we assign the final grade? (IIT workshop slides)',
		url: 'https://www.iiitd.edu.in/indo-us/presentations/Session%20IV/Dheeraj%20Sanghi.ppt',
	},
	{
		id: 13,
		cite: 'Parkes & Zimmaro 2017, The College Classroom Assessment Compendium, 143–148',
		url: 'https://doi.org/10.4324/9781315283852-40',
	},
]

export type ScaleMethod =
	| 'Absolute'
	| 'Cohen'
	| 'Mean ± SD'
	| 'Natural breaks'
	| 'Percentile'

export interface MethodInfo {
	method: ScaleMethod
	refs: number[]
	/** The formula in words, for the scale card and the export's Grades sheet. */
	rule: string
	extension?: string
	warning?: string
}

/** In card order: a judgement from the evidence in §8.9, not a published ranking. */
export const METHODS: MethodInfo[] = [
	{
		method: 'Absolute',
		refs: [13],
		rule: 'Equal bands from L (the lower limit of the lowest pass grade) to 100; F starts below L.',
	},
	{
		method: 'Cohen',
		refs: [4, 5, 6],
		rule: 'Fail starts at 0.6 × P95, the 95th-percentile final; pass grades share equal bands from there to P95.',
		extension:
			'The equal bands above the pass mark are our extension: the method sets only the pass mark.',
	},
	{
		method: 'Mean ± SD',
		refs: [1, 10, 11, 13],
		rule: 'Half-SD steps centred on the class mean (A ≥ μ + 1.5σ … E ≥ μ − 2σ for 8 pass grades).',
	},
	{
		method: 'Natural breaks',
		refs: [2, 3],
		rule: "Fisher's optimal split of the finals into one class per grade, minimising the variance within each class.",
	},
	{
		method: 'Percentile',
		refs: [7, 8],
		rule: 'Each grade takes the share of students the instructor sets, from the top down (a forced curve).',
		warning:
			'Research associates forced curves with less cooperation and with learning for the grade rather than the subject.',
	},
]

export const referencesOf = (method: string): Reference[] =>
	(METHODS.find((m) => m.method === method)?.refs || []).map(
		(id) => GRADE_SCALE_REFERENCES.find((r) => r.id === id) as Reference
	)

/** Clamp to 0–100, never increase from one grade to the next, bottom grade 0. */
function normalize(cutoffs: number[]): number[] {
	const out: number[] = []
	cutoffs.forEach((c, i) => {
		const v = round2(Math.min(100, Math.max(0, Number.isFinite(c) ? c : 0)))
		out.push(i ? Math.min(v, out[i - 1]) : v)
	})
	if (out.length) out[out.length - 1] = 0
	return out
}

/** Pass grades in equal bands from `top` down to `start`, fail grades in equal bands below `start`. */
function bands(grades: Grade[], top: number, start: number): number[] {
	const p = grades.filter((g) => !g.is_fail).length
	const f = grades.length - p
	const pass = Array.from(
		{ length: p },
		(_, i) => top - ((i + 1) * (top - start)) / p
	)
	const fail = Array.from(
		{ length: f },
		(_, j) => start - ((j + 1) * start) / f
	)
	return [...pass, ...fail]
}

/** Parkes & Zimmaro 2017, doi:10.4324/9781315283852-40 — criterion-referenced: bands from L to 100. */
export const absoluteScale = (grades: Grade[], lowest = 33): number[] =>
	normalize(bands(grades, 100, lowest))

/**
 * Cohen-Schotanus & van der Vleuten 2010, doi:10.3109/01421590903196979 — pass mark = 0.6 × P95
 * (P95 as PERCENTILE.INC). Bands above it: our extension.
 */
export function cohenScale(grades: Grade[], finals: number[]): number[] {
	const p95 = percentileInc(finals, 0.95) ?? 0
	return normalize(bands(grades, p95, 0.6 * p95))
}

/** Chan 2014, doi:10.1080/10401334.2014.945031 — cutoff i = μ + σ × 0.5 × ((p − 2)/2 − i). */
export function meanSdScale(grades: Grade[], finals: number[]): number[] {
	const p = grades.filter((g) => !g.is_fail).length
	const mu = finals.reduce((a, b) => a + b, 0) / (finals.length || 1)
	const sigma = sampleSd(finals) ?? 0
	const pass = Array.from(
		{ length: p },
		(_, i) => mu + sigma * 0.5 * ((p - 2) / 2 - i)
	)
	const start = pass[p - 1] ?? 0
	const f = grades.length - p
	return normalize([
		...pass,
		...Array.from({ length: f }, (_, j) => start - ((j + 1) * start) / f),
	])
}

/** Fisher 1958, doi:10.1080/01621459.1958.10501479 — exact 1-D grouping minimising within-class variance. */
export function jenksBreaks(values: number[], classes: number): number[] {
	const s = [...values].sort((a, b) => a - b)
	const n = s.length
	const k = Math.min(classes, n)
	if (!k) return []
	const sum = [0]
	const sq = [0]
	s.forEach((x, i) => {
		sum.push(sum[i] + x)
		sq.push(sq[i] + x * x)
	})
	const cost = (i: number, j: number) => {
		const t = sum[j + 1] - sum[i]
		return sq[j + 1] - sq[i] - (t * t) / (j - i + 1)
	}
	const dp = Array.from({ length: k }, () => new Array(n).fill(Infinity))
	const from = Array.from({ length: k }, () => new Array(n).fill(0))
	for (let j = 0; j < n; j++) dp[0][j] = cost(0, j)
	for (let c = 1; c < k; c++) {
		for (let j = c; j < n; j++) {
			for (let i = c; i <= j; i++) {
				const v = dp[c - 1][i - 1] + cost(i, j)
				if (v < dp[c][j]) {
					dp[c][j] = v
					from[c][j] = i
				}
			}
		}
	}
	const starts: number[] = []
	let j = n - 1
	for (let c = k - 1; c > 0; c--) {
		const i = from[c][j]
		starts.unshift(i)
		j = i - 1
	}
	return [0, ...starts].map((i) => s[i])
}

/** Fisher–Jenks classes, best class to the top grade; F starts at the lowest final in E's class. */
export function naturalBreaksScale(
	grades: Grade[],
	finals: number[]
): number[] {
	const lows = jenksBreaks(finals, grades.length).reverse()
	return normalize(
		grades.map((_, i) => lows[Math.min(i, lows.length - 1)] ?? 0)
	)
}

/** A forced curve: quotas (% per grade, top first, totalling 100). Bigoni et al. 2015; Boeck et al. 2026. */
export function percentileScale(
	grades: Grade[],
	finals: number[],
	quotas: number[]
): number[] {
	const total = round2(quotas.reduce((a, b) => a + (Number(b) || 0), 0))
	if (quotas.length !== grades.length || total !== 100) {
		throw new Error(__('The shares must total 100%.'))
	}
	const s = [...finals].sort((a, b) => b - a)
	let cumulative = 0
	return normalize(
		quotas.map((q) => {
			cumulative += Number(q) || 0
			const index = Math.round((cumulative * s.length) / 100)
			return index > 0 ? s[index - 1] : (s[0] ?? 100) + 0.01
		})
	)
}

export function suggestScale(
	method: ScaleMethod,
	grades: Grade[],
	finals: number[],
	inputs: { L?: number; quotas?: number[] } = {}
): number[] {
	switch (method) {
		case 'Absolute':
			return absoluteScale(grades, inputs.L ?? 33)
		case 'Cohen':
			return cohenScale(grades, finals)
		case 'Mean ± SD':
			return meanSdScale(grades, finals)
		case 'Natural breaks':
			return naturalBreaksScale(grades, finals)
		case 'Percentile':
			return percentileScale(grades, finals, inputs.quotas || [])
	}
}

/** §8.5: the final rounded to 2 decimals, compared from the top grade down. */
export function gradeOf(final: number, grades: Grade[]): Grade | null {
	const value = round2(final)
	return grades.find((g) => value >= g.min_marks) ?? null
}

export interface Distribution {
	counts: Record<string, number>
	graded: number
	passed: number
	failed: number
	passPercent: number | null
	averagePoint: number | null
}

/** §8.7: the histogram, pass / fail counts and the batch's average grade point. */
export function distribution(finals: number[], grades: Grade[]): Distribution {
	const counts: Record<string, number> = Object.fromEntries(
		grades.map((g) => [g.grade, 0])
	)
	let passed = 0
	let points = 0
	for (const final of finals) {
		const grade = gradeOf(final, grades)
		if (!grade) continue
		counts[grade.grade] += 1
		if (!grade.is_fail) passed += 1
		points += grade.grade_point
	}
	const graded = finals.length
	return {
		counts,
		graded,
		passed,
		failed: graded - passed,
		passPercent: graded ? round2((passed / graded) * 100) : null,
		averagePoint: graded ? round2(points / graded) : null,
	}
}
