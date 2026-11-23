<template>
	<div class="space-y-4">
		<Link
			v-if="byCourse && courseName"
			v-bind="$attrs"
			:doctype="doctype"
			:filters="{ course: courseName }"
			placeholder=" "
		/>
		<Link v-else v-bind="$attrs" :doctype="doctype" placeholder=" " />
		<BooleanSwitch
			v-if="courseName"
			v-model="byCourse"
			size="sm"
			:label="__('Filter by course')"
			:description="__('Only show the ones from the current course')"
		/>
	</div>
</template>

<script setup lang="ts">
// The lesson editor's quiz and programming exercise picker, with the course filter
// the assignment picker has (AssessmentPlugin.vue): an assessment's Course is
// author-picked (lms/lms/assessment_course.py). Two Links, as there, because a Link
// doesn't reload its options when its filters change. The editor's course comes
// from the route; the exercise dialog mounts without the router, so it is read
// from the app's own.
import { computed, ref } from 'vue'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import Link from '@/components/Controls/Link.vue'
import router from '@/router'

defineOptions({ inheritAttrs: false })
defineProps<{ doctype: 'LMS Quiz' | 'LMS Programming Exercise' }>()

const byCourse = ref(false)
const courseName = computed(
	() => router.currentRoute.value.params.courseName as string | undefined,
)
</script>
