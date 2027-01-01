<template>
	<section v-if="attendance?.classes.length">
		<div class="mb-4 flex items-center justify-between gap-2">
			<h3 class="font-semibold text-ink-gray-9">{{ __('Attendance') }}</h3>
			<span class="text-p-sm text-ink-gray-6">
				{{
					attendance.held
						? __('{0} of {1} attended').format(
								attendance.attended,
								attendance.held
						  )
						: __('{0} classes scheduled').format(attendance.classes.length)
				}}
			</span>
		</div>
		<div class="flex flex-wrap gap-1">
			<span
				v-for="cls in sheetClassStrip(attendance.classes)"
				:key="cls.key"
				role="img"
				class="box-border size-4 rounded-[4px] border"
				:class="cls.cell"
				:title="cls.tip"
				:aria-label="cls.tip"
			/>
		</div>
	</section>
</template>

<script setup lang="ts">
// Fork: a learner's own attendance, one square a class, as on the staff's student sheet.
import { computed } from 'vue'
import { useFrappeGetCall } from '@/data'
import type { StudentClass } from '@/types'
import { sheetClassStrip } from '@/utils/dashboard/batchStudent'

const props = defineProps<{ batch: string }>()
const { data } = useFrappeGetCall<{
	message: { classes: StudentClass[]; held: number; attended: number }
}>('lms.lms.offline_class.get_my_attendance', () => ({ batch: props.batch }))
const attendance = computed(() => data.value?.message)
</script>
