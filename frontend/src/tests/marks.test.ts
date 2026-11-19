// Marks are stored and shown with at most two decimal places.
import { describe, expect, it } from 'vitest'
import { displayMarks } from '@/utils/marks'

describe('displayMarks', () => {
	it('rounds to at most two decimal places', () => {
		expect(displayMarks(0.6667)).toBe(0.67)
		expect(displayMarks(3.3333)).toBe(3.33)
		expect(displayMarks(2.5)).toBe(2.5)
		expect(displayMarks(4)).toBe(4)
		expect(String(displayMarks(1.005))).toBe('1.01')
	})

	it('keeps negative marks and reads strings', () => {
		expect(displayMarks(-2)).toBe(-2)
		expect(displayMarks(-0.0001)).toBe(0)
		expect(displayMarks('1.23456')).toBe(1.23)
	})

	it('shows nothing-yet as 0', () => {
		expect(displayMarks(null)).toBe(0)
		expect(displayMarks(undefined)).toBe(0)
		expect(displayMarks('')).toBe(0)
		expect(displayMarks('abc')).toBe(0)
	})

	it('rounds away floating-point noise in a summed total', () => {
		expect(displayMarks(0.1 + 0.2)).toBe(0.3)
	})
})
