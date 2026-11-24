<template>
	<Button size="sm" :label="__('Send message')" @click="open = true">
		<template #prefix>
			<span class="lucide-mail size-4" aria-hidden="true" />
		</template>
	</Button>
	<Dialog
		v-model:open="open"
		:title="__('Message {0}').format(name)"
		size="lg"
	>
		<div class="space-y-4 text-base">
			<FormControl
				v-model="subject"
				:label="__('Subject')"
				:required="true"
				variant="outline"
			/>
			<FormControl
				v-model="message"
				type="textarea"
				:rows="8"
				:label="__('Message')"
				:required="true"
				variant="outline"
			/>
			<p class="text-p-sm text-ink-gray-6">
				{{ __('Sent by email right away, with your name after it.') }}
			</p>
		</div>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button :label="__('Cancel')" @click="open = false" />
				<Button
					variant="solid"
					:label="__('Send')"
					:loading="sending"
					:disabled="!subject.trim() || !message.trim()"
					@click="send"
				/>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
// A plain-text email from the batch's staff to one student, from their sheet on the
// batch dashboard (lms/lms/student_message.py): sent at once, no daily limit.
import { Button, call, Dialog, FormControl, toast } from 'frappe-ui'
import { ref } from 'vue'

const props = defineProps<{
	batch: string
	enrollment: string
	name: string
}>()

const open = ref(false)
const sending = ref(false)
const subject = ref('')
const message = ref('')

async function send() {
	sending.value = true
	try {
		const result = await call('lms.lms.student_message.send_student_message', {
			batch: props.batch,
			enrollment: props.enrollment,
			subject: subject.value,
			message: message.value,
		})
		toast.success(__('Message sent to {0}').format(result.sent_to))
		subject.value = message.value = ''
		open.value = false
	} catch (e: any) {
		toast.error(e?.messages?.[0] || e?.message || __('Could not send the message'))
	} finally {
		sending.value = false
	}
}
</script>
