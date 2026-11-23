<template>
	<section
		v-if="result"
		class="space-y-2"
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
					'Incomplete: marks out of the {0} graded so far, {1} still to come.',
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
import { createResource } from 'frappe-ui'
import { computed } from 'vue'
import {
	finalMarks,
	formatMark,
	rulesText,
	weightsCheck,
} from '@/utils/gradebook'

const props = defineProps<{ batch: string }>()

// No cache key: every visit reads the current marks (§5.5).
const mine = createResource({
	url: 'lms.lms.gradebook.get_my_marks',
	makeParams: () => ({ batch: props.batch }),
	auto: true,
})

const result = computed(() => {
	const data = mine.data
	if (!data) return null
	const check = weightsCheck(data.groups)
	if (!check.weighted || !check.ok) return null
	// An item whose batch isn't fully graded yet is left out until it is
	// (lms/lms/result_release.py): it counts as still to come.
	const playing = Object.fromEntries(
		data.assessments.map((a: any) => [a.row, a.in_play && !a.held]),
	)
	const r = finalMarks(
		data.groups,
		data.assessments,
		(row) => (playing[row] ? data.marks[row] : undefined),
		(row) => playing[row],
	)
	return r.error ? null : r
})
// Each weighted group's marks so far, in the instructor's order; "(of 30)" while
// its maximum so far is short of its weight.
const groupLines = computed(() =>
	result.value
		? (mine.data.groups as { name: string }[])
				.filter((g) => result.value!.groups[g.name])
				.map((g) => ({ name: g.name, ...result.value!.groups[g.name] }))
		: [],
)
const rules = computed(() =>
	mine.data ? rulesText(mine.data.groups, mine.data.assessments) : [],
)
</script>
