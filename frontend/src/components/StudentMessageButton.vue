<template>
	<Button
		size="sm"
		icon-left="lucide-mail"
		:label="__('Send message')"
		@click="open = true"
	/>
	<Dialog v-model:open="open" :title="__('Message {0}').format(name)" size="lg">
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
// Fork: a plain-text message to one student (lms/lms/student_message.py).
import { Button, Dialog, FormControl, toast } from 'frappe-ui'
import { ref } from 'vue'
import { useFrappePostCall } from '@/data'
import { resourceErrorMessage } from '@/utils/resource'

const props = defineProps<{
	batch: string
	enrollment: string
	name: string
}>()

const open = ref(false)
const subject = ref('')
const message = ref('')
const { call, loading: sending } = useFrappePostCall(
	'lms.lms.student_message.send_student_message'
)

async function send() {
	try {
		const { message: result } = await call({
			batch: props.batch,
			enrollment: props.enrollment,
			subject: subject.value,
			message: message.value,
		})
		toast.success(__('Message sent to {0}').format(result.sent_to))
		subject.value = message.value = ''
		open.value = false
	} catch (error) {
		toast.error(resourceErrorMessage(error, __('Could not send the message')))
	}
}
</script>
