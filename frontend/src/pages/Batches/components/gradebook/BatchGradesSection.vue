<template>
	<SettingsGroup v-if="data" :title="__('Grades')" icon="lucide-graduation-cap">
		<SettingRow
			:label="__('Grades')"
			:summary="
				__(
					'The grades this batch awards, best first, with their grade points. Tick the grades that mean the learner failed. Only instructors see grades.'
				)
			"
		>
			<div class="space-y-2">
				<div
					v-for="(grade, i) in grades"
					:key="i"
					class="grid grid-cols-[6rem,6rem,auto,auto] items-end gap-3"
				>
					<FormControl
						v-model="grade.grade"
						:label="i ? '' : __('Grade')"
						variant="outline"
					/>
					<FormControl
						v-model.number="grade.grade_point"
						type="number"
						:label="i ? '' : __('Grade point')"
						variant="outline"
					/>
					<FormControl
						v-model="grade.is_fail"
						type="checkbox"
						:label="__('Fail?')"
					/>
					<Button
						variant="ghost"
						icon="lucide-trash-2"
						:aria-label="__('Remove grade {0}').format(grade.grade)"
						@click="grades.splice(i, 1)"
					/>
				</div>
			</div>
			<div class="mt-3 flex gap-2">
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
		</SettingRow>
		<SettingRow
			:label="__('External assessments')"
			:summary="
				__(
					'Exams held outside the LMS, such as a Mid-Semester Examination. Upload their marks from the Gradebook.'
				)
			"
		>
			<div class="space-y-2">
				<div
					v-for="(exam, i) in exams"
					:key="i"
					class="grid grid-cols-[1fr,8rem,2rem] items-end gap-2"
				>
					<FormControl
						v-model="exam.title"
						:label="i ? '' : __('Title')"
						:aria-label="__('Title')"
						variant="outline"
					/>
					<FormControl
						v-model.number="exam.max_marks"
						type="number"
						:label="i ? '' : __('Maximum marks')"
						:aria-label="__('Maximum marks')"
						variant="outline"
					/>
					<Button
						variant="ghost"
						icon="lucide-trash-2"
						:aria-label="__('Remove {0}').format(exam.title)"
						@click="exams.splice(i, 1)"
					/>
				</div>
			</div>
			<div class="mt-3 flex gap-2">
				<Button
					:label="__('Add external assessment')"
					icon-left="lucide-plus"
					@click="exams.push({ title: '', max_marks: 100 })"
				/>
				<Button
					variant="solid"
					:label="__('Save external assessments')"
					:loading="savingExams"
					@click="saveExams"
				/>
			</div>
		</SettingRow>
	</SettingsGroup>
</template>

<script setup lang="ts">
// Fork: a batch's grade list and the exams it holds outside the LMS (lms/lms/gradebook.py).
import { Button, FormControl, toast } from 'frappe-ui'
import { computed, ref, watch } from 'vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import { useFrappeGetCall, useFrappePostCall } from '@/data'
import type { Grading } from '@/pages/Batches/components/gradebook/types'
import type { ExternalExam } from '@/utils/externalMarks'
import type { Grade } from '@/utils/gradeScales'

const props = defineProps<{ batch: string }>()

const grading = useFrappeGetCall<{ message: Grading }>(
	'lms.lms.gradebook.get_grading',
	() => ({ batch: props.batch })
)
const data = computed(() => grading.data.value?.message)
const grades = ref<Grade[]>([])
const exams = ref<ExternalExam[]>([])
watch(
	data,
	(stored) => {
		grades.value = (stored?.grades ?? []).map((each) => ({ ...each }))
		exams.value = (stored?.external ?? []).map((each) => ({ ...each }))
	},
	{ immediate: true }
)

const listOf = (list: Grade[]) =>
	JSON.stringify(list.map((g) => [g.grade, Number(g.grade_point), !!g.is_fail]))

const saved = (sent: Promise<unknown>): Promise<void> =>
	sent
		.then(() => {
			toast.success(__('Saved'))
			grading.mutate()
		})
		.catch((e: { messages?: string[] }) => {
			toast.error(e.messages?.[0] || __('Could not save'))
		})

const { call: sendGrades, loading: saving } = useFrappePostCall(
	'lms.lms.gradebook.save_grading'
)
function save(): void {
	const { scale_method, scale_inputs, finalized } = data.value!
	// A changed list drops the old cutoffs: they were set for other grades.
	const kept = listOf(grades.value) === listOf(data.value!.grades)
	if (
		!kept &&
		finalized &&
		!window.confirm(
			__('Changing the grades reopens the finalized scale. Continue?')
		)
	)
		return
	saved(
		sendGrades({
			batch: props.batch,
			grades: grades.value,
			...(kept && { scale_method, scale_inputs, finalize: finalized }),
		})
	)
}

const { call: sendExams, loading: savingExams } = useFrappePostCall(
	'lms.lms.gradebook.save_external_assessments'
)
function saveExams(): void {
	const removed = data.value!.external.filter(
		(each) => !exams.value.some((exam) => exam.name === each.name)
	)
	if (
		removed.length &&
		!window.confirm(
			__(
				'Removing {0} also removes any marks uploaded for it. Continue?'
			).format(removed.map((each) => each.title).join(', '))
		)
	)
		return
	saved(sendExams({ batch: props.batch, exams: exams.value }))
}
</script>
