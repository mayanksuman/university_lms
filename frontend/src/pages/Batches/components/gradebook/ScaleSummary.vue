<template>
	<div class="space-y-2 text-p-xs text-ink-gray-7">
		<ul class="space-y-1">
			<li
				v-for="grade in grades"
				:key="grade.grade"
				class="grid grid-cols-[3rem,5rem,1fr,2rem] items-center gap-2"
			>
				<span :class="grade.is_fail ? 'text-ink-red-5' : 'text-ink-gray-9'">{{
					grade.grade
				}}</span>
				<span class="tabular-nums">≥ {{ grade.min_marks }}</span>
				<span class="h-2 rounded-full bg-surface-gray-2" aria-hidden="true">
					<span
						class="block h-2 rounded-full"
						:class="grade.is_fail ? 'bg-surface-red-4' : 'bg-surface-gray-7'"
						:style="{ width: `${barWidth(dist.counts[grade.grade])}%` }"
					/>
				</span>
				<span class="text-end tabular-nums">{{
					dist.counts[grade.grade]
				}}</span>
			</li>
		</ul>
		<p v-if="dist.graded">
			{{
				__(
					'Pass {0}, fail {1} ({2}% pass). Average grade point {3} (n = {4}).'
				).format(
					dist.passed,
					dist.failed,
					dist.passPercent,
					dist.averagePoint,
					dist.graded
				)
			}}
		</p>
		<p v-if="info?.extension" class="italic">{{ __(info.extension) }}</p>
		<p v-if="references.length">
			{{ __('Based on:') }}
			<template v-for="(ref, i) in references" :key="ref.id">
				<a
					:href="safeUrl(ref.url)"
					target="_blank"
					rel="noopener noreferrer"
					class="underline"
					>{{ ref.cite }}</a
				>
				<span v-if="i < references.length - 1">; </span>
			</template>
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import {
	distribution,
	METHODS,
	referencesOf,
	type Grade,
} from '@/utils/gradeScales'
import { safeUrl } from '@/utils/safeUrl'

const props = defineProps<{
	grades: Grade[]
	finals: number[]
	method: string
}>()

const dist = computed(() => distribution(props.finals, props.grades))
const info = computed(() => METHODS.find((m) => m.method === props.method))
const references = computed(() => referencesOf(props.method))
const barWidth = (count: number) => {
	const most = Math.max(1, ...Object.values(dist.value.counts))
	return Math.round((count / most) * 100)
}
</script>
