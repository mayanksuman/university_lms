<template>
	<Dialog v-model:open="open" :title="__('Groups & weights')" size="3xl">
		<div class="space-y-5 text-base">
			<div class="space-y-2">
				<!-- One header row, so every row of inputs lines up the same way. -->
				<div
					v-if="groups.length"
					class="grid grid-cols-[1fr,7rem,7rem,2rem] gap-2 text-xs text-ink-gray-6"
					aria-hidden="true"
				>
					<span>{{ __('Group') }}</span>
					<span>{{ __('Weight %') }}</span>
					<span>{{ __('Best of (0 = all)') }}</span>
				</div>
				<div
					v-for="(group, i) in groups"
					:key="i"
					class="grid grid-cols-[1fr,7rem,7rem,2rem] items-center gap-2"
				>
					<FormControl
						v-model="group.name"
						:aria-label="__('Group')"
						variant="outline"
					/>
					<FormControl
						v-model.number="group.weight"
						type="number"
						:aria-label="__('Weight %')"
						variant="outline"
					/>
					<FormControl
						v-model.number="group.best_of"
						type="number"
						:aria-label="__('Best of (0 = all)')"
						variant="outline"
					/>
					<Button
						variant="ghost"
						icon="lucide-trash-2"
						:aria-label="__('Remove group {0}').format(group.name)"
						@click="groups.splice(i, 1)"
					/>
				</div>
				<div class="flex items-center gap-3">
					<Button
						:label="__('Add group')"
						icon-left="lucide-plus"
						@click="groups.push({ name: '', weight: 0, best_of: 0 })"
					/>
					<span
						:class="check.ok ? 'text-ink-gray-7' : 'text-ink-red-5'"
						class="text-p-sm"
					>
						{{ __('Total: {0}%').format(check.total) }}
						<template v-if="!check.ok">{{ __('(must be 0 or 100)') }}</template>
					</span>
				</div>
			</div>

			<div class="space-y-2">
				<div class="text-sm-semibold text-ink-gray-8">
					{{ __('Assessments') }}
				</div>
				<div
					v-for="a in setup.assessments"
					:key="a.row"
					class="grid grid-cols-[1fr,14rem] items-center gap-2"
				>
					<span class="truncate text-ink-gray-8">{{ a.title }}</span>
					<FormControl
						v-model="mapping[a.row]"
						type="select"
						:options="groupOptions"
						:aria-label="__('Group of {0}').format(a.title)"
						variant="outline"
					/>
				</div>
			</div>

			<div
				class="rounded-6 bg-surface-gray-1 p-3 text-p-sm text-ink-gray-7 space-y-1"
			>
				<div
					v-for="(line, i) in rulesText(namedGroups, draftAssessments)"
					:key="i"
				>
					{{ line }}
				</div>
				<div v-if="preview" class="font-medium text-ink-gray-8">
					{{
						__('Class average with these settings: {0} / {1}').format(
							preview.obtained,
							preview.maximum
						)
					}}
				</div>
			</div>
		</div>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button :label="__('Cancel')" @click="open = false" />
				<Button
					variant="solid"
					:label="__('Save')"
					:loading="saving"
					@click="save"
				/>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { Button, call, Dialog, FormControl, toast } from 'frappe-ui'
import { computed, reactive, ref } from 'vue'
import {
	computeGradebook,
	round2,
	rulesText,
	weightsCheck,
	type GradebookAssessment,
	type GradeGroup,
	type Mark,
} from '@/utils/gradebook'

const open = defineModel<boolean>({ required: true })
const props = defineProps<{
	batch: string
	setup: {
		groups: GradeGroup[]
		assessments: GradebookAssessment[]
		students: { student: string }[]
	}
	marks: Record<string, Record<string, Mark>>
}>()
const emit = defineEmits<{ saved: [] }>()

// A draft: nothing applies until Save.
const groups = reactive<GradeGroup[]>(props.setup.groups.map((g) => ({ ...g })))
const mapping = reactive<Record<string, string>>(
	Object.fromEntries(props.setup.assessments.map((a) => [a.row, a.group || '']))
)
const saving = ref(false)

const cleanGroups = computed(() =>
	groups.map((g) => ({
		name: (g.name || '').trim(),
		weight: Number(g.weight) || 0,
		best_of: Number(g.best_of) || 0,
	}))
)
const check = computed(() => weightsCheck(cleanGroups.value))
// A row still being typed has no name yet: leave it out of the preview.
const namedGroups = computed(() => cleanGroups.value.filter((g) => g.name))
const groupOptions = computed(() => [
	{ label: __('None'), value: '' },
	...cleanGroups.value
		.filter((g) => g.name)
		.map((g) => ({ label: g.name, value: g.name })),
])
const draftAssessments = computed(() =>
	props.setup.assessments.map((a) => ({ ...a, group: mapping[a.row] || null }))
)
const preview = computed(() => {
	const results = computeGradebook(
		{
			groups: cleanGroups.value,
			assessments: draftAssessments.value,
			marks: props.marks,
		},
		props.setup.students.map((s) => s.student)
	)
	const rows = Object.values(results || {}).filter((r) => !r.error)
	if (!rows.length) return null
	const avg = (f: (r: typeof rows[number]) => number) =>
		round2(rows.reduce((s, r) => s + f(r), 0) / rows.length)
	return { obtained: avg((r) => r.obtained), maximum: avg((r) => r.maximum) }
})

async function save() {
	saving.value = true
	try {
		await call('lms.lms.gradebook.save_grade_groups', {
			batch: props.batch,
			groups: JSON.stringify(cleanGroups.value),
			mapping: JSON.stringify(mapping),
		})
		emit('saved')
		open.value = false
	} catch (e: any) {
		toast.error(
			e?.messages?.[0] || e?.message || __('Could not save the groups')
		)
	} finally {
		saving.value = false
	}
}
</script>
