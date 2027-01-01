<!-- fork: before a learner works on an assessment that is in several of their batches, asks
     which batch it is for (lms/lms/submission_batch.py). The answer is the page's ?batch=,
     which every request from it sends; the page reloads, so nothing was asked without it. -->
<template>
	<slot v-if="ready" />
	<div
		v-else-if="choices.length"
		data-testid="ask-batch"
		class="m-5 rounded-7 border border-outline-gray-2 p-5 text-p-base text-ink-gray-8"
	>
		<p>
			{{ __('This is in more than one of your batches. Which one is it for?') }}
		</p>
		<div class="mt-3 flex flex-wrap gap-2">
			<Button
				v-for="batch in choices"
				:key="batch.name"
				:label="batch.title"
				@click="choose(batch.name)"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { Button } from 'frappe-ui'
import { useFrappe } from '@/data'
import { submissionBatch } from '@/utils/submissionBatch'

const props = defineProps<{
	doctype: 'LMS Quiz' | 'LMS Assignment' | 'LMS Programming Exercise'
	// Empty for work handed in already: it has its batch.
	name?: string
}>()

type Choice = { name: string; title: string }

const { call } = useFrappe()
const ready = ref(!props.name)
const choices = ref<Choice[]>([])

const ask = async (): Promise<void> => {
	// If this fails, the server still refuses work that doesn't say its batch.
	const found = await call
		.get<{ message: Choice[] }>(
			'lms.lms.submission_batch.get_batches_to_choose',
			{ doctype: props.doctype, name: props.name }
		)
		.catch(() => null)
	choices.value = found?.message || []
	const told = submissionBatch()
	ready.value =
		!choices.value.length || choices.value.some(({ name }) => name === told)
}
if (!ready.value) void ask()

const choose = (batch: string): void => {
	const url = new URL(window.location.href)
	url.searchParams.set('batch', batch)
	window.location.assign(url.href)
}
</script>
