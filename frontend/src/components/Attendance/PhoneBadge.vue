<template>
	<Badge v-if="badge" :theme="badge.theme" :label="badge.label" />
	<span v-else class="text-sm text-ink-gray-6">—</span>
</template>

<script setup lang="ts">
// Fork: a student's phone for QR attendance, in the batch dashboard's list.
import { Badge } from 'frappe-ui'
import { computed } from 'vue'

const props = defineProps<{ status?: 'Pending' | 'Active' | 'Revoked' }>()
const badge = computed(
	() =>
		props.status &&
		{
			Pending: { theme: 'amber' as const, label: __('Waiting') },
			Active: { theme: 'green' as const, label: __('Approved') },
			Revoked: { theme: 'gray' as const, label: __('Revoked') },
		}[props.status]
)
</script>
