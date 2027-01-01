import { afterEach, describe, expect, it, vi } from 'vitest'

describe('serverNow', () => {
	afterEach(() => {
		vi.restoreAllMocks()
		vi.unstubAllGlobals()
		vi.resetModules()
	})

	it("follows the server's clock from the ping's Date header", async () => {
		const device = Date.parse('2026-11-25T06:00:00Z')
		vi.spyOn(Date, 'now').mockReturnValue(device)
		const fetch = vi.fn().mockResolvedValue({
			headers: new Headers({ Date: 'Wed, 25 Nov 2026 06:10:00 GMT' }),
		})
		vi.stubGlobal('fetch', fetch)
		const { serverNow } = await import('@/utils/serverTime')

		expect(serverNow().getTime()).toBe(device) // device clock until the ping answers
		await vi.waitFor(() =>
			expect(serverNow().getTime()).toBe(device + 10 * 60000)
		)
		serverNow()
		expect(fetch).toHaveBeenCalledTimes(1)
		expect(fetch).toHaveBeenCalledWith('/api/method/ping')
	})

	it('keeps the device clock when the ping fails', async () => {
		vi.spyOn(Date, 'now').mockReturnValue(1000)
		vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
		const { serverNow } = await import('@/utils/serverTime')
		serverNow()
		await new Promise((r) => setTimeout(r))
		expect(serverNow().getTime()).toBe(1000)
	})
})
