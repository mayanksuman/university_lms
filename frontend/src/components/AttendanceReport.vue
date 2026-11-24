<template>
	<div class="space-y-4 text-base" data-testid="attendance-report">
		<p v-if="!report" class="text-p-sm text-ink-gray-6">{{ __('Loading…') }}</p>
		<template v-else>
			<div class="flex items-center justify-between">
				<span class="text-ink-gray-7">
					{{
						__('{0} of {1} present · {2} papers').format(
							present,
							report.students.length,
							papers.length,
						)
					}}
				</span>
				<Button @click="download">
					<template #prefix
						><span class="lucide-download size-4" aria-hidden="true"
					/></template>
					{{ __('CSV') }}
				</Button>
			</div>

			<section v-if="cloud.length" class="space-y-1">
				<h3 class="font-medium text-ink-gray-9">{{ __('Muddiest points') }}</h3>
				<p
					class="flex flex-wrap items-baseline gap-x-3 gap-y-1"
					data-testid="word-cloud"
				>
					<span
						v-for="[word, count] in cloud"
						:key="word"
						class="text-ink-gray-8"
						:style="{ fontSize: `${0.8 + (1.4 * count) / cloud[0][1]}rem` }"
						:title="__('{0} times').format(count)"
					>
						{{ word }}
					</span>
				</p>
			</section>

			<section class="space-y-1">
				<h3 class="font-medium text-ink-gray-9">{{ __('Papers') }}</h3>
				<div
					class="max-h-80 overflow-y-auto rounded-6 border border-outline-gray-2"
				>
					<table class="w-full text-start">
						<thead
							class="sticky top-0 bg-surface-gray-2 text-xs text-ink-gray-6"
						>
							<tr>
								<th scope="col" class="px-3 py-2 text-start font-medium">
									{{ __('Roll No.') }}
								</th>
								<th scope="col" class="px-3 py-2 text-start font-medium">
									{{ __('Name') }}
								</th>
								<th scope="col" class="px-3 py-2 text-start font-medium">
									{{ __('Clearest') }}
								</th>
								<th scope="col" class="px-3 py-2 text-start font-medium">
									{{ __('Muddiest') }}
								</th>
							</tr>
						</thead>
						<tbody>
							<tr
								v-for="s in papers"
								:key="s.member"
								class="border-t border-outline-gray-1 align-top"
							>
								<td class="px-3 py-2 text-ink-gray-7">
									{{ s.roll_number || '—' }}
								</td>
								<td class="px-3 py-2 text-ink-gray-9">{{ s.member_name }}</td>
								<td class="whitespace-pre-wrap px-3 py-2">{{ s.clearest }}</td>
								<td class="whitespace-pre-wrap px-3 py-2">{{ s.muddiest }}</td>
							</tr>
							<tr v-if="!papers.length">
								<td
									colspan="4"
									class="px-3 py-6 text-center text-p-sm text-ink-gray-6"
								>
									{{ __('No papers yet.') }}
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>

			<section class="space-y-1">
				<h3 class="font-medium text-ink-gray-9">
					{{ __('Feedback, without names') }}
				</h3>
				<ul v-if="report.feedback.length" class="list-disc space-y-1 ps-5">
					<li
						v-for="(text, i) in report.feedback"
						:key="i"
						class="whitespace-pre-wrap"
					>
						{{ text }}
					</li>
				</ul>
				<p v-else class="text-p-sm text-ink-gray-6">
					{{
						__(
							'Feedback is shown, without names, once at least 5 students have given it.',
						)
					}}
				</p>
			</section>
		</template>
	</div>
</template>

<script setup lang="ts">
// An offline class's report (lms.lms.minute_paper.report): attendance by roll number, the
// named papers with a word cloud of the muddiest points, and the feedback without names.
import { Button, call, toast } from 'frappe-ui'
import { computed, onMounted, ref } from 'vue'

const props = defineProps<{ liveClass: string }>()
const report = ref<any>(null)

// Words too common to say anything about what was muddy.
const STOP = new Set(
	'the a an and or of to in on for is it was what how why that this with i me my we be are not no about from as at by can do does did when which who'.split(
		' ',
	),
)

const present = computed(
	() => report.value.students.filter((s: any) => s.present).length,
)
const papers = computed(() =>
	report.value.students.filter((s: any) => s.clearest),
)

const cloud = computed<[string, number][]>(() => {
	const counts = new Map<string, number>()
	for (const s of papers.value)
		for (const word of (s.muddiest || '')
			.toLowerCase()
			.match(/[\p{L}\p{N}]+/gu) || [])
			if (word.length > 2 && !STOP.has(word))
				counts.set(word, (counts.get(word) || 0) + 1)
	return [...counts].sort((a, b) => b[1] - a[1]).slice(0, 40)
})

/** A CSV cell, quoted, and kept from running as a spreadsheet formula. */
function cell(value: unknown) {
	let text = value == null ? '' : String(value)
	if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`
	return `"${text.replace(/"/g, '""')}"`
}

function download() {
	const rows = [
		[
			__('Roll No.'),
			__('Name'),
			__('Present'),
			__('Marked by'),
			__('Clearest'),
			__('Muddiest'),
		],
		...report.value.students.map((s: any) => [
			s.roll_number,
			s.member_name,
			s.present ? __('Yes') : __('No'),
			s.source,
			s.clearest,
			s.muddiest,
		]),
	]
	const csv = '﻿' + rows.map((r) => r.map(cell).join(',')).join('\r\n') + '\r\n'
	const url = URL.createObjectURL(
		new Blob([csv], { type: 'text/csv;charset=utf-8' }),
	)
	const a = document.createElement('a')
	a.href = url
	a.download = `${report.value.title} ${report.value.date} attendance.csv`
	document.body.appendChild(a)
	a.click()
	a.remove()
	URL.revokeObjectURL(url)
}

onMounted(async () => {
	try {
		report.value = await call('lms.lms.minute_paper.report', {
			live_class: props.liveClass,
		})
	} catch (e: any) {
		toast.error(e?.messages?.[0] || __('Could not load the report'))
	}
})
</script>
