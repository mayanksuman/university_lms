// This fork is built around batches, so the staff home opens on its Batches tab,
// listed before Courses (the learner home's order is lms/tests/test_home_batches.py).
// Catches a rebase that brings upstream's courses-first order back
// (FORK_GUIDELINES.md, section 1: fork tests in their own file).
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const source = readFileSync(
	resolve(__dirname, '../pages/Home/AdminHome.vue'),
	'utf8',
)

describe('the staff home puts batches first', () => {
	it('opens on the Batches tab', () => {
		expect(source).toContain("const tab = ref<Kind>('Batch')")
	})

	it('lists the Batches tab before Courses', () => {
		const batches = source.indexOf("{ label: __('Batches'), value: 'Batch' }")
		const courses = source.indexOf("{ label: __('Courses'), value: 'Course' }")
		expect(batches).toBeGreaterThan(-1)
		expect(courses).toBeGreaterThan(batches)
	})
})
