// Saves a submission's PDF annotations as the evaluator draws.
import { toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import type { FrappeError } from '@/data'

const RETRY_MS = 5000

export interface AnnotatedSubmission {
	name: string
	evaluator_annotations?: string | null
}

interface Saver {
	next: string | null // the newest annotations not sent yet
	sending: boolean
	retry?: ReturnType<typeof setTimeout>
	warned: boolean
}

// By submission name: a grade saved meanwhile swaps the page's copy of it.
const savers = new Map<string, Saver>()

async function send(name: string, saver: Saver): Promise<void> {
	if (saver.sending || saver.next == null) return
	clearTimeout(saver.retry)
	const annotations = saver.next
	saver.next = null
	saver.sending = true
	let again = true
	try {
		await useFrappe().call.post(
			'lms.lms.evaluator_annotations.save_annotations',
			{ submission: name, annotations }
		)
		saver.warned = false
	} catch (e) {
		const err = e as FrappeError
		saver.next ??= annotations
		again = false
		console.error(err)
		// Refused by the server: trying again won't help, the next edit might.
		const refusal = err.messages?.[0]
		if (!refusal) saver.retry = setTimeout(() => send(name, saver), RETRY_MS)
		if (!saver.warned)
			toast.error(
				refusal || __('Your annotations could not be saved. Trying again.')
			)
		saver.warned = true
	} finally {
		saver.sending = false
	}
	if (again) send(name, saver)
}

export function saveAnnotations(
	submission: AnnotatedSubmission,
	value: string
): void {
	const saver = savers.get(submission.name) ?? {
		next: null,
		sending: false,
		warned: false,
	}
	savers.set(submission.name, saver)
	// Kept current now, so another file's save merges into it.
	submission.evaluator_annotations = value
	saver.next = value
	send(submission.name, saver)
}

export function hasUnsavedAnnotations(name: string): boolean {
	const saver = savers.get(name)
	return !!saver && (saver.sending || saver.next != null)
}
