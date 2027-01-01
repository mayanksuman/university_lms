<template>
	<div v-if="!frozen" class="flex flex-wrap items-center gap-2">
		<Button
			variant="solid"
			:label="__('Freeze batch')"
			:disabled="incomplete > 0"
			@click="showFreeze = true"
		/>
		<span v-if="incomplete > 0" class="text-p-sm text-ink-gray-6">
			{{ __('Available when all grading is done.') }}
		</span>
	</div>
	<div
		v-else
		class="flex flex-wrap items-end gap-2 rounded-6 bg-surface-blue-2 p-3 text-p-sm text-ink-gray-8"
		data-testid="batch-archive"
	>
		<div class="me-auto">
			<p>
				{{
					__(
						'This batch is frozen. Nothing in it can change; only its instructors still see it.'
					)
				}}
			</p>
			<p v-if="archive?.building">
				{{ __('Building its archive. You will be emailed when it is ready.') }}
			</p>
			<p v-else-if="archive?.ready">
				{{
					__('Its archive can be downloaded until {0}.').format(
						dayjs(archive.expires_on).format('ddd D MMM YYYY, HH:mm')
					)
				}}
			</p>
			<p v-else-if="archive?.error" class="text-ink-red-5">
				{{ __('The archive could not be built: {0}').format(archive.error) }}
			</p>
		</div>
		<template v-if="archive && !archive.building">
			<Button
				v-if="archive.ready"
				variant="solid"
				:label="__('Download archive')"
				@click="download"
			/>
			<template v-else>
				<FormControl
					v-model="format"
					type="select"
					:label="__('Archive format')"
					:options="formats"
					variant="outline"
				/>
				<Button
					:label="__('Build archive')"
					:loading="busy"
					@click="run(build)"
				/>
			</template>
		</template>
	</div>

	<Dialog v-model:open="showFreeze" :title="__('Freeze batch')">
		<div class="space-y-3 text-p-base text-ink-gray-8">
			<p>
				{{
					__(
						'Freezing is final and cannot be undone. Nothing in the batch can change after: no submissions, marks, settings, classes or discussions. Its learners and graders no longer see it, nor the work done in it.'
					)
				}}
			</p>
			<p>
				{{
					__(
						'You can then download its archive and delete the batch. The archive is built now, and emailed to you as a link that works for 24 hours.'
					)
				}}
			</p>
			<FormControl
				v-model="format"
				type="select"
				:label="__('Archive format')"
				:options="formats"
				variant="outline"
			/>
		</div>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button :label="__('Cancel')" @click="showFreeze = false" />
				<Button
					variant="solid"
					theme="red"
					:label="__('Freeze')"
					:loading="busy"
					@click="run(freeze)"
				/>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
// Fork: freezes a graded batch for good (lms/lms/frozen_batch.py) and builds its archive
// (lms/lms/batch_archive.py), around the workbook made here.
import { Button, Dialog, FormControl, toast } from 'frappe-ui'
import { computed, onUnmounted, ref, watch } from 'vue'
import { useFrappe, useFrappeGetCall } from '@/data'
import dayjs from '@/utils/dayjs'

const props = defineProps<{
	batch: string
	frozen: boolean
	/** Learners with work still to be graded. */
	incomplete: number
	buildWorkbook: () => Promise<ArrayBuffer>
}>()
const emit = defineEmits<{ frozen: [] }>()

interface Archive {
	building: boolean
	ready: boolean
	expires_on: string | null
	error: string | null
}
const state = useFrappeGetCall<{ message: Archive }>(
	() => (props.frozen ? 'lms.lms.batch_archive.get_archive' : null),
	() => ({ batch: props.batch })
)
const archive = computed(() => state.data.value?.message)
function download() {
	const params = new URLSearchParams({ batch: props.batch })
	window.location.href = `/api/method/lms.lms.batch_archive.download_archive?${params}`
}
let timer: ReturnType<typeof setTimeout> | undefined
watch(archive, (now) => {
	clearTimeout(timer)
	if (now?.building) timer = setTimeout(() => state.mutate(), 5000)
})
onUnmounted(() => clearTimeout(timer))

const formats = [
	{ label: 'ZIP (.zip)', value: 'zip' },
	{ label: 'Zstandard (.tar.zst)', value: 'zst' },
]
const format = ref('zip')
const showFreeze = ref(false)
const busy = ref(false)
const { call } = useFrappe()

async function run(action: () => Promise<void>) {
	busy.value = true
	try {
		await action()
	} catch (e: any) {
		toast.error(e.messages?.[0] || e.message || __('Something went wrong'))
	} finally {
		busy.value = false
	}
}
async function freeze() {
	await call.post('lms.lms.gradebook.freeze_batch', { batch: props.batch })
	showFreeze.value = false
	try {
		await build()
	} finally {
		emit('frozen')
	}
}
async function build() {
	const workbook = await base64(await props.buildWorkbook())
	await call.post('lms.lms.batch_archive.build_archive', {
		batch: props.batch,
		fmt: format.value,
		workbook,
	})
	await state.mutate()
}
function base64(bytes: ArrayBuffer): Promise<string> {
	return new Promise((resolve, reject) => {
		const reader = new FileReader()
		reader.onload = () => resolve(String(reader.result).split(',')[1])
		reader.onerror = () => reject(reader.error)
		reader.readAsDataURL(new Blob([bytes]))
	})
}
</script>
