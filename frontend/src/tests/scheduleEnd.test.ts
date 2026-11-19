import { describe, expect, it } from 'vitest'
import { endOfDayIfNew } from '@/utils/scheduleEnd'

describe('endOfDayIfNew', () => {
	it('closes a first date-only pick at 23:59', () => {
		expect(endOfDayIfNew(null, '2026-12-01 00:00:00')).toBe(
			'2026-12-01 23:59:00',
		)
		expect(endOfDayIfNew('', '2026-12-01 00:00:00')).toBe('2026-12-01 23:59:00')
	})

	it('keeps a chosen time, a later change and a cleared value', () => {
		expect(endOfDayIfNew(null, '2026-12-01 18:00:00')).toBe(
			'2026-12-01 18:00:00',
		)
		expect(endOfDayIfNew('2026-12-01 23:59:00', '2026-12-02 00:00:00')).toBe(
			'2026-12-02 00:00:00',
		)
		expect(endOfDayIfNew('2026-12-01 23:59:00', '')).toBe('')
	})
})
