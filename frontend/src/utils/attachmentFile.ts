// Fork: the name a Link File block shows and saves as: the stored one, else the URL's last part.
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
