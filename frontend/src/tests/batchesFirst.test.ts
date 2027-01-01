// This fork is built around batches. A merge that brings upstream's order back fails here.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, it, vi } from 'vitest'

const { user } = vi.hoisted(() => {
	// @/utils pulls in plyr, which touches matchMedia at import time.
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {},
	})) as unknown as typeof window.matchMedia
	return { user: { data: null as Record<string, unknown> | null } }
})
vi.mock('@/stores/user', () => ({ usersStore: () => ({ userResource: user }) }))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: {} }, programs: { data: null } }),
}))

import { getSidebarLinks } from '@/utils'

it('opens the staff home on Batches, listed before Courses', () => {
	const home = readFileSync(
		resolve(__dirname, '../pages/Home/AdminHome.vue'),
		'utf8'
	)
	expect(home).toContain("const tab = ref<Kind>('Batch')")
	const batches = home.indexOf("{ label: __('Batches'), value: 'Batch' }")
	expect(batches).toBeGreaterThan(-1)
	expect(
		home.indexOf("{ label: __('Courses'), value: 'Course' }")
	).toBeGreaterThan(batches)
})

it.each([
	[{ is_instructor: true }, true],
	[{ is_moderator: true }, true],
	[{ is_student: true }, false],
	[{ is_evaluator: true }, false],
	[null, false],
])('shows %j the Statistics link: %s', (data, shown) => {
	user.data = data
	const links = getSidebarLinks().flatMap(
		(group: { items: { to?: string }[] }) => group.items
	)
	expect(links.some((link: { to?: string }) => link.to === 'Statistics')).toBe(
		shown
	)
})

it.each([
	'pages/Forms/AssessmentForm.vue',
	'components/Settings/Coupons/CouponForm.vue',
	'components/Settings/Transactions/TransactionForm.vue',
])('starts a fresh record picker when its type changes in %s', (path) => {
	const source = readFileSync(resolve(__dirname, '..', path), 'utf8')
	const [, key, doctype] = source.match(/:key="([^"]+)"\s+:doctype="([^"]+)"/)!
	expect(key).toBe(doctype)
})
