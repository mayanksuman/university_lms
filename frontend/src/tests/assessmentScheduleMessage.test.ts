// Assignments word their schedule like the quiz's notice: today, tomorrow, or a
// weekday and date (the year only when it isn't this one) with the time.
import { mount } from '@vue/test-utils'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { useAssessmentSchedule } from '@/composables/useAssessmentSchedule'

String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}

const messages = {
	opens: {
		today: 'Opens today at {0}.',
		tomorrow: 'Opens tomorrow at {0}.',
		later: 'Opens on {0} at {1}.',
	},
	ended: 'Closed on {0} at {1}.',
}

function messageFor(start: string | null, end: string | null) {
	let message = ''
	mount(
		defineComponent({
			setup() {
				const { scheduleMessage } = useAssessmentSchedule(
					() => ({
						enable_scheduling: 1,
						schedule_start_iso: start,
						schedule_end_iso: end,
					}),
					messages,
				)
				message = scheduleMessage.value
				return () => h('div')
			},
		}),
	)
	return message
}

let tz: string | undefined
beforeAll(() => {
	tz = process.env.TZ
	process.env.TZ = 'UTC'
})
// Each test: tests/setup.ts puts the real clock back after every one.
beforeEach(() => {
	vi.useFakeTimers()
	vi.setSystemTime(new Date('2026-11-05T15:00:00Z'))
})
afterAll(() => {
	process.env.TZ = tz
})

describe('assessment schedule message', () => {
	it('says today, tomorrow, or the weekday and date it opens', () => {
		expect(messageFor('2026-11-05T18:00:00Z', null)).toBe(
			'Opens today at 6:00 PM.',
		)
		expect(messageFor('2026-11-06T09:00:00Z', null)).toBe(
			'Opens tomorrow at 9:00 AM.',
		)
		expect(messageFor('2026-11-17T10:32:00Z', null)).toBe(
			'Opens on Tuesday, 17 November at 10:32 AM.',
		)
		expect(messageFor('2027-01-04T09:00:00Z', null)).toBe(
			'Opens on Monday, 4 January 2027 at 9:00 AM.',
		)
	})

	it('says the day and time it closed', () => {
		expect(messageFor(null, '2026-11-03T18:00:00Z')).toBe(
			'Closed on Tuesday, 3 November at 6:00 PM.',
		)
	})
})
