<template>
	<div v-if="components.data" class="space-y-3">
		<h3 class="text-sm-semibold text-ink-gray-8">
			{{ __('External assessments') }}
		</h3>
		<p class="text-p-sm text-ink-gray-6">
			{{
				__(
					'Exams held outside the LMS, such as a Mid-Semester Examination or a Lab Skill Examination. Their marks are uploaded as CSV from the Gradebook.'
				)
			}}
		</p>
		<div
			v-if="rows.length"
			class="grid grid-cols-[1fr,8rem,2rem] gap-2 text-xs text-ink-gray-6"
			aria-hidden="true"
		>
			<span>{{ __('Title') }}</span>
			<span>{{ __('Maximum marks') }}</span>
		</div>
		<div
			v-for="(row, i) in rows"
			:key="i"
			class="grid grid-cols-[1fr,8rem,2rem] items-center gap-2"
		>
			<FormControl
				v-model="row.title"
				:aria-label="__('Title')"
				:disabled="frozen"
				variant="outline"
			/>
			<FormControl
				v-model.number="row.max_marks"
				type="number"
				:aria-label="__('Maximum marks')"
				:disabled="frozen"
				variant="outline"
			/>
			<Button
				v-if="!frozen"
				variant="ghost"
				icon="lucide-trash-2"
				:aria-label="__('Remove {0}').format(row.title)"
				@click="rows.splice(i, 1)"
			/>
		</div>
		<div v-if="!frozen" class="flex gap-2">
			<Button
				:label="__('Add external assessment')"
				icon-left="lucide-plus"
				@click="rows.push({ name: '', title: '', max_marks: 0 })"
			/>
			<Button
				variant="solid"
				:label="__('Save external assessments')"
				:loading="saving"
				@click="save"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { Button, call, createResource, FormControl, toast } from 'frappe-ui'
import { reactive, ref } from 'vue'
import type { ExternalComponent } from '@/utils/externalMarks'

const props = defineProps<{
	batch: string
	frozen: boolean
	/** get_grading's copy (external=1): no second request on open. */
	initial?: ExternalComponent[]
}>()
const rows = reactive<ExternalComponent[]>([])
const saving = ref(false)

const applyRows = (data: ExternalComponent[]) =>
	rows.splice(0, rows.length, ...data.map((c) => ({ ...c })))
const components = createResource({
	url: 'lms.lms.gradebook.get_external_assessments',
	makeParams: () => ({ batch: props.batch }),
	initialData: props.initial,
	auto: !props.initial,
	onSuccess: applyRows,
})
if (props.initial) applyRows(props.initial)

async function save() {
	const removed = (components.data as ExternalComponent[]).filter(
		(c) => !rows.some((r) => r.name === c.name)
	)
	if (
		removed.length &&
		!window.confirm(
			__(
				'Removing {0} also removes any marks uploaded for it. Continue?'
			).format(removed.map((c) => c.title).join(', '))
		)
	)
		return
	saving.value = true
	try {
		await call('lms.lms.gradebook.save_external_assessments', {
			batch: props.batch,
			components: JSON.stringify(
				rows.map((r) => ({ ...r, name: r.name || undefined }))
			),
		})
		toast.success(__('External assessments saved'))
		components.reload()
	} catch (e: any) {
		toast.error(
			e?.messages?.[0] ||
				e?.message ||
				__('Could not save the external assessments')
		)
	} finally {
		saving.value = false
	}
}
</script>
