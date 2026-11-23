// The sidebar's Statistics link is for instructors and moderators only: not
// students, TAs or guests. Kept apart from upstream's sidebar tests
// (FORK_GUIDELINES.md, section 1).
import { describe, expect, it, vi } from 'vitest'

const { session } = vi.hoisted(() => {
	// @/utils pulls in plyr, which touches matchMedia at import time.
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {},
	})) as unknown as typeof window.matchMedia
	return { session: { data: null as Record<string, unknown> | null } }
})

vi.mock('@/stores/user', () => ({
	usersStore: () => ({ userResource: session }),
}))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: {} }, programs: { data: null } }),
}))

import { getSidebarLinks } from '@/utils'

const seesStatistics = (user: Record<string, unknown> | null) => {
	session.data = user
	return getSidebarLinks()
		.flatMap((group: { items: { to?: string }[] }) => group.items)
		.some((item: { to?: string }) => item.to === 'Statistics')
}

describe('the Statistics link', () => {
	it('shows for instructors and moderators', () => {
		expect(seesStatistics({ is_instructor: true })).toBe(true)
		expect(seesStatistics({ is_moderator: true })).toBe(true)
	})

	it('stays off for students, TAs and guests', () => {
		expect(seesStatistics({ is_student: true })).toBe(false)
		expect(seesStatistics({ is_evaluator: true })).toBe(false)
		expect(seesStatistics(null)).toBe(false)
	})
})
