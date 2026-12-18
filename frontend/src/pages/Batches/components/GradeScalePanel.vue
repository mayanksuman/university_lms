<template>
	<section
		v-if="grading.data"
		class="space-y-4 rounded-6 border p-4"
		:aria-label="__('Grades')"
	>
		<div class="flex flex-wrap items-center gap-2">
			<h3 class="text-base-semibold text-ink-gray-9 me-auto">
				{{ __('Grades') }}
			</h3>
			<Badge v-if="g.finalized" theme="green">{{
				__('Scale finalized')
			}}</Badge>
		</div>

		<div
			v-if="!g.saved && !frozen"
			class="flex items-center gap-3 rounded-6 bg-surface-amber-2 p-3 text-p-sm text-ink-amber-8"
		>
			<span class="me-auto">{{
				__(
					'Set the grades for this batch: which grades it uses, their grade points and which ones are a fail.'
				)
			}}</span>
			<Button
				:label="__('Open settings')"
				@click="router.push({ hash: '#settings' })"
			/>
		</div>

		<!-- Finalized: the scale, its statistics, the freeze and the archive. -->
		<template v-if="g.finalized">
			<p class="text-p-sm text-ink-gray-7">
				{{
					__('{0} scale, finalized by {1} on {2}.').format(
						g.scale_method,
						g.finalized_by || '',
						g.finalized_on || ''
					)
				}}
			</p>
			<ScaleSummary
				:grades="g.grades"
				:finals="finals"
				:method="g.scale_method"
			/>
			<div v-if="!frozen" class="flex flex-wrap gap-2">
				<Button
					:label="__('Reopen scale')"
					@click="saveScale(g.grades, g.scale_method, false)"
				/>
				<Button
					variant="solid"
					:label="__('Freeze batch')"
					:disabled="incomplete !== 0"
					@click="showFreeze = true"
				/>
				<span
					v-if="incomplete !== 0"
					class="self-center text-p-sm text-ink-gray-6"
				>
					{{ __('Available when all grading is done.') }}
				</span>
			</div>
			<div
				v-else
				class="flex flex-wrap items-center gap-2 rounded-6 bg-surface-gray-1 p-3 text-p-sm"
			>
				<span class="me-auto text-ink-gray-8">
					{{
						__(
							'This batch is frozen: no submissions or grading changes are possible.'
						)
					}}
					{{ archiveText }}
				</span>
				<Button
					v-if="g.archive_status === 'Ready'"
					variant="solid"
					:label="__('Download archive')"
					@click="downloadArchive"
				/>
				<Button
					v-if="g.archive_status === 'Failed' || g.archive_status === 'Deleted'"
					:label="__('Build the archive again')"
					:loading="freezing"
					@click="showFreeze = true"
				/>
			</div>
		</template>

		<!-- Not finalized: suggestions and the scale editor. -->
		<template v-else-if="g.saved">
			<div class="flex flex-wrap items-center gap-2">
				<Button
					:label="__('Suggest grade scales')"
					:disabled="!canSuggest"
					@click="showSuggestions = !showSuggestions"
				/>
				<span v-if="!canSuggest" class="text-p-sm text-ink-gray-6">
					{{
						incomplete > 0
							? __(
									'Available when all grading is done: {0} students still have work to be graded.'
							  ).format(incomplete)
							: __('Available when all grading is done.')
					}}
				</span>
			</div>

			<div v-if="showSuggestions && canSuggest" class="space-y-3">
				<div class="flex flex-wrap gap-3">
					<FormControl
						v-model.number="lowest"
						type="number"
						:label="__('Absolute: lowest pass mark (L)')"
						variant="outline"
					/>
				</div>
				<div class="grid grid-cols-1 gap-3 lg:grid-cols-2 xl:grid-cols-3">
					<div
						v-for="s in suggestions"
						:key="s.info.method"
						class="space-y-2 rounded-6 border p-3"
					>
						<div class="text-sm-semibold text-ink-gray-9">
							{{ __(s.info.method) }}
						</div>
						<p class="text-p-xs text-ink-gray-6">{{ __(s.info.rule) }}</p>
						<p v-if="s.info.warning" class="text-p-xs text-ink-red-5">
							{{ __(s.info.warning) }}
						</p>
						<div
							v-if="s.info.method === 'Percentile'"
							class="grid grid-cols-3 gap-1"
						>
							<FormControl
								v-for="(grade, i) in g.grades"
								:key="grade.grade"
								v-model.number="quotas[i]"
								type="number"
								:label="`${grade.grade} %`"
								variant="outline"
								size="sm"
							/>
						</div>
						<template v-if="s.cutoffs">
							<ScaleSummary
								:grades="withCutoffs(s.cutoffs)"
								:finals="finals"
								:method="s.info.method"
							/>
							<Button
								size="sm"
								:label="__('Use this scale')"
								@click="useScale(s.info.method, s.cutoffs)"
							/>
						</template>
						<p v-else class="text-p-xs text-ink-gray-6">{{ s.error }}</p>
					</div>
				</div>
			</div>

			<div class="space-y-2">
				<div class="text-sm-semibold text-ink-gray-8">{{ __('Scale') }}</div>
				<div
					v-for="(grade, i) in editor"
					:key="grade.grade"
					class="grid grid-cols-[4rem,6rem,10rem] items-center gap-2"
				>
					<span :class="grade.is_fail ? 'text-ink-red-5' : 'text-ink-gray-9'">{{
						grade.grade
					}}</span>
					<span class="text-p-sm text-ink-gray-6">{{ grade.grade_point }}</span>
					<FormControl
						v-model.number="grade.min_marks"
						type="number"
						:disabled="i === editor.length - 1"
						:aria-label="__('Minimum final mark for {0}').format(grade.grade)"
						variant="outline"
						size="sm"
					/>
				</div>
				<ScaleSummary
					:grades="editor"
					:finals="finals"
					:method="editorMethod"
				/>
				<div class="flex gap-2">
					<Button
						:label="__('Save scale')"
						@click="saveScale(editor, editorMethod, false)"
					/>
					<Button
						variant="solid"
						:label="__('Finalize scale')"
						@click="saveScale(editor, editorMethod, true)"
					/>
				</div>
			</div>
		</template>

		<Dialog v-model:open="showFreeze" :title="__('Freeze batch')">
			<div class="space-y-3 text-p-base text-ink-gray-8">
				<p>
					{{
						__(
							'Freezing is final. No student can submit or resubmit, no grade or mark can change, and the groups and scale stay as they are. You can only download the batch archive afterwards.'
						)
					}}
				</p>
				<FormControl
					v-model="archiveFormat"
					type="select"
					:label="__('Archive format')"
					:options="[
						{ label: 'ZIP (.zip)', value: 'zip' },
						{ label: 'Zstandard tar (.tar.zst)', value: 'zst' },
					]"
					variant="outline"
				/>
			</div>
			<template #actions>
				<div class="flex justify-end gap-2">
					<Button :label="__('Cancel')" @click="showFreeze = false" />
					<Button
						variant="solid"
						theme="red"
						:label="__('Freeze')"
						:loading="freezing"
						@click="freeze"
					/>
				</div>
			</template>
		</Dialog>
	</section>
</template>

<script setup lang="ts">
import {
	Badge,
	Button,
	call,
	createResource,
	Dialog,
	FormControl,
	toast,
} from 'frappe-ui'
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import dayjs from '@/utils/dayjs'
import ScaleSummary from '@/pages/Batches/components/ScaleSummary.vue'
import {
	METHODS,
	suggestScale,
	type Grade,
	type ScaleMethod,
} from '@/utils/gradeScales'

const props = defineProps<{
	batch: string
	frozen: boolean
	finals: number[]
	incomplete: number
	loaded: boolean
	buildWorkbook: () => Promise<ArrayBuffer>
	/** get_gradebook_setup's copy of get_grading: no second request on open. */
	initial?: any
}>()
const emit = defineEmits<{ grading: [value: any]; frozen: [] }>()
const router = useRouter()

function applyGrading(data: any) {
	emit('grading', data)
	editor.splice(0, editor.length, ...data.grades.map((x: Grade) => ({ ...x })))
	editorMethod.value = data.scale_method || 'Custom'
	quotas.splice(0, quotas.length, ...data.grades.map(() => 0))
}
const grading = createResource({
	url: 'lms.lms.gradebook.get_grading',
	makeParams: () => ({ batch: props.batch }),
	initialData: props.initial,
	auto: !props.initial,
	onSuccess: applyGrading,
})
const g = computed(() => grading.data as any)

const showSuggestions = ref(false)
const showFreeze = ref(false)
const freezing = ref(false)
const archiveFormat = ref<'zip' | 'zst'>('zip')
const lowest = ref(33)
const quotas = reactive<number[]>([])
const editor = reactive<Grade[]>([])
const editorMethod = ref('Custom')
let usedCutoffs: number[] = []
if (props.initial) applyGrading(props.initial)

const canSuggest = computed(
	() => props.loaded && props.incomplete === 0 && props.finals.length > 0
)
const withCutoffs = (cutoffs: number[]) =>
	g.value.grades.map((x: Grade, i: number) => ({ ...x, min_marks: cutoffs[i] }))
const suggestions = computed(() =>
	METHODS.map((info) => {
		try {
			const cutoffs = suggestScale(info.method, g.value.grades, props.finals, {
				L: lowest.value,
				quotas,
			})
			return { info, cutoffs, error: '' }
		} catch (e: any) {
			return { info, cutoffs: null, error: e.message }
		}
	})
)
function useScale(method: ScaleMethod, cutoffs: number[]) {
	editor.forEach((x, i) => (x.min_marks = cutoffs[i]))
	editorMethod.value = method
	usedCutoffs = [...cutoffs]
}
// A suggestion edited by hand is a custom scale.
watch(
	() => editor.map((x) => x.min_marks),
	(now) => {
		if (
			editorMethod.value !== 'Custom' &&
			now.some((v, i) => v !== usedCutoffs[i])
		)
			editorMethod.value = 'Custom'
	}
)

async function saveScale(grades: Grade[], method: string, finalize: boolean) {
	try {
		const inputs =
			method === 'Absolute'
				? { L: lowest.value }
				: method === 'Percentile'
				? { quotas: [...quotas] }
				: null
		await call('lms.lms.gradebook.save_grading', {
			batch: props.batch,
			grades: JSON.stringify(grades),
			scale_method: method,
			scale_inputs: inputs ? JSON.stringify(inputs) : '',
			finalize: finalize ? 1 : 0,
		})
		grading.reload()
	} catch (e: any) {
		toast.error(
			e?.messages?.[0] || e?.message || __('Could not save the scale')
		)
	}
}

function toBase64(buffer: ArrayBuffer): string {
	const bytes = new Uint8Array(buffer)
	let binary = ''
	for (let i = 0; i < bytes.length; i += 0x8000)
		binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
	return btoa(binary)
}

async function freeze() {
	freezing.value = true
	try {
		const workbook = toBase64(await props.buildWorkbook())
		await call('lms.lms.gradebook.freeze_batch', {
			batch: props.batch,
			fmt: archiveFormat.value,
			workbook,
		})
		showFreeze.value = false
		emit('frozen')
		grading.reload()
	} catch (e: any) {
		toast.error(
			e?.messages?.[0] || e?.message || __('Could not freeze the batch')
		)
	} finally {
		freezing.value = false
	}
}

const archiveText = computed(() => {
	switch (g.value?.archive_status) {
		case 'Queued':
		case 'Building':
			return __('Building the archive…')
		case 'Ready':
			return __(
				'The archive is ready until {0}; it is deleted then, and you can build it again. The link was emailed to you.'
			).format(
				dayjs(g.value.archive_expires_on).format('ddd D MMM YYYY, h:mm A')
			)
		case 'Failed':
			return __('The archive could not be built: {0}').format(
				g.value.archive_error || ''
			)
		case 'Deleted':
			return __('The archive was deleted 24 hours after it was built.')
		default:
			return ''
	}
})

// The download is a form POST, so the browser streams a large archive straight to disk.
function downloadArchive() {
	const form = document.createElement('form')
	form.method = 'POST'
	form.action = '/api/method/lms.lms.gradebook.download_batch_archive'
	for (const [name, value] of Object.entries({
		batch: props.batch,
		csrf_token: window.csrf_token || '',
	})) {
		const input = document.createElement('input')
		input.type = 'hidden'
		input.name = name
		input.value = value
		form.appendChild(input)
	}
	document.body.appendChild(form)
	form.submit()
	form.remove()
	setTimeout(() => grading.reload(), 2000)
}

const poll = setInterval(() => {
	if (['Queued', 'Building'].includes(g.value?.archive_status)) grading.reload()
}, 5000)
onBeforeUnmount(() => clearInterval(poll))
</script>
