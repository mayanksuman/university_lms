<template>
	<li class="text-sm">
		<div class="flex items-center gap-2 text-ink-gray-8">
			<span
				:class="
					test.outcome === 'passed'
						? 'lucide-circle-check text-ink-green-6'
						: 'lucide-circle-x text-ink-red-4'
				"
				class="size-4 shrink-0"
				role="img"
				:aria-label="test.outcome === 'passed' ? __('Passed') : __('Failed')"
			/>
			{{ test.name }}
			<span v-if="test.weight" class="text-ink-gray-6">×{{ test.weight }}</span>
		</div>
		<pre
			v-if="test.message"
			class="ms-6 whitespace-pre-wrap text-p-xs text-ink-gray-6"
			>{{ test.message }}</pre
		>
	</li>
</template>

<script setup lang="ts">
// Fork: one test of an Assignment Kit's automatic run. A learner gets no weight or message.
import type { KitTest } from '@/utils/assignmentKit'

defineProps<{ test: KitTest }>()
</script>
