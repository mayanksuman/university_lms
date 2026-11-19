// Saves a submission's PDF annotations as the evaluator draws.
//
// Not through the document resource's setValue: that swaps the whole document
// for the server's on success, and for an older copy on failure, which would
// drop marks and comments typed in the grading form but not yet saved.
import { call, toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'

const DOCTYPE = 'LMS Assignment Submission'
const RETRY_MS = 5000

interface Doc {
	name?: string
	modified?: string
	evaluator_annotations?: string | null
	[field: string]: unknown
}

export interface SubmissionResource {
	doc?: Doc | null
	originalDoc?: Doc | null
}

interface Saver {
	next: string | null // the newest annotations not sent yet
	sending: boolean
	retry: ReturnType<typeof setTimeout> | undefined
	warned: boolean
}

// By submission: a kit's PDFs each have a viewer, and share one field.
const savers = new WeakMap<object, Saver>()

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

// Takes what the server changed, except fields edited here and not saved yet.
function takeSaved(resource: SubmissionResource, saved: Doc) {
	const { doc, originalDoc } = resource
	if (!doc) return
	for (const field of Object.keys(saved)) {
		if (field === 'evaluator_annotations') continue
		const edited = originalDoc && !same(doc[field], originalDoc[field])
		// Only a real change: writing an equal value would reset the rubric's picks.
		if (!edited && !same(doc[field], saved[field])) doc[field] = saved[field]
		if (originalDoc) originalDoc[field] = saved[field]
	}
}

async function send(resource: SubmissionResource, saver: Saver) {
	const doc = resource.doc
	if (saver.sending || saver.next == null || !doc?.name) return
	clearTimeout(saver.retry)
	const value = saver.next
	saver.next = null
	saver.sending = true
	let again = true
	try {
		const saved = await call<Doc>('frappe.client.set_value', {
			doctype: DOCTYPE,
			name: doc.name,
			fieldname: { evaluator_annotations: value },
		})
		saver.warned = false
		takeSaved(resource, saved ?? {})
	} catch (e) {
		const err = e as FrappeResourceError
		saver.next ??= value
		again = false
		console.error(err)
		// Refused by the server: trying again won't help, the next edit might.
		const refusal = err.messages?.[0]
		if (!refusal)
			saver.retry = setTimeout(() => send(resource, saver), RETRY_MS)
		if (!saver.warned)
			toast.error(refusal || __('Your annotations could not be saved. Trying again.'))
		saver.warned = true
	} finally {
		saver.sending = false
	}
	if (again) send(resource, saver)
}

export function saveAnnotations(resource: SubmissionResource, value: string) {
	if (!resource.doc) return
	let saver = savers.get(resource)
	if (!saver) {
		saver = {
			next: null,
			sending: false,
			retry: undefined,
			warned: false,
		}
		savers.set(resource, saver)
	}
	// Kept current now, so another file's save merges into it.
	resource.doc.evaluator_annotations = value
	if (resource.originalDoc) resource.originalDoc.evaluator_annotations = value
	saver.next = value
	send(resource, saver)
}

export function hasUnsavedAnnotations(resource: SubmissionResource | null) {
	const saver = resource && savers.get(resource)
	return !!saver && (saver.sending || saver.next != null)
}
