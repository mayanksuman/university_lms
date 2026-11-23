import { describe, expect, it } from 'vitest'
import { externalTemplate, readExternalUpload } from '@/utils/externalMarks'
import { rulesText } from '@/utils/gradebook'

const mid = { name: 'ext1', title: 'Mid-Semester Examination', max_marks: 50 }
const students = [
	{ student: 'e2', full_name: 'Bilal, Khan', roll: '24CS10' },
	{ student: 'e1', full_name: 'Asha Rao', roll: '24CS2' },
	{ student: 'e3', full_name: 'Chen Wei', roll: '24CS3' },
]
const header = 'Roll,Student,Mid-Semester Examination (out of 50)'

describe('external marks CSV', () => {
	it('templates every learner by roll with an empty marks column', () => {
		const lines = externalTemplate(students, mid)
			.replace(/^﻿/, '')
			.trim()
			.split('\r\n')
		expect(lines).toEqual([
			header,
			'24CS2,Asha Rao,',
			'24CS3,Chen Wei,',
			'24CS10,"Bilal, Khan",',
		])
	})

	it('fills in marks already uploaded, and leaves the rest blank', () => {
		const existing = {
			e1: {
				state: 'graded' as const,
				obtained: 37.5,
				maximum: 50,
				passed: null,
			},
			e2: { state: 'graded' as const, obtained: 0, maximum: 50, passed: null },
			e3: {
				state: 'not_graded' as const,
				obtained: null,
				maximum: 50,
				passed: null,
			},
		}
		const lines = externalTemplate(students, mid, existing)
			.replace(/^\ufeff/, '')
			.trim()
			.split('\r\n')
		expect(lines.slice(1)).toEqual([
			'24CS2,Asha Rao,37.5',
			'24CS3,Chen Wei,',
			'24CS10,"Bilal, Khan",0',
		])
	})

	it('reads a filled-in template: marks, 0, and blank to clear', () => {
		const text = `${header}\r\n24CS2,Asha Rao,37.5\r\n24CS3,Chen Wei,\r\n24CS10,"Bilal, Khan",0\r\n`
		expect(readExternalUpload(text, students, mid)).toEqual({
			marks: { e1: 37.5, e3: '', e2: 0 },
			errors: [],
		})
	})

	it('lists every problem', () => {
		const text = [
			header,
			'24CS2,A,51',
			'24CS99,X,10',
			'24CS3,C,abc',
			'24CS2,A,10',
			'24cs10,B,-1',
		].join('\n')
		const { errors } = readExternalUpload(text, students, mid)
		expect(errors).toEqual([
			'Line 2: 51 is not between 0 and 50.',
			'Line 3: no learner of this batch has roll 24CS99.',
			'Line 4: abc is not a number.',
			'Line 5: roll 24CS2 appears more than once.',
			'Line 6: -1 is not between 0 and 50.',
		])
	})

	it('refuses a template made for another assessment', () => {
		const text =
			'Roll,Student,End Semester Exam (out of 100)\n24CS2,Asha Rao,40\n'
		expect(readExternalUpload(text, students, mid).errors[0]).toMatch(
			/not the template for Mid-Semester Examination/
		)
	})

	it('calls a group of external assessments exams', () => {
		const exams = ['Mid', 'End'].map((t) => ({
			row: t,
			type: 'LMS External Assessment',
			name: t,
			title: t,
			group: 'Exams',
			pass_fail: false,
		}))
		expect(
			rulesText([{ name: 'Exams', weight: 100, best_of: 0 }], exams)[0]
		).toBe('Exams: 100% of the final grade, from all 2 exams.')
	})
})
