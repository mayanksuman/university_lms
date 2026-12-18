<template>
	<LoadError
		v-if="loadError"
		:error="loadError"
		:compact="embedded"
		@retry="assignment.reload()"
	/>
	<div v-else-if="assignment.data" ref="root" :class="rootClass">
		<div v-if="showTitle" class="mb-4 text-lg-semibold text-ink-gray-9">
			<div v-if="currentSubmission === 'new'">
				{{ __('Submission by {0}').format(user.data?.full_name ?? '') }}
			</div>
			<div v-else>
				{{ __('Submission by {0}').format(submissionDoc?.member_name ?? '') }}
			</div>
		</div>
		<AssessmentCard>
			<AssessmentCardHeader
				icon="lucide-notebook-pen"
				:title="__('Assignment')"
				:subtitle="assignment.data.title"
			>
				<!-- A grader saves at the foot of the grading column instead. -->
				<ShortcutTooltip
					v-if="canModifyAssignment && !canGradeSubmission && !scheduleBlocked && assignment.data.type != 'Assignment Kit' && !assignment.data.group_work"
					:label="saveLabel"
					combo="Mod+S"
				>
					<Button
						variant="solid"
						size="sm"
						:loading="isSubmitting"
						:disabled="scheduleBlocked && !canGradeSubmission"
						@click="submitAssignment()"
					>
						{{ saveLabel }}
					</Button>
				</ShortcutTooltip>
			</AssessmentCardHeader>

			<div
				class="grid grid-cols-1 @2xl:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]"
				:class="{
					'@2xl:!grid-cols-[minmax(0,1fr)_minmax(0,var(--grading-w))]': archiveReview && gradingOpen,
					'@2xl:!grid-cols-1': archiveReview && !gradingOpen,
				}"
				:style="archiveReview ? { '--grading-w': `${gradingWidth * 100}vw` } : undefined"
			>
				<ArchiveReview
					v-if="groupArchive"
					:key="groupArchive.work_submission!"
					:submission="groupArchive.work_submission!"
					:assignment="assignment.data"
					:resource="{ doc: { evaluator_annotations: groupArchive.evaluator_annotations } }"
					:can-grade="false"
					:hide-annotations="!groupArchive.result"
					v-model:grading-open="gradingOpen"
				/>
				<ArchiveReview
					v-else-if="archiveReview"
					:submission="currentSubmission"
					:assignment="assignment.data"
					:resource="submissionResource"
					:can-grade="canGradeSubmission && !gradingLock.locked"
					:hide-annotations="resultHeld"
					v-model:grading-open="gradingOpen"
				/>
				<div
					v-else
					class="min-w-0 space-y-2 border-b border-outline-gray-1 p-3.5 md:border-b-0 md:border-e"
				>
					<div class="text-sm text-ink-gray-6">{{ __('Brief') }}</div>
					<div
						v-safe-html:rich="assignment.data.question"
						class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal"
					></div>
					<AssignmentReferenceFiles
						v-if="assignment.data.type != 'Assignment Kit'"
						:modelValue="assignment.data.reference_files"
					/>
					<RubricPreview :assignment="assignment.data" />
				</div>

				<div
					v-show="!archiveReview || gradingOpen"
					data-testid="submission-column"
					class="relative flex min-w-0 flex-col"
				>
					<PaneResizer
						v-if="archiveReview"
						v-model="gradingWidth"
						grows="left"
						:label="__('Resize grading')"
					/>
					<div
						class="flex h-11 shrink-0 items-center justify-between gap-x-2 border-b border-outline-gray-1 bg-surface-gray-1 px-3.5"
					>
						<span class="text-sm text-ink-gray-7">{{ __('Submission') }}</span>
						<Badge v-if="isDirty" theme="amber" size="sm">
							{{ __('Not Saved') }}
						</Badge>
						<Badge
							v-else-if="submissionDoc?.status && !resultHeld"
							:theme="statusTheme"
							size="sm"
						>
							{{ __(submissionDoc?.status) }}
						</Badge>
					</div>

					<!-- fork: group work, its captain submits (lms/lms/group_work.py) -->
					<GroupWork
						v-if="assignment.data.group_work && !canGradeSubmission"
						:assignment-i-d="assignmentID"
						:assignment="assignment.data"
						@work="(data: GroupWorkData) => (groupWork = data)"
					/>
					<div v-else class="space-y-3 p-3.5">
						<Alert
							v-if="scheduleBlocked && !kitClosed"
							theme="amber"
							:title="scheduleMessage"
						/>
						<AssignmentKitPanel
							v-if="assignment.data.type == 'Assignment Kit' && !canGradeSubmission"
							:assignment="assignmentID"
							:closed="kitClosed"
							:schedule="assignment.data"
							:submission="currentSubmission"
							:results-held="resultHeld"
						/>
						<template v-if="showUploader()">
							<template v-if="attachment && !filesClosed">
								<div
									data-testid="assignment-attachment"
									class="flex h-9 items-center gap-x-2 rounded-4 border border-outline-gray-2 px-2.5"
								>
									<span
										class="lucide-file-text size-4 shrink-0 text-ink-gray-6"
									/>
									<a
										:href="safeUrl(attachment)"
										v-external
										class="min-w-0 flex-1 truncate text-base text-ink-gray-8 !no-underline"
									>
										{{ attachment.split('/').pop() }}
									</a>
									<Button
										v-if="canModifyAssignment"
										variant="ghost"
										size="sm"
										:aria-label="__('Remove submission')"
										@click="removeSubmission()"
									>
										<template #icon>
											<span class="lucide-x size-4" />
										</template>
									</Button>
								</div>
								<!-- An evaluator listens here instead of downloading the file. -->
								<AudioBlock
									v-if="assignment.data.type == 'Audio'"
									:key="attachment"
									data-testid="assignment-audio"
									:file="attachment"
								/>
							</template>
							<p
								v-else-if="attachment"
								data-testid="submission-closed"
								class="text-p-sm text-ink-gray-6"
							>
								{{ __('Your batch has ended, so your submitted file is no longer available.') }}
							</p>
							<!-- Under a saved file too: a new upload replaces it on Resubmit. -->
							<AssignmentUploadPrompt
								v-if="canModifyAssignment && !(attachment && filesClosed)"
								:type="assignment.data.type"
							>
								<ChunkedFileUploader
									:fileTypes="getType()"
									:private="true"
									:validateFile="
										(file) =>
											validateFile(
												file,
												false,
												assignment.data?.type === 'Video'
													? 'assignment-video'
													: (assignment.data?.type ?? '').toLowerCase()
											)
									"
									@success="(file) => saveSubmission(file)"
								>
									<template
										#default="{ uploading, progress, openFileSelector, error }"
									>
										<Button
											variant="outline"
											size="sm"
											:loading="uploading"
											@click="openFileSelector"
										>
											{{
												uploading
													? __('Uploading {0}%').format(progress)
													: attachment
														? __('Upload a new file')
														: __('Upload File')
											}}
										</Button>
										<ErrorMessage :message="error ?? undefined" class="mt-2" />
									</template>
								</ChunkedFileUploader>
							</AssignmentUploadPrompt>
						</template>
						<div
							v-else-if="
								assignment.data.type == 'URL' && (!scheduleBlocked || answer)
							"
						>
							<FormControl
								v-model="answer"
								type="text"
								placeholder="https://"
								:label="__('Enter a URL')"
								:disabled="!canModifyAssignment"
							/>
						</div>
						<div v-else-if="(!scheduleBlocked || answer) && assignment.data.type != 'Assignment Kit'">
							<InputLabel
								:id="answerLabelId"
								:label="__('Write your answer here')"
								class="mb-1.5"
							/>
							<RichTextEditor
								:ariaLabelledby="answerLabelId"
								:content="answer"
								@change="(val) => (answer = val)"
								:editable="canModifyAssignment"
								:fixedMenu="true"
								:uploadArgs="{
									private: true,
								}"
								minHeight="7rem"
							/>
						</div>
						<AssignmentPdfReview
							v-if="
								showUploader() &&
								attachment &&
								assignment.data.type == 'PDF' &&
								!filesClosed
							"
							:key="attachment"
							:file="attachment"
							:resource="submissionResource"
							:can-grade="canGradeSubmission && !gradingLock.locked"
							:hide-annotations="resultHeld"
						/>

						<div
							v-if="
								currentSubmission != 'new' &&
								!graded &&
								submissionDoc?.owner == user.data?.name
							"
							class="flex items-start gap-x-2"
						>
							<span
								class="lucide-circle-help mt-0.5 size-3.5 shrink-0 text-ink-gray-5"
							/>
							<p class="text-p-sm text-ink-gray-6">
								{{ __("You've successfully submitted the assignment.") }}
								{{
									__(
										"Once the moderator grades your submission, you'll find the details here."
									)
								}}
								{{
									__('Feel free to make edits to your submission if needed.')
								}}
							</p>
						</div>
						<ResultHeldNotice
							v-if="resultHeld && graded"
						/>
						<SubmissionMarks
							v-if="user.data?.name == submissionDoc?.owner && !resultHeld"
							:submission="submissionDoc"
						/>
						<GradedRubric
							v-if="user.data?.name == submissionDoc?.owner && !resultHeld"
							:submission="submissionDoc"
						/>

						<div
							v-if="
								user.data?.name == submissionDoc?.owner &&
								submissionDoc?.comments &&
								!resultHeld
							"
							class="space-y-2 rounded-6 border border-outline-gray-2 bg-surface-gray-1 p-3"
						>
							<div class="text-sm text-ink-gray-6">
								{{ __('Comments by Evaluator') }}
							</div>
							<div
								class="text-p-base text-ink-gray-9"
								v-safe-html:rich="submissionDoc.comments"
							></div>
						</div>

						<GroupGrading
							v-if="canGradeSubmission && assignment.data.group_work"
							:assignment-i-d="assignmentID"
							:submission="currentSubmission"
							:assignment="assignment.data"
							:lock="gradingLock"
						/>
						<div v-else-if="canGradeSubmission" class="space-y-4 pt-2">
							<div class="text-sm-semibold text-ink-gray-9">
								{{ __('Grading') }}
							</div>
							<AssignedEvaluatorLabel
								:name="gradingLock.assignedEvaluatorName"
							/>
							<GradingLockNotice
								:graderName="gradingLock.graderName"
								:opensOn="gradingLock.opensOn"
							/>
							<AssignmentKitReviewNotes
								v-if="assignment.data?.type == 'Assignment Kit' && currentSubmission != 'new'"
								:submission="currentSubmission"
								:modified="submissionDoc?.modified"
							/>
							<FormControl
								v-if="submissionDoc && !(Number(assignment.data?.max_marks) > 0)"
								v-model="submissionDoc.status"
								:disabled="gradingLock.locked || !!gradingLock.opensOn"
								:label="__('Grade')"
								type="select"
								:options="submissionStatusOptions"
							/>
							<AssignmentObtainedMarks
								v-if="submissionDoc"
								:submission="submissionDoc"
								:assignment="assignment.data"
								:resource="submissionResource"
								:locked="gradingLock.locked || !!gradingLock.opensOn"
								:comments="comments"
								@graded="isDirty = false"
							/>
							<RubricGrading
								v-if="submissionDoc"
								:assignment="assignment.data"
								:submission="submissionDoc"
								:resource="submissionResource"
								:locked="gradingLock.locked"
								:opensOn="gradingLock.opensOn"
								:comments="comments"
								@graded="isDirty = false"
							/>
							<div>
								<InputLabel
									:id="commentsLabelId"
									:label="__('Comments')"
									class="mb-1.5"
								/>
								<RichTextEditor
									:ariaLabelledby="commentsLabelId"
									:content="comments"
									@change="
										(val) => {
											comments = val
											isDirty = true
										}
									"
									:editable="!gradingLock.locked"
									:fixedMenu="true"
									:uploadArgs="{
										private: true,
									}"
									minHeight="7rem"
								/>
							</div>
							<div
								data-testid="grading-actions"
								class="sticky bottom-0 flex items-center gap-2 border-t border-outline-gray-1 bg-surface-base py-3"
							>
								<ShortcutTooltip :label="saveLabel" combo="Mod+S">
									<Button
										variant="solid"
										:loading="isSubmitting"
										@click="submitAssignment()"
									>
										{{ saveLabel }}
									</Button>
								</ShortcutTooltip>
								<NextUngradedButton
									class="ms-auto"
									:assignment-i-d="assignmentID"
									:submission="currentSubmission"
									:dirty="isDirty"
								/>
							</div>
						</div>
					</div>
				</div>
			</div>
		</AssessmentCard>
	</div>
	<AssessmentCard
		v-else-if="assignment.loading"
		aria-busy="true"
		data-testid="assignment-skeleton"
	>
		<AssessmentCardHeader icon="lucide-notebook-pen" :title="__('Assignment')">
			<Skeleton class="h-7 w-16 rounded-4" />
		</AssessmentCardHeader>
		<div
			class="grid grid-cols-1 @2xl:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]"
		>
			<div
				class="space-y-2.5 border-b border-outline-gray-1 p-3.5 md:border-b-0 md:border-e"
			>
				<Skeleton class="h-4 w-12 rounded-4" />
				<Skeleton class="h-4 w-full rounded-4" />
				<Skeleton class="h-4 w-11/12 rounded-4" />
				<Skeleton class="h-4 w-4/5 rounded-4" />
				<Skeleton class="h-4 w-2/3 rounded-4" />
			</div>
			<div class="flex flex-col">
				<div
					class="flex h-11 items-center border-b border-outline-gray-1 bg-surface-gray-1 px-3.5"
				>
					<Skeleton class="h-4 w-20 rounded-4" />
				</div>
				<div class="p-3.5">
					<Skeleton class="h-32 w-full rounded-6" />
				</div>
			</div>
		</div>
	</AssessmentCard>
</template>
<script setup lang="ts">
import {
	Alert,
	Badge,
	Button,
	call,
	createResource,
	createDocumentResource,
	ErrorMessage,
	FormControl,
	Skeleton,
	toast,
} from 'frappe-ui'
import ChunkedFileUploader from '@/components/Controls/ChunkedFileUploader.vue'
import type { FrappeResourceError } from 'frappe-ui'
import { InputLabel } from 'frappe-ui/experimental'
import { computed, inject, ref, shallowRef, useId, watch } from 'vue'
import AssessmentCard from '@/components/Assessment/AssessmentCard.vue'
import AssessmentCardHeader from '@/components/Assessment/AssessmentCardHeader.vue'
import AssignmentUploadPrompt from '@/components/Assessment/AssignmentUploadPrompt.vue'
import AssignmentPdfReview from '@/components/AssignmentPdfReview.vue'
import ArchiveReview from '@/components/ArchiveReview.vue'
import type { GroupWorkData } from '@/components/GroupWork.vue'
import { defineAsyncComponent } from 'vue'
// Assignment Kit (ASSIGNMENT_KIT_SPEC.md): loaded only for that type.
const AssignmentKitPanel = defineAsyncComponent(() =>
	import('@/components/AssignmentKitPanel.vue').then((m) => m.default)
)
const AssignmentKitReviewNotes = defineAsyncComponent(() =>
	import('@/components/AssignmentKitReviewNotes.vue').then((m) => m.default)
)
const GroupWork = defineAsyncComponent(() => import('@/components/GroupWork.vue'))
const GroupGrading = defineAsyncComponent(() => import('@/components/GroupGrading.vue'))
const AssignmentReferenceFiles = defineAsyncComponent(() =>
	import('@/components/AssignmentReferenceFiles.vue').then((m) => m.default)
)
import NextUngradedButton from '@/components/NextUngradedButton.vue'
import PaneResizer from '@/components/PaneResizer.vue'
import { useStorage } from '@vueuse/core'
import { useSubmissionFilesClosed } from '@/composables/useSubmissionFilesClosed'
import { submissionBatch } from '@/composables/useSubmissionBatch'
import AssignedEvaluatorLabel from '@/components/AssignedEvaluatorLabel.vue'
import GradingLockNotice from '@/components/GradingLockNotice.vue'
import { useGradingLock } from '@/composables/useGradingLock'
import AssignmentObtainedMarks from '@/components/AssignmentObtainedMarks.vue'
import GradedRubric from '@/components/GradedRubric.vue'
import RubricGrading from '@/components/RubricGrading.vue'
import RubricPreview from '@/components/RubricPreview.vue'
import { confirmStatusClear } from '@/utils/rubric'
import SubmissionMarks from '@/components/SubmissionMarks.vue'
import ResultHeldNotice from '@/components/ResultHeldNotice.vue'
import { useResultHold } from '@/composables/useResultHold'
import ShortcutTooltip from '@/components/ShortcutTooltip.vue'
import LoadError from '@/components/LoadError.vue'
import { firstLoadError } from '@/utils/loadError'
import {
	sameBlock,
	saveShortcut,
	useKeyboardShortcuts,
} from '@/composables/useKeyboardShortcuts'
import router from '@/router'
import { assignmentVideoExtensions, validateFile } from '@/utils'
import RichTextEditor from '@/components/RichTextEditor.vue'
import { safeUrl } from '@/utils/safeUrl'
import { audioUploadExtensions } from '@/utils/audio'
import AudioBlock from '@/components/AudioBlock.vue'
import { useAssessmentSchedule } from '@/composables/useAssessmentSchedule'
import type { ScheduledAssessment } from '@/composables/useAssessmentSchedule'
import { markLessonProgress } from '@/utils/markLessonProgress'
import type { SessionUser } from '@/types'

type SubmissionStatus = 'Not Graded' | 'Pass' | 'Fail'

interface AssignmentDetails extends ScheduledAssessment {
	title: string
	question: string
	type: 'Document' | 'PDF' | 'URL' | 'Image' | 'Text' | 'Audio' | 'Video' | 'Assignment Kit'
	max_marks?: number | null
	passing_percentage?: number | null
	reference_files?: string | null
	group_work?: number
	max_group_marks?: number | null
}

interface SubmissionDoc {
	name: string
	owner: string
	member?: string
	member_name?: string
	status: SubmissionStatus
	answer?: string | null
	assignment_attachment?: string | null
	comments?: string | null
}

interface NewSubmission {
	doctype: 'LMS Assignment Submission'
	assignment: string
	member?: string
	answer?: string | null
	assignment_attachment?: string | null
}

const answer = ref<string | null>(null)
const attachment = ref<string | null>(null)
const comments = ref<string | null>(null)
const answerLabelId = useId()
const commentsLabelId = useId()
const user = inject<SessionUser>('$user')!
const isDirty = ref(false)

const props = withDefaults(
	defineProps<{
		assignmentID: string
		submissionName?: string
		showTitle?: boolean
		// Mounted inline in a lesson: no navigation, no grading, natural height.
		embedded?: boolean
	}>(),
	{
		submissionName: 'new',
		showTitle: true,
		embedded: false,
	}
)

// Starts as the prop and becomes the real name after the first save, so the
// next save updates it instead of inserting a duplicate (there is no route
// push to remount the card inline).
const currentSubmission = ref<string>(props.submissionName)
const root = ref<HTMLElement | null>(null)

const rootClass = computed<string>(() => {
	if (props.embedded) return ''
	return props.showTitle
		? 'h-full overflow-y-auto p-5'
		: 'h-full overflow-y-auto'
})

useKeyboardShortcuts({
	ignoreTyping: false,
	shortcuts: [
		{ ...saveShortcut(() => submitAssignment()), guard: sameBlock(root) },
	],
})

const assignment = createResource<AssignmentDetails>({
	url: 'lms.lms.utils.get_assignment',
	params: {
		name: props.assignmentID,
		// A grader gets the window of the learner whose submission this is.
		submission: props.submissionName,
		batch: submissionBatch(), // fork: that batch's window
	},
	auto: true,
	onSuccess() {
		if (currentSubmission.value != 'new') {
			submissionResource.value?.reload()
		}
	},
})

const submissionFor = (name: string) =>
	createDocumentResource<SubmissionDoc>({
		doctype: 'LMS Assignment Submission',
		name,
		auto: false,
	})

// frappe-ui caches document resources per name, so every card holding 'new'
// would share one. A resource exists only for a real name.
const submissionResource = shallowRef(
	props.submissionName === 'new' ? null : submissionFor(props.submissionName)
)
const submissionDoc = computed(() => submissionResource.value?.doc ?? null)
// 'Awaiting results': graded, and the server keeps the grade back (lms/lms/result_release.py).
const graded = computed(() =>
	['Pass', 'Fail', 'Awaiting results'].includes(submissionDoc.value?.status ?? '')
)
// A learner's marks wait for their batch to be graded (composables/useResultHold).
const { held: resultHeld } = useResultHold({
	type: 'LMS Assignment',
	name: () => props.assignmentID,
	// member, not owner: staff can create a submission on a learner's behalf.
	member: () => submissionDoc.value?.member ?? submissionDoc.value?.owner,
	viewer: () => user.data,
	when: () => graded.value,
})

const loadError = computed(
	() => firstLoadError(assignment) ?? firstLoadError(submissionResource.value)
)

// Not deep: the grade select edits the doc in place, and a deep watch would
// copy the saved comments over unsaved ones. Each load or save swaps the doc.
watch(submissionDoc, (doc) => {
	if (!doc) return
	if (doc.answer) answer.value = doc.answer
	if (doc.assignment_attachment) attachment.value = doc.assignment_attachment
	if (doc.comments) comments.value = doc.comments
})

const isSubmitting = ref(false)

const submitAssignment = () => {
	if (isSubmitting.value) return
	if (scheduleBlocked.value && !canGradeSubmission.value) {
		toast.error(scheduleMessage.value)
		return
	}
	isSubmitting.value = true

	if (currentSubmission.value != 'new') {
		updateSubmission()
	} else {
		addNewSubmission()
	}
}

const prepareSubmissionDoc = (): NewSubmission => {
	const doc: NewSubmission = {
		doctype: 'LMS Assignment Submission',
		assignment: props.assignmentID,
		member: user.data?.name,
	}
	if (!showUploader()) {
		doc.answer = answer.value
	} else {
		doc.assignment_attachment = attachment.value
	}
	return doc
}

const addNewSubmission = () => {
	const doc = prepareSubmissionDoc()
	if (!doc.assignment_attachment && !doc.answer) {
		toast.error(
			__('Please provide an answer or upload a file before submitting.')
		)
		isSubmitting.value = false
		return
	}
	call<{ name: string }>('frappe.client.insert', {
		doc: doc,
		batch: submissionBatch(), // fork
	})
		.then((data) => {
			toast.success(__('Assignment submitted successfully'))
			currentSubmission.value = data.name
			if (!props.embedded) {
				router.push({
					name: 'AssignmentSubmission',
					params: {
						assignmentID: props.assignmentID,
						submissionName: data.name,
					},
					query: {
						fromLesson: router.currentRoute.value.query.fromLesson,
						batch: submissionBatch(), // fork
					},
				})
			}
			markLessonProgress()
			isDirty.value = false
			submissionResource.value = submissionFor(data.name)
			submissionResource.value.reload()
		})
		.catch((err: FrappeResourceError) => {
			toast.error(err.messages?.[0] || err.message)
			console.error(err)
		})
		.finally(() => {
			isSubmitting.value = false
		})
}

const updateSubmission = () => {
	if (!confirmStatusClear(submissionResource.value, assignment.data)) return void (isSubmitting.value = false)
	// The server records who graded (lms/lms/grading_lock.py); no evaluator is sent.
	submissionResource.value?.setValue.submit(
		{
			...submissionDoc.value,
			comments: comments.value,
			answer: answer.value,
			assignment_attachment: attachment.value,
		},
		{
			onSuccess() {
				isDirty.value = false
				isSubmitting.value = false
				toast.success(__('Changes saved successfully'))
			},
			onError(err: FrappeResourceError) {
				isSubmitting.value = false
				toast.error(err.messages?.[0] || err.message)
				console.error(err)
			},
		}
	)
}

const saveSubmission = (file: { file_url: string }): void => {
	isDirty.value = true
	attachment.value = file.file_url
}

const getType = (): string[] | undefined => {
	const type = assignment.data?.type
	if (type == 'Image') {
		return ['.png', '.jpg', '.jpeg', 'image/png', 'image/jpeg']
	} else if (type == 'Document') {
		return [
			'.doc',
			'.docx',
			'.xml',
			'application/msword',
			'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
			'.odt',
			'application/vnd.oasis.opendocument.text',
		]
	} else if (type == 'PDF') {
		return ['.pdf']
	} else if (type == 'Audio') {
		return audioUploadExtensions.map((extension) => `.${extension}`)
	} else if (type == 'Video') {
		return assignmentVideoExtensions.map((extension) => `.${extension}`)
	}
}

const removeSubmission = (): void => {
	isDirty.value = true
	attachment.value = null
}

// Grading lives on the standalone submission page only. Inside a lesson an
// instructor viewing their own submission would otherwise grade themselves.
// Matches enforce_grading_permission: a Course Creator alone may not grade.
const canGradeSubmission = computed(() => {
	return (
		!props.embedded &&
		Boolean(
			user.data?.is_moderator ||
				user.data?.is_evaluator ||
				user.data?.is_system_manager
		) &&
		currentSubmission.value != 'new'
	)
})

const gradingLock = useGradingLock(
	() => submissionDoc.value,
	() => canGradeSubmission.value
)

const canModifyAssignment = computed(() => {
	if (scheduleBlocked.value) {
		return false
	}
	if (currentSubmission.value == 'new') {
		return true
	} else if (
		submissionDoc.value?.owner == user.data?.name &&
		submissionDoc.value?.status == 'Not Graded'
	) {
		return true
	}
	return false
})

const { scheduleBlocked, scheduleBlockReason, scheduleMessage } = useAssessmentSchedule(
	() => assignment.data,
	{
		opens: {
			today: __('This assignment opens today at {0}.'),
			tomorrow: __('This assignment opens tomorrow at {0}.'),
			later: __('This assignment opens on {0} at {1}.'),
		},
		ended: __('This assignment closed on {0} at {1}.'),
	}
)

// A learner hands work in again with Resubmit; a grader saves the grade.
const saveLabel = computed(() =>
	currentSubmission.value == 'new'
		? __('Submit')
		: canGradeSubmission.value
			? __('Save')
			: __('Resubmit')
)

const submissionStatusOptions = computed(() => {
	return [
		{ label: __('Not Graded'), value: 'Not Graded' },
		{ label: __('Pass'), value: 'Pass' },
		{ label: __('Fail'), value: 'Fail' },
	]
})

const statusTheme = computed(() => {
	if (!submissionDoc.value) {
		return 'amber'
	} else if (submissionDoc.value.status == 'Pass') {
		return 'green'
	} else if (submissionDoc.value.status == 'Not Graded') {
		return 'blue'
	} else {
		return 'red'
	}
})

// A learner's own file closes when their batch ends; staff always see it.
const filesClosed = useSubmissionFilesClosed(() => currentSubmission.value)

// ArchiveReview's toolbar folds the grading column away, for room to read.
const gradingOpen = ref(true)
// Its width as a fraction of the screen (PaneResizer), kept across submissions.
const gradingWidth = useStorage('lms-archive-grading-width', 0.16)

// fork: a group member's kit work is on the group's submission, not their own: it
// gets the same review, read-only. GroupWork fetches it and reports it here.
const groupWork = ref<GroupWorkData | null>(null)
const groupArchive = computed(() => {
	const work = groupWork.value
	return assignment.data?.type === 'Assignment Kit' &&
		!props.embedded &&
		work?.attachment &&
		work.work_submission &&
		work.work_submission !== currentSubmission.value
		? work
		: null
})

// A saved Assignment Kit submission is reviewed file by file (ArchiveReview), outside a lesson.
const archiveReview = computed(
	() =>
		!!groupArchive.value ||
		(assignment.data?.type === 'Assignment Kit' &&
			!!submissionDoc.value?.assignment_attachment &&
			!props.embedded)
)

// fork: a closed Assignment Kit says so in its own panel (AssignmentKitPanel).
const kitClosed = computed(
	() =>
		assignment.data?.type === 'Assignment Kit' &&
		!canGradeSubmission.value &&
		scheduleBlockReason.value === 'ended'
)

const showUploader = (): boolean => {
	return ['PDF', 'Image', 'Document', 'Audio', 'Video'].includes(
		assignment.data?.type ?? ''
	)
}
</script>
