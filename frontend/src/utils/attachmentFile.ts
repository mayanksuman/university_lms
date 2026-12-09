// How a Link File block names and sizes its file (utils/attachment.ts).

// The name to show and save as: the stored name, else the URL's last part.
export const attachmentName = (fileUrl?: string, fileName?: string): string => {
	if (fileName) return fileName
	const url = fileUrl || ''
	// A learner's copy names serve_resource, with the stored URL in file_url.
	const served = url.match(/[?&]file_url=([^&#]+)/)
	const path = served ? served[1] : url.split(/[?#]/)[0]
	const last = path.split('/').pop() || ''
	try {
		return decodeURIComponent(last)
	} catch {
		return last
	}
}

export const formatBytes = (bytes?: number): string => {
	const value = Number(bytes)
	if (!Number.isFinite(value) || value <= 0) return ''
	const units = ['B', 'KB', 'MB', 'GB']
	let size = value
	let unit = 0
	while (size >= 1024 && unit < units.length - 1) {
		size /= 1024
		unit++
	}
	return `${unit ? size.toFixed(1) : size} ${units[unit]}`
}
