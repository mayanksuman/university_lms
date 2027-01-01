<template>
	<section class="space-y-4 rounded-6 border p-4" :aria-label="__('Grades')">
		<div class="flex flex-wrap items-center gap-2">
			<h3 class="text-base-semibold text-ink-gray-9 me-auto">
				{{ __('Grades') }}
			</h3>
			<Badge v-if="g.finalized" theme="green">{{
				__('Scale finalized')
			}}</Badge>
		</div>

		<div
			v-if="!g.saved"
			class="flex items-center gap-3 rounded-6 bg-surface-amber-2 p-3 text-p-sm text-ink-amber-8"
		>
			<span class="me-auto">{{
				__(
					'Set the grades for this batch: which grades it uses, their grade points and which ones are a fail.'
				)
			}}</span>
			<Button
				:label="__('Open settings')"
				@click="$router.push({ hash: '#settings' })"
			/>
		</div>

		<!-- Finalized: the scale and its statistics. -->
		<template v-if="g.finalized">
			<p class="text-p-sm text-ink-gray-7">
				{{
					__('{0} scale, finalized by {1} on {2}.').format(
						g.scale_method,
						g.finalized_by || '',
						dayjs(g.finalized_on).format('D MMM YYYY, HH:mm')
					)
				}}
			</p>
			<ScaleSummary
				:grades="g.grades"
				:finals="finals"
				:method="g.scale_method"
			/>
			<div v-if="!g.frozen" class="flex flex-wrap gap-2">
				<Button
					:label="__('Reopen scale')"
					@click="saveScale(g.grades, g.scale_method, false)"
				/>
			</div>
			<BatchFreeze
				:batch="batch"
				:frozen="g.frozen"
				:incomplete="incomplete"
				:build-workbook="buildWorkbook"
				@frozen="emit('saved')"
			/>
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
	</section>
</template>

<script setup lang="ts">
import { Badge, Button, FormControl, toast } from 'frappe-ui'
import { computed, reactive, ref, watch } from 'vue'
import { useFrappePostCall } from '@/data'
import dayjs from '@/utils/dayjs'
import BatchFreeze from '@/pages/Batches/components/gradebook/BatchFreeze.vue'
import ScaleSummary from '@/pages/Batches/components/gradebook/ScaleSummary.vue'
import type { Grading } from '@/pages/Batches/components/gradebook/types'
import {
	METHODS,
	suggestScale,
	type Grade,
	type ScaleMethod,
} from '@/utils/gradeScales'

const props = defineProps<{
	batch: string
	grading: Grading
	/** The finals of every learner whose work is all graded. */
	finals: number[]
	incomplete: number
	/** The frozen batch's .xlsx, for its archive. */
	buildWorkbook: () => Promise<ArrayBuffer>
}>()
const emit = defineEmits<{ saved: [] }>()
const g = computed(() => props.grading)

const showSuggestions = ref(false)
const lowest = ref(33)
const quotas = reactive<number[]>([])
const editor = reactive<Grade[]>([])
const editorMethod = ref('Custom')
let usedCutoffs: number[] = []
watch(
	g,
	({ grades, scale_method }) => {
		editor.splice(0, editor.length, ...grades.map((x) => ({ ...x })))
		editorMethod.value = scale_method || 'Custom'
		usedCutoffs = grades.map((x) => x.min_marks)
		quotas.splice(0, quotas.length, ...grades.map(() => 0))
	},
	{ immediate: true }
)

const canSuggest = computed(
	() => props.incomplete === 0 && props.finals.length > 0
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

const { call: send } = useFrappePostCall('lms.lms.gradebook.save_grading')
function saveScale(grades: Grade[], method: string, finalize: boolean): void {
	const inputs =
		method === 'Absolute'
			? { L: lowest.value }
			: method === 'Percentile'
			? { quotas }
			: null
	send({
		batch: props.batch,
		grades,
		scale_method: method,
		scale_inputs: inputs && JSON.stringify(inputs),
		finalize,
	})
		.then(() => emit('saved'))
		.catch((e: { messages?: string[] }) => {
			toast.error(e.messages?.[0] || __('Could not save the scale'))
		})
}
</script>
