<template>
	<PageHeader :breadcrumbs="breadcrumbs">
		<template #actions>
			<template v-if="canManageAssignments">
				<HeaderButton
					v-if="!isNew"
					:route="{
						name: 'AssignmentSubmissions',
						query: { assignment: assignmentID },
					}"
					:label="__('Check Submissions')"
					icon="lucide-clipboard-list"
				/>
				<HeaderButton
					v-if="canEdit"
					data-testid="assignment-save"
					:label="isNew ? __('Create') : __('Save')"
					variant="solid"
					:loading="saving"
					@click="saveAssignment"
				/>
			</template>
		</template>
	</PageHeader>
	<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	<div v-if="refusal" class="p-5 text-base text-ink-gray-6">
		{{ refusal }}
	</div>
	<FormSkeleton
		v-else-if="isAssignmentPending"
		class="p-5"
		:switches="1"
		box="h-56"
	/>
	<div
		v-else
		class="grid min-w-0 flex-1 grid-cols-1 text-base lg:min-h-0 lg:grid-cols-[7fr,3fr]"
	>
		<div class="flex min-h-0 flex-col gap-8 overflow-y-auto p-5">
			<p
				v-if="canWrite === false"
				data-testid="assignment-read-only-note"
				class="text-ink-gray-6"
			>
				{{ __('Only the authors of this assignment can edit it.') }}
			</p>
			<div
				role="group"
				:aria-labelledby="questionLabelId"
				class="space-y-1.5"
			>
				<InputLabel
					:id="questionLabelId"
					data-testid="assignment-question-label"
					:label="__('Question')"
					:required="true"
				/>
				<RichTextEditor
					:ariaLabelledby="questionLabelId"
					:ariaRequired="true"
					:content="assignment.question"
					@change="(val: string) => (assignment.question = val)"
					:editable="canEdit"
					:fixedMenu="true"
					minHeight="12rem"
				/>
			</div>
			<AssignmentReferenceFiles
				v-if="assignment.type !== 'Assignment Kit'"
				v-model="assignment.reference_files"
				:editable="canEdit"
			/>
			<AssignmentGradingFields
				part="rubric"
				:assignment="assignment"
				:disabled="!canEdit"
				:rubricLocked="Boolean(assignmentDoc?.doc?.use_rubric)"
			/>
			<AssignmentKitSettings
				v-if="!isNew && assignmentDoc?.doc?.type === 'Assignment Kit'"
				:assignmentID="assignmentID"
				:disabled="!canEdit"
			/>
		</div>
		<fieldset
			:disabled="!canEdit"
			data-testid="assignment-fields"
			class="order-first m-0 flex min-w-0 flex-col gap-4 border-0 border-b p-5 lg:order-none lg:min-h-0 lg:overflow-y-auto lg:border-b-0 lg:border-s"
		>
			<h2 class="text-lg font-semibold text-ink-gray-9">
				{{ __('Settings') }}
			</h2>
			<FormControl
				v-model="assignment.title"
				:label="__('Title')"
				:required="true"
			/>
			<FormControl
				v-model="assignment.type"
				type="select"
				:options="assignmentOptions"
				:label="__('Submission Type')"
				:required="true"
			/>
			<Link
				v-model="assignment.course"
				:label="__('Course')"
				doctype="LMS Course"
				placeholder=" "
			/>
			<BooleanSwitch
				v-model="assignment.enable_scheduling"
				size="sm"
				:label="__('Enable Scheduling')"
				:description="
					__('Restrict when learners can submit this assignment.')
				"
			/>
			<FormControl
				v-if="assignment.enable_scheduling"
				type="datetime"
				v-model="assignment.schedule_start"
				format="YYYY-MM-DD HH:mm"
				:label="__('Schedule Start')"
				:required="true"
			/>
			<FormControl
				v-if="assignment.enable_scheduling"
				type="datetime"
				:model-value="assignment.schedule_end"
				@update:model-value="
					(val) =>
						(assignment.schedule_end = endOfDayIfNew(assignment.schedule_end, val))
				"
				format="YYYY-MM-DD HH:mm"
				:label="__('Schedule End')"
				:description="
					__(
						'Optional. Leave empty to keep the assignment open after it starts.'
					)
				"
			/>
			<AssignmentGradingFields
				part="settings"
				:assignment="assignment"
				:disabled="!canEdit"
				:rubricLocked="Boolean(assignmentDoc?.doc?.use_rubric)"
			/>
		</fieldset>
	</div>
</template>
<script setup lang="ts">
import { endOfDayIfNew } from '@/utils/scheduleEnd'
import {
	FormControl,
	createDocumentResource,
	createResource,
	toast,
} from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { computed, inject, reactive, shallowRef, useId, watch } from 'vue'
import { sanitizeOnWrite } from '@/utils/sanitizeOnWrite'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import AssignmentGradingFields from '@/components/AssignmentGradingFields.vue'
import { defineAsyncComponent } from 'vue'
// Assignment Kit (ASSIGNMENT_KIT_SPEC.md §2): loaded only for that type.
const AssignmentKitSettings = defineAsyncComponent(() =>
	import('@/components/AssignmentKitSettings.vue').then((m) => m.default)
)
const AssignmentReferenceFiles = defineAsyncComponent(() =>
	import('@/components/AssignmentReferenceFiles.vue').then((m) => m.default)
)
import { gradingFields } from '@/utils/assignmentGrading'
import { rubricProblem } from '@/utils/rubric'
import { useRouter } from 'vue-router'
import Link from '@/components/Controls/Link.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { InputLabel } from 'frappe-ui/experimental'
import { resourceErrorMessage, submitResource } from '@/utils/resource'
import { useCanWrite } from '@/composables/useCanWrite'

const questionLabelId = useId()

const props = withDefaults(defineProps<{ assignmentID?: string }>(), {
	assignmentID: 'new',
})

const user = inject<any>('$user')
const router = useRouter()

const isNew = computed(() => props.assignmentID === 'new')

// Placing an assignment grants use only, so a non-author opens it read-only.
const canWrite = useCanWrite('LMS Assignment', () =>
	isNew.value ? undefined : props.assignmentID
)
const canEdit = computed(() => canWrite.value === true)

// A page, like the quiz and programming exercise ones: the list is a crumb away,
// and it refetches on its own when opened again.
const breadcrumbs = computed(() => [
	{ label: __('Assignments'), route: { name: 'Assignments' } },
	{
		label: assignment.title || __('New Assignment'),
		route: isNew.value
			? { name: 'NewAssignment' }
			: { name: 'AssignmentForm', params: { assignmentID: props.assignmentID } },
	},
])

// Copied off the two places Assignments.vue gates this form today: the page
// guard at :104-106 (moderators and instructors only) and `readOnlyMode`, which
// hides the Create button (:19) and swallows the row click (:178). A URL goes
// through neither. This is a UX gate, not an authorization boundary — the
// server-side DocPerms on LMS Assignment are.
const canManageAssignments = computed<boolean>(() => {
	// Cast because Window carries no read_only_mode declaration.
	if ((window as Window & { read_only_mode?: boolean }).read_only_mode)
		return false
	return Boolean(user.data?.is_moderator || user.data?.is_instructor)
})

const refusal = computed(() =>
	canManageAssignments.value
		? null
		: __('You are not permitted to manage assignments.')
)

interface AssignmentFields {
	title: string
	type: string
	question: string
	course: string
	enable_scheduling: number
	schedule_start: string | null
	schedule_end: string | null
	max_marks?: number
	passing_percentage?: number
	reference_files?: string | null
}

const assignment = reactive<AssignmentFields>({
	title: '',
	type: '',
	question: '',
	course: '',
	enable_scheduling: 0,
	schedule_start: null,
	schedule_end: null,
})

// C4: edit mode used to copy its values out of the parent list's in-memory
// array, which is empty when someone lands here by link or reload — the form
// then rendered blank and a Save would have written those blanks back. Fetch
// the record ourselves instead, the same way JobForm.vue:182-190 does.
// createDocumentResource returns undefined when `name` is falsy
// (documentResource.js:15), so in create mode there is simply no resource.
const documentFor = (assignmentID: string) => {
	const editingName = assignmentID !== 'new' ? assignmentID : undefined
	return createDocumentResource({
		doctype: 'LMS Assignment',
		// frappe-ui types `name` as required even though documentResource.js:15
		// returns undefined for a falsy one — which is the create-mode contract
		// JobForm.vue:184 already relies on. Cast rather than invent a name.
		name: editingName as string,
		auto: Boolean(editingName),
		onError(err: FrappeResourceError) {
			toast.error(resourceErrorMessage(err, __('Error')))
			console.error(err)
		},
	})
}
// A page: after a create, the router reuses this instance for the edit route, so
// the resource follows the assignment rather than staying the create page's none.
const assignmentDoc = shallowRef(documentFor(props.assignmentID))
watch(
	() => props.assignmentID,
	(assignmentID) => (assignmentDoc.value = documentFor(assignmentID))
)

const isAssignmentPending = computed(() =>
	Boolean(assignmentDoc.value?.get.loading && !assignmentDoc.value.doc)
)

const loadingAnnouncement = useLoadingAnnouncement(
	() => isAssignmentPending.value,
	() => (assignmentDoc.value?.doc ? __('Assignment loaded') : '')
)

// C3: the watch this replaces had no `immediate`, so a directly mounted route
// never ran its load at all. It is still needed here alongside `auto`, because
// documentResource hands back a cached instance for a record already visited
// this session, whose `doc` is populated before this watcher is registered.
watch(
	() => assignmentDoc.value?.doc,
	(doc: any) => {
		if (!doc) return
		assignment.title = doc.title
		assignment.type = doc.type
		assignment.question = doc.question
		assignment.course = doc.course || ''
		assignment.enable_scheduling = doc.enable_scheduling ? 1 : 0
		assignment.schedule_start = doc.schedule_start || null
		assignment.schedule_end = doc.schedule_end || null
		if ('reference_files' in doc) assignment.reference_files = doc.reference_files
		Object.assign(assignment, gradingFields(doc))
	},
	{ immediate: true }
)

// Deliberately NOT the parent list's cache key.
// Assignments.vue:148-162 configures its list through CONSTRUCTOR options
// (fields, orderBy, transform) and createListResource discards the second
// caller's options for an identical key (listResource.js:15-22) — so on a cold
// deep link this form would create the instance first and strip the list of its
// field list and its date formatting.
const newAssignment = createResource({
	url: 'frappe.client.insert',
	makeParams: () => ({
		doc: { doctype: 'LMS Assignment', ...assignment },
	}),
	onSuccess(doc: { name: string }) {
		toast.success(__('Assignment created successfully'))
		// replace, not push: Back never reaches the empty create page.
		router.replace({ name: 'AssignmentForm', params: { assignmentID: doc.name } })
	},
	onError(err: FrappeResourceError) {
		toast.error(resourceErrorMessage(err, __('Error')))
		console.error(err)
	},
})

const saving = computed<boolean>(() =>
	Boolean(newAssignment.loading || assignmentDoc.value?.setValue?.loading)
)

// An image-only question has no text but is not empty.
const hasContent = (html: string): boolean =>
	html.replace(/<[^>]*>/g, '').trim().length > 0 || /<img\b/i.test(html)

const missingRequiredField = (): string | undefined => {
	const required: [string, boolean][] = [
		[__('Title'), Boolean(assignment.title)],
		[__('Submission Type'), Boolean(assignment.type)],
		[__('Question'), hasContent(assignment.question)],
	]
	return required.find(([, filled]) => !filled)?.[0]
}

const validateSchedule = (): boolean => {
	if (!assignment.enable_scheduling) {
		assignment.schedule_start = null
		assignment.schedule_end = null
		return true
	}
	if (!assignment.schedule_start) {
		toast.error(__('Schedule Start is required when scheduling is enabled.'))
		return false
	}
	if (
		assignment.schedule_end &&
		new Date(assignment.schedule_end) <= new Date(assignment.schedule_start)
	) {
		toast.error(__('Schedule End must be after Schedule Start.'))
		return false
	}
	return true
}

const validateFields = (): boolean => {
	assignment.title = sanitizeOnWrite(assignment.title.trim())
	assignment.question = sanitizeOnWrite(assignment.question)
	const missing = missingRequiredField()
	if (missing) {
		toast.error(__('Add a {0} before saving.').format(missing))
		return false
	}
	return validateSchedule()
}

const updateAssignment = (): void => {
	// setValue's beforeSubmit merges into `doc`, so it cannot run before the
	// fetch lands — documentResource.js:46-51 would Object.assign onto null.
	if (!assignmentDoc.value?.doc) return
	submitResource(
		assignmentDoc.value.setValue,
		{ ...assignment },
		{
			onSuccess() {
				toast.success(__('Assignment updated successfully'))
			},
			onError(err: FrappeResourceError) {
				toast.error(resourceErrorMessage(err, __('Error')))
				console.error(err)
			},
		}
	)
}

const saveAssignment = (): void => {
	if (saving.value) return
	if (!canManageAssignments.value || !canEdit.value) return
	if (!validateFields()) return
	const rubricError = rubricProblem(assignment)
	if (rubricError) return void toast.error(rubricError)
	if (isNew.value) newAssignment.submit()
	else updateAssignment()
}

const assignmentOptions = computed(() => {
	return [
		{ label: __('PDF'), value: 'PDF' },
		{ label: __('Video'), value: 'Video' },
		{ label: __('Image'), value: 'Image' },
		{ label: __('Document'), value: 'Document' },
		{ label: __('Audio'), value: 'Audio' },
		{ label: __('Assignment Kit'), value: 'Assignment Kit' },
		{ label: __('Text'), value: 'Text' },
		{ label: __('URL'), value: 'URL' },
	]
})
</script>
