<template>
	<Dropdown :options="options">
		<Button :label="__('Download')">
			<template #prefix>
				<span class="lucide-download size-4" aria-hidden="true" />
			</template>
		</Button>
	</Dropdown>
</template>

<script setup lang="ts">
// Fork: every submitted file of one assignment (lms/lms/submission_archive.py).
import { Button, Dropdown } from 'frappe-ui'

const props = defineProps<{ assignment: string }>()

const download = (fmt: 'zip' | 'zst') => {
	const params = new URLSearchParams({ assignment: props.assignment, fmt })
	window.location.href = `/api/method/lms.lms.submission_archive.download_submissions?${params}`
}
const options = [
	{ label: __('Download as ZIP'), onClick: () => download('zip') },
	{ label: __('Download as ZST'), onClick: () => download('zst') },
]
</script>
