<template>
	<section
		v-if="doc.data"
		class="space-y-4 border-t pt-6"
		data-testid="assignment-kit-settings"
		:aria-labelledby="headingId"
	>
		<div class="flex flex-wrap items-center justify-between gap-2">
			<h2 :id="headingId" class="text-lg font-semibold text-ink-gray-9">
				{{ __('Assignment Kit') }}
			</h2>
			<div class="flex gap-2">
				<Button v-if="doc.data.kit" size="sm" @click="downloadKit">
					{{ __('Download kit') }}
				</Button>
				<Button
					v-if="!disabled"
					size="sm"
					variant="solid"
					:loading="save.loading"
					@click="saveKit"
				>
					{{ __('Save kit') }}
				</Button>
			</div>
		</div>
		<p class="text-p-sm text-ink-gray-6">
			{{
				__(
					'Students download the kit and submit by running submit.py; a submission deadline (Schedule End) is required. The kit is rebuilt when you save.',
				)
			}}
		</p>

		<fieldset :disabled="disabled" class="m-0 space-y-4 border-0 p-0">
			<div class="space-y-1.5">
				<div class="text-sm text-ink-gray-7">
					{{ __('Base kit (.zip, .zst or .tar.gz)') }}
				</div>
				<FileUploader
					:fileTypes="archiveTypes"
					:private="true"
					:uploadEndpoint="`/api/method/lms.lms.assignment_kit.kit.upload_base_kit?assignment=${encodeURIComponent(assignmentID)}`"
					@success="onBaseKit"
				>
					<template #default="{ uploading, progress, openFileSelector, error }">
						<Button size="sm" :loading="uploading" @click="openFileSelector">
							{{
								uploading
									? __('Uploading {0}%').format(progress)
									: form.kit_source
										? __('Replace the base kit')
										: __('Upload the base kit')
							}}
						</Button>
						<ErrorMessage :message="error ?? undefined" class="mt-2" />
					</template>
				</FileUploader>
			</div>

			<div
				v-if="contents.files.length"
				class="space-y-1.5"
				data-testid="kit-contents"
			>
				<div class="text-sm text-ink-gray-7">
					{{
						__('What students will get ({0} files)').format(
							contents.files.length,
						)
					}}
				</div>
				<Alert
					v-if="contents.answer_like.length"
					theme="amber"
					:title="
						__('These names look like answers: {0}').format(
							contents.answer_like.join(', '),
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
							'A folder ends with /. Tick "expected to match" for files every correct solution reproduces; the Same files report shows them apart.',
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
							"Tests run 2 hours after each learner's deadline, with no network: any data the notebook needs must be in the kit's data/. Automatic grading needs Max Marks above 0. With Manual + Automatic, the tests give the automatic part and graders the rest of Max Marks, by marks or with a rubric that adds up to it; a submission is graded once both parts are done, in either order. The tests' image is set up from the base kit's environment.yml (python version included) when the tests are first due, and removed when the batches are over. Paths marked Made by the notebook are made again by running the learner's notebook, each file up to 25 MB; the tests see the learner's own copy of every other path.",
						)
					}}
				</p>
				<div class="space-y-1.5">
					<div class="text-sm text-ink-gray-7">
						{{ __('Test kit: one tests/ folder') }}
					</div>
					<FileUploader
						:fileTypes="archiveTypes"
						:private="true"
						:uploadEndpoint="`/api/method/lms.lms.assignment_kit.kit.upload_test_kit?assignment=${encodeURIComponent(assignmentID)}`"
						@success="
							(file: { file_url: string }) => (form.test_kit = file.file_url)
						"
					>
						<template
							#default="{ uploading, progress, openFileSelector, error }"
						>
							<Button size="sm" :loading="uploading" @click="openFileSelector">
								{{
									uploading
										? __('Uploading {0}%').format(progress)
										: form.test_kit
											? __('Replace the test kit')
											: __('Upload the test kit')
								}}
							</Button>
							<ErrorMessage :message="error ?? undefined" class="mt-2" />
						</template>
					</FileUploader>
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
				<div v-if="doc.data.test_image_status" class="space-y-1">
					<div class="text-sm text-ink-gray-7">
						{{ __('Test image: {0}').format(__(doc.data.test_image_status)) }}
					</div>
					<pre
						v-if="doc.data.test_image_log"
						class="max-h-40 overflow-auto whitespace-pre-wrap text-p-xs text-ink-gray-6"
						>{{ doc.data.test_image_log }}</pre>
				</div>
				<Button
					size="sm"
					:loading="rerunAll.loading"
					@click="rerunAll.submit()"
				>
					{{ __('Re-run for all') }}
				</Button>
			</template>
		</fieldset>

		<div class="space-y-2" data-testid="kit-same-files">
			<Button
				size="sm"
				:loading="sameFiles.loading"
				@click="sameFiles.reload()"
			>
				{{ __('Same files') }}
			</Button>
			<template v-if="sameFiles.data">
				<p
					v-if="!sameFiles.data.matches.length"
					class="text-p-sm text-ink-gray-6"
				>
					{{ __('No file was submitted the same by two learners.') }}
				</p>
				<SameFilesList :matches="sameFiles.data.matches" />
				<template v-if="sameFiles.data.expected.length">
					<div class="text-sm text-ink-gray-7">
						{{ __('Expected to match') }}
					</div>
					<SameFilesList :matches="sameFiles.data.expected" />
				</template>
			</template>
		</div>
	</section>
</template>

<script setup lang="ts">
// The Assignment Kit part of the assignment form (ASSIGNMENT_KIT_SPEC.md §2): the
// base kit, instruction file, submission paths, grading method and test kit, saved
// together so the server rebuilds the kit; and the Same files report (§6.4).
// Mounted by one tag in AssignmentForm.vue.
import {
	Alert,
	Button,
	ErrorMessage,
	FileUploader,
	FormControl,
	createResource,
	toast,
} from 'frappe-ui'
import { computed, h, reactive, useId, watch } from 'vue'
import { resourceErrorMessage } from '@/utils/resource'

const props = defineProps<{ assignmentID: string; disabled?: boolean }>()

const downloadKit = () => {
	window.location.href = `/api/method/lms.lms.assignment_kit.kit.download_kit?assignment=${encodeURIComponent(props.assignmentID)}`
}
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

const doc = createResource({
	url: 'frappe.client.get',
	makeParams: () => ({ doctype: 'LMS Assignment', name: props.assignmentID }),
	auto: true,
	onSuccess(data: any) {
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
		if (data.kit_source) kitFiles.reload()
	},
})

const kitFiles = createResource({
	url: 'lms.lms.assignment_kit.kit.get_kit_files',
	makeParams: () => ({ assignment: props.assignmentID }),
	onSuccess: (data: typeof contents) => Object.assign(contents, data),
})

watch(
	() => props.assignmentID,
	() => doc.reload(),
)

// upload_base_kit's answer: the stored file and its contents (FileUploader types it as a plain File).
const onBaseKit = (data: any) => {
	form.kit_source = data.file_url
	Object.assign(contents, data)
	if (!data.choices.includes(form.kit_instruction_file)) {
		form.kit_instruction_file = data.choices.length == 1 ? data.choices[0] : ''
	}
}

// Automatic and Manual + Automatic run the tests.
const testsRun = computed(() =>
	['Automatic', 'Manual + Automatic'].includes(form.grading_method),
)
const lockedPaths = computed(() => {
	const file = form.kit_instruction_file
	return file ? [file, file.replace(/\.[^.]+$/, '') + '.pdf'] : []
})

const save = createResource({
	url: 'frappe.client.set_value',
	makeParams: () => ({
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
					.filter((row) => row.path),
			),
			grading_method: form.grading_method,
			test_marks: form.test_marks,
			test_kit: form.test_kit || null,
			test_timeout: form.test_timeout,
			test_memory: form.test_memory,
			test_cpus: form.test_cpus,
			test_gpu: form.test_gpu ? 1 : 0,
		},
	}),
	onSuccess() {
		toast.success(__('The kit was saved and rebuilt.'))
		doc.reload()
	},
	onError: (err: any) => toast.error(resourceErrorMessage(err, __('Error'))),
})

const saveKit = () => {
	if (!save.loading) save.submit()
}

const rerunAll = createResource({
	url: 'lms.lms.assignment_kit.grading.rerun_tests',
	makeParams: () => ({ assignment: props.assignmentID }),
	onSuccess: (queued: number) =>
		toast.success(__('{0} submissions will be tested again.').format(queued)),
	onError: (err: any) => toast.error(resourceErrorMessage(err, __('Error'))),
})

const sameFiles = createResource({
	url: 'lms.lms.assignment_kit.review.get_same_files',
	makeParams: () => ({ assignment: props.assignmentID }),
	onError: (err: any) => toast.error(resourceErrorMessage(err, __('Error'))),
})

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
						match.check == 'content' ? __('Same content') : __('Same bytes'),
					),
					...match.files.map((file) =>
						h(
							'div',
							{ key: file.submission + file.path },
							`${file.member_name}: ${file.path}`,
						),
					),
				],
			),
		),
	)
SameFilesList.props = ['matches']
</script>
