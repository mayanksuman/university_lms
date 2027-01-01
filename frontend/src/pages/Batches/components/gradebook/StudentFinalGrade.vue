<template>
	<section
		v-if="result"
		class="space-y-2 p-5"
		:aria-label="__('Provisional Marks')"
	>
		<div class="text-ink-gray-9 font-semibold">
			{{ __('Provisional Marks') }}
		</div>
		<div class="text-2xl-semibold text-ink-gray-9 tabular-nums">
			{{ formatMark(result.obtained) }} / {{ formatMark(result.maximum) }}
		</div>
		<p v-if="result.incomplete" class="text-p-sm text-ink-amber-5">
			{{
				__(
					'Incomplete: marks out of the {0} graded so far, {1} still to come.'
				).format(formatMark(result.maximum), formatMark(100 - result.maximum))
			}}
		</p>
		<table class="text-p-sm" data-testid="group-marks">
			<tbody>
				<tr v-for="group in groupLines" :key="group.name">
					<th scope="row" class="pe-4 text-start font-normal text-ink-gray-7">
						{{ group.name }}
					</th>
					<td class="tabular-nums text-ink-gray-9">
						{{ formatMark(group.obtained) }} / {{ formatMark(group.maximum) }}
						<span
							v-if="group.maximum < group.weight - 0.005"
							class="text-ink-gray-6"
						>
							{{ __('(of {0})').format(formatMark(group.weight)) }}
						</span>
					</td>
				</tr>
			</tbody>
		</table>
		<ul class="space-y-1 text-p-xs text-ink-gray-6">
			<li v-for="(line, i) in rules" :key="i">{{ line }}</li>
		</ul>
	</section>
</template>

<script setup lang="ts">
// Fork: a learner's final marks so far in their batch (lms/lms/gradebook.py).
import { computed } from 'vue'
import { useFrappeGetCall } from '@/data'
import type { Gradebook } from '@/pages/Batches/components/gradebook/types'
import { computeGradebook, formatMark, rulesText } from '@/utils/gradebook'

const props = defineProps<{ batch: string }>()

const marks = useFrappeGetCall<{
	message: Pick<Gradebook, 'groups' | 'assessments' | 'marks'>
}>('lms.lms.gradebook.get_my_marks', () => ({ batch: props.batch }))
const mine = computed(() => marks.data.value?.message)

const result = computed(() => {
	const final = mine.value && computeGradebook(mine.value, ['me'])?.me
	return final && !final.error ? final : null
})
// Each weighted group's marks so far, in the instructor's order; "(of 30)" while
// its maximum so far is short of its weight.
const groupLines = computed(() =>
	result.value
		? mine
				.value!.groups.filter((g) => result.value!.groups[g.name])
				.map((g) => ({ name: g.name, ...result.value!.groups[g.name] }))
		: []
)
const rules = computed(() =>
	mine.value ? rulesText(mine.value.groups, mine.value.assessments) : []
)
</script>
