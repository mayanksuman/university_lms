import { afterEach, describe, expect, it, vi } from 'vitest'
import { createTransport } from '@/data/sdk/transport'
import { sendSubmitBeacon } from '@/utils/quizBeacon'

const open = (url: string) => window.history.replaceState({}, '', url)

describe('submissionBatch', () => {
	afterEach(() => {
		open('/')
		vi.unstubAllGlobals()
	})

	const sentHeaders = async () => {
		const fetch = vi.fn(async () => new Response('{}'))
		vi.stubGlobal('fetch', fetch)
		await createTransport().request('GET', '/api/method/ping')
		return (fetch.mock.calls[0] as unknown as [string, RequestInit])[1]
			.headers as Record<string, string>
	}

	it('names the batch the page was opened for on every request', async () => {
		open('/quiz/q1?batch=' + encodeURIComponent('गणित-a'))
		expect((await sentHeaders())['X-LMS-Batch']).toBe(
			encodeURIComponent('गणित-a')
		)
	})

	it('sends nothing from other pages', async () => {
		open('/quiz/q1')
		expect(await sentHeaders()).not.toHaveProperty('X-LMS-Batch')
	})

	it('names it in the beacon, which cannot carry headers', () => {
		const sendBeacon = vi.fn((_url: string, _body: URLSearchParams) => true)
		vi.stubGlobal('navigator', { sendBeacon })
		const beacon = { quiz: 'q1', results: '[]', violationCount: 0, reason: 'x' }
		open('/quiz/q1?batch=b1')
		sendSubmitBeacon(beacon)
		open('/quiz/q1')
		sendSubmitBeacon(beacon)
		expect(sendBeacon.mock.calls.map(([, body]) => body.get('batch'))).toEqual([
			'b1',
			null,
		])
	})
})
