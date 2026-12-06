<template>
	<!-- A draggable border at its parent's left edge (the parent is `relative`):
	     dragging, or the arrow keys, set the width of the pane beside it, as a
	     fraction of the screen; the grid keeps every pane on screen. -->
	<div
		role="separator"
		aria-orientation="vertical"
		tabindex="0"
		:aria-label="label"
		:aria-valuenow="Math.round(width * 100)"
		aria-valuemin="0"
		aria-valuemax="100"
		class="absolute inset-y-0 start-0 z-10 hidden w-1.5 -translate-x-1/2 cursor-col-resize hover:bg-surface-gray-4 focus-visible:bg-surface-gray-4 focus-visible:outline-none @2xl:block"
		@pointerdown="start"
		@keydown.left.prevent="set(width - step)"
		@keydown.right.prevent="set(width + step)"
	/>
</template>

<script setup lang="ts">
// Used by ArchiveReview (the file tree) and Assignment.vue (the grading column).
const props = defineProps<{
	label: string
	// Which way the pane grows: 'right' for a pane left of the border.
	grows: 'left' | 'right'
}>()
const width = defineModel<number>({ required: true })

const sign = () => (props.grows === 'right' ? 1 : -1)
// An arrow key moves the border 1% of the screen.
const step = 0.01 * sign()
const set = (value: number) => {
	width.value = Math.min(1, Math.max(0, value))
}

const start = (event: PointerEvent) => {
	const handle = event.currentTarget as HTMLElement
	const from = { x: event.clientX, width: width.value }
	handle.setPointerCapture?.(event.pointerId)
	const move = (e: PointerEvent) =>
		set(from.width + (sign() * (e.clientX - from.x)) / window.innerWidth)
	const stop = () => {
		handle.removeEventListener('pointermove', move)
		handle.removeEventListener('pointerup', stop)
		handle.removeEventListener('pointercancel', stop)
	}
	handle.addEventListener('pointermove', move)
	handle.addEventListener('pointerup', stop)
	handle.addEventListener('pointercancel', stop)
}
</script>
