<template>
	<div class="flex flex-col gap-2">
		<div class="flex flex-wrap gap-1">
			<span
				v-for="cls in classStrip"
				:key="cls.key"
				data-class
				role="img"
				class="box-border size-4 rounded-[4px] border"
				:class="cls.cell"
				:title="cls.tip"
				:aria-label="cls.tip"
			/>
		</div>
		<div
			class="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-ink-gray-6"
		>
			<span class="w-full tabular-nums sm:me-auto sm:w-auto" data-class-range>
				{{ classRange }}
			</span>
			<span class="inline-flex items-center gap-1.5">
				<span
					class="size-2.5 rounded-[3px] bg-surface-green-4"
					aria-hidden="true"
				/>
				{{ __('Attended') }}
			</span>
			<span class="inline-flex items-center gap-1.5">
				<span
					class="size-2.5 rounded-[3px] bg-surface-red-4"
					aria-hidden="true"
				/>
				{{ __('Missed') }}
			</span>
			<span class="inline-flex items-center gap-1.5">
				<span
					class="box-border size-2.5 rounded-[3px] border border-dashed border-outline-gray-3"
					aria-hidden="true"
				/>
				{{ __('Upcoming') }}
			</span>
		</div>
	</div>
</template>
<script setup lang="ts">
// A batch's classes for one student, one square each, oldest first, with their date
// range and a legend. The staff's student sheet and the student's own dashboard share it.
import { computed } from 'vue'
import { sheetClassStrip } from '@/utils/dashboard/batchStudent'
import dayjs from '@/utils/dayjs'
import type { StudentClass } from '@/types'

const props = defineProps<{ classes: StudentClass[] }>()

const classStrip = computed(() => sheetClassStrip(props.classes))
const classRange = computed<string>(() => {
	const dates = classStrip.value.map((cls) => cls.date)
	if (!dates.length) return ''
	const fullDate = (at: string) => dayjs(at).format('D MMM YYYY')
	const first = fullDate(dates[0]!)
	const last = fullDate(dates[dates.length - 1]!)
	return first === last ? first : `${first} – ${last}`
})
</script>
