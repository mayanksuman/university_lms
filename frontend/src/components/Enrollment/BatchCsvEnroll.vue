<template>
	<FormShell :title="__('Enroll from CSV')" size="4xl" @close="emit('close')">
		<div class="space-y-4 text-base">
			<p class="text-p-sm text-ink-gray-7">
				{{
					__(
						'Anyone without an account gets one, and an email to set a password. A roll number in the file replaces the one on the account.'
					)
				}}
			</p>
			<div class="flex flex-wrap items-center gap-3">
				<Button
					:label="__('Download template')"
					@click="downloadCsv('enroll-learners.csv', [COLUMNS])"
				/>
				<input
					type="file"
					accept=".csv,text/csv"
					class="text-p-sm"
					:aria-label="__('Upload CSV')"
					:disabled="enrolling"
					@change="read"
				/>
			</div>
			<ErrorMessage :message="error" />
			<div v-if="rows.length" class="max-h-96 overflow-y-auto">
				<table class="w-full text-start text-p-sm text-ink-gray-8">
					<thead class="text-ink-gray-6">
						<tr>
							<th
								v-for="label in [...COLUMNS, 'Status']"
								:key="label"
								class="py-1 pe-3 text-start font-normal"
							>
								{{ __(label) }}
							</th>
						</tr>
					</thead>
					<tbody>
						<tr
							v-for="(row, i) in rows"
							:key="i"
							class="border-t border-outline-gray-1"
						>
							<td class="py-1.5 pe-3">{{ row.full_name }}</td>
							<td class="pe-3">{{ row.roll_number }}</td>
							<td class="break-all pe-3">{{ row.email }}</td>
							<td :class="row.failed && 'text-ink-red-7'">{{ row.status }}</td>
						</tr>
					</tbody>
				</table>
			</div>
		</div>
		<template v-if="waiting.length" #actions>
			<HeaderButton
				variant="solid"
				:loading="enrolling"
				:label="__('Enroll {0} learners').format(waiting.length)"
				@click="enroll"
			/>
		</template>
	</FormShell>
</template>

<script setup lang="ts">
import { Button, ErrorMessage } from 'frappe-ui'
import { computed, ref } from 'vue'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import { useFrappePostCall } from '@/data'
import type { FrappeError } from '@/data'
import { downloadCsv } from '@/utils/dashboard/export'
import { readCsv } from '@/utils/externalMarks'
import { resourceErrorMessage } from '@/utils/resource'

interface Row {
	full_name: string
	roll_number: string
	email: string
	status?: string
	failed?: boolean
}

const COLUMNS = ['Name', 'Roll Number', 'Email']

const props = defineProps<{ batch: string }>()
const emit = defineEmits<{ enrolled: []; close: [] }>()

const enrolling = ref(false)
const error = ref('')
const rows = ref<Row[]>([])
// A row that failed is tried again with the next click.
const waiting = computed(() =>
	rows.value.filter((row) => !row.status || row.failed)
)

async function read(event: Event): Promise<void> {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = ''
	if (!file) return
	const [header = [], ...lines] = readCsv(await file.text())
	const [name, roll, email] = COLUMNS.map((column) =>
		header.findIndex((cell) => cell.toLowerCase() === column.toLowerCase())
	)
	error.value = ''
	rows.value = []
	if (name < 0 || email < 0) {
		error.value = __(
			'The file needs the columns {0}, as in the template.'
		).format(COLUMNS.join(', '))
		return
	}
	rows.value = lines.map((cells) => ({
		full_name: cells[name] ?? '',
		roll_number: cells[roll] ?? '',
		email: cells[email] ?? '',
	}))
	if (!rows.value.length) error.value = __('The file has no learners.')
}

const { call: enrollLearner } = useFrappePostCall<{
	message: { replaced: string | null }
}>('lms.lms.batch_csv_enrollment.enroll_learner')

async function enroll(): Promise<void> {
	enrolling.value = true
	for (const row of [...waiting.value]) {
		const { full_name, roll_number, email } = row
		try {
			const { message } = await enrollLearner({
				batch: props.batch,
				full_name,
				roll_number,
				email,
			})
			row.failed = false
			row.status = message.replaced
				? __('Enrolled. Roll number was {0}').format(message.replaced)
				: __('Enrolled')
		} catch (e) {
			row.failed = true
			row.status = resourceErrorMessage(e as FrappeError, __('Error'))
		}
	}
	enrolling.value = false
	emit('enrolled')
}
</script>
