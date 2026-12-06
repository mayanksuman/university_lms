<template>
	<!-- An evaluator reads the PDF inline, marks it up with the viewer's tools,
	     and the annotations persist on the submission. A learner viewing their
	     graded submission sees them read-only. -->
	<PdfViewer
		data-testid="assignment-pdf"
		:file="file"
		:editable="canGrade"
		:annotation-persistence="persistence"
		:initial-annotations="initialAnnotations"
		:downloadable="downloadable"
		@change="save"
		@vue:mounted="askBeforeLeaving"
	/>
</template>

<script setup lang="ts">
// The PDF half of a PDF-type assignment submission (Assignment.vue). Its own
// component so Assignment.vue, a busy upstream file, gains only one tag.
import { computed, defineAsyncComponent, onBeforeUnmount } from 'vue'
import { hasUnsavedAnnotations, saveAnnotations } from '@/utils/annotationSaver'
import type { SubmissionResource } from '@/utils/annotationSaver'

// Loaded on demand: pdf.js is only needed once a PDF submission is open.
const PdfViewer = defineAsyncComponent(() =>
	import('@/components/PdfViewer.vue').then((module) => module.default),
)

// pdf.js serialises each editor (ink, highlight, freetext) as its own record
// keyed by an internal id. The viewer owns the inner shape; this component
// only persists and rehydrates the dict.
type AnnotationPayload = Record<string, unknown>

const props = withDefaults(
	defineProps<{
		file: string
		// Assignment.vue's document resource for the submission, so a save here
		// keeps its copy of the doc current (a later grade save sends the whole doc).
		resource: SubmissionResource | null
		canGrade: boolean
		// A PDF inside an Assignment Kit submission (ArchiveReview): its annotations are
		// stored under this path, as { path: annotations }, beside the other files'.
		path?: string
		// False for a learner reviewing an archive: they view, never download.
		downloadable?: boolean
		// A learner's marks are held (composables/useResultHold): no annotations yet.
		hideAnnotations?: boolean
	}>(),
	{ downloadable: true },
)

// An evaluator's annotations always save as they draw (no switch to turn it
// off); a learner's view is read-only, so nothing they do could be written back.
const persistence = computed(() => (props.canGrade ? 'forced' : 'disabled'))

const storedAnnotations = (): AnnotationPayload | null => {
	const raw = props.resource?.doc?.evaluator_annotations
	if (!raw || props.hideAnnotations) return null
	try {
		const parsed = JSON.parse(raw)
		if (parsed && typeof parsed === 'object') return parsed
	} catch (e) {
		console.warn(
			'AssignmentPdfReview: could not parse evaluator_annotations',
			e,
		)
	}
	return null
}

const initialAnnotations = computed<AnnotationPayload | null>(() => {
	const stored = storedAnnotations()
	if (!props.path) return stored
	const own = stored?.[props.path]
	return own && typeof own === 'object' ? (own as AnnotationPayload) : null
})

const save = (payload: AnnotationPayload): void => {
	// Only evaluators get an editable viewer, so only they can emit. Guarded
	// anyway; the server (lms/lms/evaluator_annotations.py) is the real gate.
	if (!props.canGrade || !props.resource?.doc?.name) return
	const value = props.path
		? { ...(storedAnnotations() || {}), [props.path]: payload }
		: payload
	saveAnnotations(props.resource, JSON.stringify(value))
}

// Closing the page with a save still on its way: the browser asks first.
const warnUnsaved = (e: BeforeUnloadEvent): void => {
	if (hasUnsavedAnnotations(props.resource)) e.preventDefault()
}
// Once the viewer is there: its own listener, which ends and saves what's being
// drawn, has to run before this one.
const askBeforeLeaving = (): void =>
	window.addEventListener('beforeunload', warnUnsaved)
onBeforeUnmount(() => window.removeEventListener('beforeunload', warnUnsaved))
</script>
