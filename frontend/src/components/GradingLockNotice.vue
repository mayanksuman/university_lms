<template>
	<p
		v-if="opensOn"
		class="text-sm text-ink-gray-6"
		data-testid="grading-opens-notice"
	>
		{{ __('Grading opens when submissions close on {0}.').format(opensOn) }}
	</p>
	<p
		v-if="graderName"
		class="text-sm text-ink-gray-6"
		data-testid="grading-lock-notice"
	>
		{{ __('Graded by {0}').format(graderName) }}
	</p>
</template>

<script setup lang="ts">
// Who graded a submission someone else graded, in Assignment.vue's grading
// panel (spec-grading-lock.md §5), and when grading opens while submissions are open. Its own component so Assignment.vue, a busy
// upstream file, gains one tag.
defineProps<{ graderName: string | null; opensOn?: string | null }>()
</script>
