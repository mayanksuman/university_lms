<template>
	<Dialog
		v-model:open="open"
		:title="__('Phone for attendance: {0}').format(student?.member_name ?? '')"
		size="sm"
	>
		<div v-if="phone" class="space-y-3 text-base" data-testid="student-phone">
			<template v-if="phone.status === 'Pending'">
				<p class="text-p-sm text-ink-gray-7">
					{{
						__(
							'A phone registered {0} is waiting. Check it is theirs, then type the code it shows. It replaces any phone approved before.',
						).format(dayjs(phone.pending_since).format('DD MMM, HH:mm'))
					}}
				</p>
				<FormControl
					v-model="code"
					type="text"
					:placeholder="__('Code on phone')"
					:aria-label="__('Code shown on the phone')"
					@keydown.enter="approve"
				/>
			</template>
			<p
				v-else-if="phone.status === 'Active'"
				class="text-p-sm text-ink-gray-7"
			>
				{{
					__(
						'Their phone is approved. Revoke it if it is lost or not theirs: they then need another phone approved before they can mark attendance.',
					)
				}}
			</p>
			<p v-else class="text-p-sm text-ink-gray-7">
				{{
					__(
						'No approved phone. Their next phone waits for your approval here.',
					)
				}}
			</p>
			<p class="text-p-sm text-ink-gray-6">
				{{
					__(
						"A phone is the student's account's: this applies in all their batches.",
					)
				}}
			</p>
		</div>
		<template #actions>
			<div class="flex flex-wrap justify-end gap-2">
				<template v-if="phone?.status === 'Pending'">
					<Button :loading="busy" @click="revoke(phone.pending!)">
						{{ __('Reject') }}
					</Button>
					<Button variant="solid" :loading="busy" @click="approve">
						{{ __('Approve') }}
					</Button>
				</template>
				<Button
					v-else-if="phone?.active"
					theme="red"
					variant="solid"
					:loading="busy"
					@click="revoke(phone.active)"
				>
					{{ __('Revoke phone') }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
// A student's phone for QR attendance (lms/lms/minute_paper.py), opened from the batch
// dashboard's student list: approve a waiting phone by typing the code it shows (seen in
// person), reject it, or revoke the approved one. Batch instructors only, like the column.
import { Button, call, Dialog, FormControl, toast } from 'frappe-ui'
import { computed, inject, ref, watch } from 'vue'
import type { BatchStudentRow } from '@/types'

const props = defineProps<{ student: BatchStudentRow | null }>()
const emit = defineEmits<{ changed: [] }>()
const open = defineModel<boolean>('open', { default: false })
const dayjs = inject<any>('$dayjs')

const phone = computed(() => props.student?.phone ?? null)
const code = ref('')
const busy = ref(false)

watch(open, (isOpen) => isOpen && (code.value = ''))

const errorText = (e: any, fallback: string) =>
	e?.messages?.[0] || e?.message || fallback

async function send(
	method: string,
	params: Record<string, string>,
	done: string,
) {
	busy.value = true
	try {
		await call(`lms.lms.minute_paper.${method}`, params)
		toast.success(done)
		open.value = false
		emit('changed')
	} catch (e) {
		toast.error(errorText(e, __('Could not change the phone')))
	} finally {
		busy.value = false
	}
}

const approve = () =>
	send(
		'device_approve',
		{ device: phone.value!.pending!, code: code.value },
		__('Phone approved'),
	)

const revoke = (device: string) =>
	send(
		'device_revoke',
		{ device },
		phone.value?.status === 'Pending'
			? __('Phone rejected')
			: __('Phone revoked'),
	)
</script>
