// The dashboard's red attendance (isLowAttendance) follows the batch's Minimum
// Attendance (%), as the server's at-risk rule does. Kept apart from upstream's
// tests (FORK_GUIDELINES.md, section 1).
import { describe, expect, it } from 'vitest'
import { isLowAttendance } from '@/utils/dashboard/batchStudent'

describe('isLowAttendance', () => {
	it("uses the batch's minimum, not a fixed half", () => {
		// 10 of 15 held is 67%: fine at 50, red at 75.
		expect(isLowAttendance(10, 15, 50)).toBe(false)
		expect(isLowAttendance(10, 15, 75)).toBe(true)
	})

	it('is not red at exactly the minimum, at 0, or before any class is held', () => {
		expect(isLowAttendance(3, 4, 75)).toBe(false)
		expect(isLowAttendance(0, 15, 0)).toBe(false)
		expect(isLowAttendance(0, 0, 75)).toBe(false)
	})
})
