<template>
	<div
		v-if="grading.data"
		id="grades"
		class="px-5 pb-5 space-y-4 border-b mb-5"
	>
		<h2 class="text-base-semibold text-ink-gray-9">{{ __('Grades') }}</h2>
		<p class="text-p-sm text-ink-gray-6">
			{{
				__(
					'The grades this batch awards, best first, with their grade points. Tick the grades that mean the learner failed. Only instructors see grades.'
				)
			}}
		</p>
		<div class="space-y-2">
			<div
				v-for="(grade, i) in grades"
				:key="i"
				class="grid grid-cols-[6rem,6rem,auto,auto] items-end gap-3"
			>
				<FormControl
					v-model="grade.grade"
					:label="i ? '' : __('Grade')"
					:disabled="frozen"
					variant="outline"
				/>
				<FormControl
					v-model.number="grade.grade_point"
					type="number"
					:label="i ? '' : __('Grade point')"
					:disabled="frozen"
					variant="outline"
				/>
				<FormControl
					v-model="grade.is_fail"
					type="checkbox"
					:label="__('Fail?')"
					:disabled="frozen"
				/>
				<Button
					v-if="!frozen"
					variant="ghost"
					icon="lucide-trash-2"
					:aria-label="__('Remove grade {0}').format(grade.grade)"
					@click="grades.splice(i, 1)"
				/>
			</div>
		</div>
		<div v-if="!frozen" class="flex gap-2">
			<Button
				:label="__('Add grade')"
				icon-left="lucide-plus"
				@click="
					grades.push({
						grade: '',
						grade_point: 0,
						is_fail: false,
						min_marks: 0,
					})
				"
			/>
			<Button
				variant="solid"
				:label="__('Save grades')"
				:loading="saving"
				@click="save"
			/>
		</div>
		<ExternalAssessmentsSection
			:batch="batch"
			:frozen="frozen"
			:initial="grading.data.external"
		/>
	</div>
</template>

<script setup lang="ts">
import { Button, call, createResource, FormControl, toast } from 'frappe-ui'
import { computed, reactive, ref } from 'vue'
import ExternalAssessmentsSection from '@/pages/Batches/components/ExternalAssessmentsSection.vue'
import type { Grade } from '@/utils/gradeScales'

const props = defineProps<{ batch: string }>()
const grades = reactive<Grade[]>([])
const saving = ref(false)
const listOf = (list: Grade[]) =>
	JSON.stringify(list.map((g) => [g.grade, Number(g.grade_point), !!g.is_fail]))

// Refused for anyone but the batch's instructors: then nothing renders.
const grading = createResource({
	url: 'lms.lms.gradebook.get_grading',
	makeParams: () => ({ batch: props.batch, external: 1 }),
	auto: true,
	onSuccess: (data: { grades: Grade[] }) =>
		grades.splice(0, grades.length, ...data.grades.map((g) => ({ ...g }))),
})
const frozen = computed(() => !!grading.data?.frozen)

async function save() {
	const data = grading.data
	const changed = listOf(grades) !== listOf(data.grades)
	if (!changed && data.saved) return toast.success(__('Nothing to save'))
	if (
		changed &&
		data.finalized &&
		!window.confirm(
			__('Changing the grades reopens the finalized scale. Continue?')
		)
	)
		return
	saving.value = true
	try {
		// A changed list drops the old cutoffs: they were set for other grades.
		await call('lms.lms.gradebook.save_grading', {
			batch: props.batch,
			grades: JSON.stringify(grades),
			scale_method: changed ? '' : data.scale_method || '',
			scale_inputs: changed ? '' : data.scale_inputs || '',
			finalize: !changed && data.finalized ? 1 : 0,
		})
		toast.success(__('Grades saved'))
		grading.reload()
	} catch (e: any) {
		toast.error(
			e?.messages?.[0] || e?.message || __('Could not save the grades')
		)
	} finally {
		saving.value = false
	}
}
</script>
