// An Archive assignment's .zip, .zst or .tar.gz goes to Learning's own endpoint, not
// upload_file: upload_file refuses archives from learners (no desk access), and this
// one checks the archive's format as it saves it (lms/lms/assignment_attachment.py).
// ChunkedFileUploader calls it through its `upload` prop. The endpoint takes the whole
// file in one request.
const serverMessage = (body: any): string | undefined => {
	try {
		return JSON.parse(JSON.parse(body._server_messages)[0]).message
	} catch {
		return body?.message || undefined
	}
}

export async function uploadArchive(
	assignment: string,
	file: File,
	onProgress?: (uploaded: number, total: number) => void
): Promise<any> {
	const form = new FormData()
	form.append('file', file, file.name)
	const response = await fetch(
		`/api/method/lms.lms.assignment_attachment.upload_compressed_file?assignment=${encodeURIComponent(assignment)}`,
		{
			method: 'POST',
			credentials: 'include',
			headers: { 'X-Frappe-CSRF-Token': window.csrf_token || '' },
			body: form,
		}
	)
	const body = await response.json().catch(() => ({}))
	if (!response.ok) {
		throw new Error(serverMessage(body) || __('Error Uploading File'))
	}
	onProgress?.(file.size, file.size)
	return body.message
}
