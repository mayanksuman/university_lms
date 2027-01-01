<template>
	<section
		v-if="doc"
		class="space-y-4 border-t pt-6"
		data-testid="assignment-kit-settings"
		:aria-labelledby="headingId"
	>
		<div class="flex flex-wrap items-center justify-between gap-2">
			<h2 :id="headingId" class="text-lg font-semibold text-ink-gray-9">
				{{ __('Assignment Kit') }}
			</h2>
			<div class="flex gap-2">
				<Button
					v-if="doc.kit"
					size="sm"
					:href="kitUrl(assignmentID)"
					:label="__('Download kit')"
				/>
				<Button
					v-if="!disabled"
					size="sm"
					variant="solid"
					:loading="running === 'save'"
					@click="saveKit"
				>
					{{ __('Save kit') }}
				</Button>
			</div>
		</div>
		<p class="text-p-sm text-ink-gray-6">
			{{
				__(
					'Students download the kit and submit by running submit.py; a submission deadline (Schedule End) is required. The kit is rebuilt when you save.'
				)
			}}
		</p>

		<fieldset :disabled="disabled" class="m-0 space-y-4 border-0 p-0">
			<div class="space-y-1.5">
				<div class="text-sm text-ink-gray-7">
					{{ __('Base kit (.zip, .zst or .tar.gz)') }}
				</div>
				<ChunkedFileUploader
					:fileTypes="archiveTypes"
					:upload="(file: File) => sendArchive('upload_base_kit', file)"
					@success="onBaseKit"
				>
					<template #default="{ uploading, openFileSelector, error }">
						<Button size="sm" :loading="uploading" @click="openFileSelector">
							{{
								uploading
									? __('Uploading…')
									: form.kit_source
									? __('Replace the base kit')
									: __('Upload the base kit')
							}}
						</Button>
						<ErrorMessage :message="error ?? undefined" class="mt-2" />
					</template>
				</ChunkedFileUploader>
			</div>

			<div
				v-if="contents.files.length"
				class="space-y-1.5"
				data-testid="kit-contents"
			>
				<div class="text-sm text-ink-gray-7">
					{{
						__('What students will get ({0} files)').format(
							contents.files.length
						)
					}}
				</div>
				<Alert
					v-if="contents.answer_like.length"
					theme="amber"
					:title="
						__('These names look like answers: {0}').format(
							contents.answer_like.join(', ')
						)
					"
				/>
				<ul
					class="max-h-48 overflow-y-auto rounded-4 border border-outline-gray-2 p-2 text-p-sm text-ink-gray-7"
				>
					<li
						v-for="file in contents.files"
						:key="file.path"
						class="flex justify-between gap-2"
					>
						<span class="truncate">{{ file.path }}</span>
						<span class="shrink-0 text-ink-gray-6">{{
							formatSize(file.size)
						}}</span>
					</li>
				</ul>
			</div>

			<FormControl
				v-if="contents.choices.length"
				v-model="form.kit_instruction_file"
				type="select"
				:options="contents.choices"
				:label="__('Instruction file')"
			/>

			<div v-if="form.kit_instruction_file" class="space-y-1.5">
				<div class="text-sm text-ink-gray-7">{{ __('Submission files') }}</div>
				<p class="text-p-xs text-ink-gray-6">
					{{
						__(
							'A folder ends with /. Tick "expected to match" for files every correct solution reproduces; the Same files report shows them apart.'
						)
					}}
				</p>
				<div
					v-for="locked in lockedPaths"
					:key="locked"
					class="flex h-8 items-center gap-2 text-sm text-ink-gray-6"
				>
					<span
						class="lucide-lock size-3.5"
						:aria-label="__('Always submitted')"
					/>
					{{ locked }}
				</div>
				<div
					v-for="(row, index) in form.paths"
					:key="index"
					class="flex items-center gap-2"
				>
					<FormControl
						v-model="row.path"
						class="flex-1"
						:placeholder="__('output/results.csv')"
						:aria-label="__('Submission path')"
					/>
					<FormControl
						v-model="row.expected_to_match"
						type="checkbox"
						:label="__('Expected to match')"
					/>
					<FormControl
						v-if="testsRun"
						v-model="row.generated"
						type="checkbox"
						:label="__('Made by the notebook')"
					/>
					<Button
						variant="ghost"
						size="sm"
						:aria-label="__('Remove path')"
						@click="form.paths.splice(index, 1)"
					>
						<template #icon><span class="lucide-x size-4" /></template>
					</Button>
				</div>
				<Button
					size="sm"
					@click="
						form.paths.push({
							path: '',
							expected_to_match: false,
							generated: false,
						})
					"
				>
					{{ __('Add a path') }}
				</Button>
			</div>

			<FormControl
				v-model="form.grading_method"
				type="select"
				:options="[
					{ label: __('Manual'), value: 'Manual' },
					{ label: __('Automatic'), value: 'Automatic' },
					{ label: __('Manual + Automatic'), value: 'Manual + Automatic' },
				]"
				:label="__('Grading method')"
			/>

			<template v-if="testsRun">
				<p class="text-p-sm text-ink-gray-6">
					{{
						__(
							"Tests run 2 hours after each learner's deadline, with no network: any data the notebook needs must be in the kit's data/. Automatic grading needs Max Marks above 0. With Manual + Automatic, the tests give the automatic part and graders the rest of Max Marks, by marks or with a rubric that adds up to it; a submission is graded once both parts are done, in either order. The tests' image is set up from the base kit's environment.yml (python version included) when the tests are first due, and removed when the batches are over. Paths marked Made by the notebook are made again by running the learner's notebook, each file up to 25 MB; the tests see the learner's own copy of every other path."
						)
					}}
				</p>
				<div class="space-y-1.5">
					<div class="text-sm text-ink-gray-7">
						{{ __('Test kit: one tests/ folder') }}
					</div>
					<ChunkedFileUploader
						:fileTypes="archiveTypes"
						:upload="(file: File) => sendArchive('upload_test_kit', file)"
						@success="
							(file: { file_url: string }) => (form.test_kit = file.file_url)
						"
					>
						<template #default="{ uploading, openFileSelector, error }">
							<Button size="sm" :loading="uploading" @click="openFileSelector">
								{{
									uploading
										? __('Uploading…')
										: form.test_kit
										? __('Replace the test kit')
										: __('Upload the test kit')
								}}
							</Button>
							<ErrorMessage :message="error ?? undefined" class="mt-2" />
						</template>
					</ChunkedFileUploader>
				</div>
				<div class="grid grid-cols-2 gap-3">
					<FormControl
						v-if="form.grading_method == 'Manual + Automatic'"
						v-model="form.test_marks"
						type="number"
						class="col-span-2"
						:label="__('Automatic part marks')"
						:description="__('Of Max Marks; graders give the rest.')"
					/>
					<FormControl
						v-model="form.test_timeout"
						type="number"
						step="0.1"
						:label="__('Time limit, minutes')"
					/>
					<FormControl
						v-model="form.test_memory"
						type="number"
						:label="__('Memory, GB')"
					/>
					<FormControl
						v-model="form.test_cpus"
						type="number"
						:label="__('CPUs')"
					/>
					<FormControl
						v-model="form.test_gpu"
						type="checkbox"
						:label="__('GPU')"
					/>
				</div>
				<div v-if="doc.test_image_status" class="space-y-1">
					<div class="text-sm text-ink-gray-7">
						{{ __('Test image: {0}').format(__(doc.test_image_status)) }}
					</div>
					<pre
						v-if="doc.test_image_log"
						class="max-h-40 overflow-auto whitespace-pre-wrap text-p-xs text-ink-gray-6"
						>{{ doc.test_image_log }}</pre
					>
				</div>
				<Button size="sm" :loading="running === 'rerun'" @click="rerunAll">
					{{ __('Re-run for all') }}
				</Button>
			</template>
		</fieldset>

		<div class="space-y-2" data-testid="kit-same-files">
			<Button size="sm" :loading="running === 'same'" @click="findSameFiles">
				{{ __('Same files') }}
			</Button>
			<template v-if="sameFiles">
				<p v-if="!sameFiles.matches.length" class="text-p-sm text-ink-gray-6">
					{{ __('No file was submitted the same by two learners.') }}
				</p>
				<SameFilesList :matches="sameFiles.matches" />
				<template v-if="sameFiles.expected.length">
					<div class="text-sm text-ink-gray-7">
						{{ __('Expected to match') }}
					</div>
					<SameFilesList :matches="sameFiles.expected" />
				</template>
			</template>
		</div>
	</section>
</template>

<script setup lang="ts">
// Fork: the Assignment Kit part of the assignment form: the base kit, instruction file,
// submission paths, grading method and test kit, saved together so the server rebuilds the
// kit; and the Same files report. Mounted by one tag in AssignmentForm.vue.
import { Alert, Button, ErrorMessage, FormControl, toast } from 'frappe-ui'
import { computed, h, reactive, ref, useId, watch } from 'vue'
import ChunkedFileUploader from '@/components/Controls/ChunkedFileUploader.vue'
import { useFrappe } from '@/data'
import type { FrappeError } from '@/data'
import { kitUrl } from '@/utils/assignmentKit'
import { resourceErrorMessage } from '@/utils/resource'

const props = defineProps<{ assignmentID: string; disabled?: boolean }>()
// What the tests give of max marks, for the form's rubric.
const testMarks = defineModel<number>('testMarks')

const KIT = 'lms.lms.assignment_kit'
const headingId = useId()
const archiveTypes = ['.zip', '.zst', '.gz']

interface KitPath {
	path: string
	expected_to_match: boolean
	generated: boolean // made by the notebook: Automatic grading makes it again
}
interface KitFile {
	path: string
	size: number
}

const form = reactive({
	kit_source: '',
	kit_instruction_file: '',
	paths: [] as KitPath[],
	grading_method: 'Manual',
	test_marks: 0,
	test_kit: '',
	test_timeout: 5,
	test_memory: 2,
	test_cpus: 1,
	test_gpu: false,
})
const contents = reactive({
	files: [] as KitFile[],
	choices: [] as string[],
	answer_like: [] as string[],
})

const doc = ref<Record<string, any> | null>(null)
const show = (data: Record<string, any>) => {
	doc.value = data
	Object.assign(form, {
		kit_source: data.kit_source || '',
		kit_instruction_file: data.kit_instruction_file || '',
		paths: JSON.parse(data.additional_submission_files || '[]'),
		grading_method: data.grading_method || 'Manual',
		test_marks: data.test_marks || 0,
		test_kit: data.test_kit || '',
		test_timeout: data.test_timeout || 5,
		test_memory: data.test_memory || 2,
		test_cpus: data.test_cpus || 1,
		test_gpu: Boolean(data.test_gpu),
	})
}

const { call } = useFrappe()
const reportError = (err: FrappeError) =>
	toast.error(resourceErrorMessage(err, __('Error')))

// Its own copy: refetching the form's would put back what the teacher hasn't saved there.
const load = async () => {
	const { message } = await call.get('frappe.client.get', {
		doctype: 'LMS Assignment',
		name: props.assignmentID,
	})
	show(message)
	if (!message.kit_source) return
	const kit = await call.get(`${KIT}.kit.get_kit_files`, {
		assignment: props.assignmentID,
	})
	Object.assign(contents, kit.message)
}
watch(
	() => props.assignmentID,
	() => load().catch(reportError),
	{ immediate: true }
)

// One request for the whole archive: the server hashes it as it arrives.
const sendArchive = async (method: string, file: File) => {
	const body = new FormData()
	body.append('assignment', props.assignmentID)
	body.append('file', file, file.name)
	const response = await fetch(`/api/method/${KIT}.kit.${method}`, {
		method: 'POST',
		headers: { 'X-Frappe-CSRF-Token': window.csrf_token || '' },
		body,
	})
	const answer = await response.json().catch(() => ({}))
	if (response.ok) return answer.message
	const messages = JSON.parse(answer._server_messages || '[]')
	throw new Error(
		messages.length
			? JSON.parse(messages[0]).message
			: __('Error Uploading File')
	)
}

const onBaseKit = (data: typeof contents & { file_url: string }) => {
	form.kit_source = data.file_url
	const { files, choices, answer_like } = data
	Object.assign(contents, { files, choices, answer_like })
	if (!choices.includes(form.kit_instruction_file)) {
		form.kit_instruction_file = choices.length == 1 ? choices[0] : ''
	}
}

// Automatic and Manual + Automatic run the tests.
const testsRun = computed(() =>
	['Automatic', 'Manual + Automatic'].includes(form.grading_method)
)
const lockedPaths = computed(() => {
	const file = form.kit_instruction_file
	return file ? [file, file.replace(/\.[^.]+$/, '') + '.pdf'] : []
})

watch(
	() =>
		form.grading_method === 'Manual + Automatic' ? Number(form.test_marks) : 0,
	(marks) => (testMarks.value = marks)
)

const running = ref<'save' | 'rerun' | 'same' | null>(null)
const run = async (
	action: 'save' | 'rerun' | 'same',
	method: string,
	params: Record<string, unknown>,
	done: (message: any) => void
) => {
	if (running.value) return
	running.value = action
	try {
		done((await call.post(method, params)).message)
	} catch (err) {
		reportError(err as FrappeError)
	} finally {
		running.value = null
	}
}

const saveKit = () =>
	run(
		'save',
		'frappe.client.set_value',
		{
			doctype: 'LMS Assignment',
			name: props.assignmentID,
			fieldname: {
				kit_source: form.kit_source || null,
				kit_instruction_file: form.kit_instruction_file || null,
				additional_submission_files: JSON.stringify(
					form.paths
						.map((row) => ({
							path: row.path.trim(),
							expected_to_match: Boolean(row.expected_to_match),
							generated: Boolean(row.generated),
						}))
						.filter((row) => row.path)
				),
				grading_method: form.grading_method,
				test_marks: form.test_marks,
				test_kit: form.test_kit || null,
				test_timeout: form.test_timeout,
				test_memory: form.test_memory,
				test_cpus: form.test_cpus,
				test_gpu: form.test_gpu ? 1 : 0,
			},
		},
		(saved) => {
			toast.success(__('The kit was saved and rebuilt.'))
			show(saved)
		}
	)

const rerunAll = () =>
	run(
		'rerun',
		`${KIT}.grading.rerun_tests`,
		{ assignment: props.assignmentID },
		(queued) =>
			toast.success(__('{0} submissions will be tested again.').format(queued))
	)

const sameFiles = ref<{ matches: Match[]; expected: Match[] } | null>(null)
const findSameFiles = () =>
	run(
		'same',
		`${KIT}.review.get_same_files`,
		{ assignment: props.assignmentID },
		(found) => (sameFiles.value = found)
	)

const formatSize = (bytes: number): string =>
	bytes < 1024
		? `${bytes} B`
		: bytes < 1048576
		? `${(bytes / 1024).toFixed(1)} KB`
		: `${(bytes / 1048576).toFixed(1)} MB`

interface Match {
	check: string
	files: { submission: string; member_name: string; path: string }[]
}

// One match per entry: who submitted the same file, and whether content or bytes matched.
const SameFilesList = (props: { matches: Match[] }) =>
	h(
		'ul',
		{ class: 'space-y-2' },
		props.matches.map((match) =>
			h(
				'li',
				{
					class:
						'rounded-4 border border-outline-gray-2 p-2 text-p-sm text-ink-gray-7',
				},
				[
					h(
						'div',
						{ class: 'text-ink-gray-6' },
						match.check == 'content' ? __('Same content') : __('Same bytes')
					),
					...match.files.map((file) =>
						h(
							'div',
							{ key: file.submission + file.path },
							`${file.member_name}: ${file.path}`
						)
					),
				]
			)
		)
	)
SameFilesList.props = ['matches']
</script>
