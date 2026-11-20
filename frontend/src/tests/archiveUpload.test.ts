import { describe, expect, it, vi } from 'vitest'

vi.hoisted(() => {
	// @/utils pulls in plyr, which touches matchMedia at import time.
	if (!window.matchMedia)
		Object.assign(window, {
			matchMedia: () => ({
				matches: false,
				addEventListener: () => {},
				removeEventListener: () => {},
			}),
		})
})

import { validateFile } from '@/utils'

vi.stubGlobal('__', (text: string) => text)

const file = (name: string) => new File(['x'], name)

describe('validateFile for an Archive assignment', () => {
	it('takes .zip, .zst and .tar.gz', async () => {
		for (const name of ['work.zip', 'WORK.ZIP', 'work.zst', 'work.tar.gz']) {
			expect(await validateFile(file(name), false, 'archive')).toBeNull()
		}
	})

	it('refuses other archives', async () => {
		// validateFile logs each rejection.
		vi.spyOn(console, 'error').mockImplementation(() => {})
		for (const name of ['work.gz', 'work.tgz', 'work.rar', 'zip']) {
			expect(await validateFile(file(name), false, 'archive')).toBe(
				'Upload a .zip, .zst or .tar.gz archive.'
			)
		}
	})
})

describe('uploadArchive', async () => {
	const { uploadArchive } = await import('@/utils/archiveUpload')
	const respond = (ok: boolean, body: unknown) =>
		vi.fn(async () => ({ ok, json: async () => body }))

	it('posts the whole file to the Archive endpoint and returns the saved File', async () => {
		const fetch = respond(true, { message: { file_url: '/private/files/work.zip' } })
		vi.stubGlobal('fetch', fetch)
		const onProgress = vi.fn()
		const work = new File(['abc'], 'work.zip')

		expect(await uploadArchive('ASG 1', work, onProgress)).toEqual({
			file_url: '/private/files/work.zip',
		})
		const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
		expect(url).toBe(
			'/api/method/lms.lms.assignment_attachment.upload_compressed_file?assignment=ASG%201'
		)
		expect(init.method).toBe('POST')
		expect((init.body as FormData).get('file')).toBeInstanceOf(File)
		expect(onProgress).toHaveBeenCalledWith(3, 3)
	})

	it("throws the server's message when it refuses the file", async () => {
		vi.stubGlobal(
			'fetch',
			respond(false, {
				_server_messages: JSON.stringify([
					JSON.stringify({ message: 'Upload a .zip, .zst or .tar.gz archive.' }),
				]),
			})
		)
		await expect(uploadArchive('ASG-1', file('work.zip'))).rejects.toThrow(
			'Upload a .zip, .zst or .tar.gz archive.'
		)
	})
})
