<template>
	<div class="flex items-center gap-x-2" @click.stop>
		<template v-if="cls.conferencing_provider === 'Offline'">
			<template v-if="!manages">
				<span class="lucide-map-pin size-4" aria-hidden="true" />
				<span>{{ __('Offline') }}</span>
			</template>
			<OfflineAttendanceButton
				v-else
				:live-class="cls.name"
				:title="cls.title"
				@saved="emit('changed')"
			/>
		</template>
		<template v-if="manages">
			<Button
				class="ms-auto"
				size="sm"
				variant="ghost"
				icon="lucide-pencil"
				:aria-label="__('Edit {0}').format(cls.title)"
				@click="edit"
			/>
			<Button
				v-if="!ended && !cls.attendees"
				size="sm"
				variant="ghost"
				icon="lucide-trash-2"
				:aria-label="__('Remove {0}').format(cls.title)"
				@click="removing = true"
			/>
		</template>
		<Dialog
			v-model:open="removing"
			:title="__('Remove this class?')"
			:message="
				__('{0} will be removed for everyone in this batch.').format(cls.title)
			"
			size="sm"
			:actions="[
				{
					label: __('Remove'),
					variant: 'solid',
					theme: 'red',
					onClick: remove,
				},
			]"
		/>
	</div>
</template>

<script setup lang="ts">
// Fork: on a class's card, what whoever runs the batch's classes can do with it.
import { Button, Dialog, toast } from 'frappe-ui'
import { defineAsyncComponent, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { openFormRoute } from '@/composables/useFormRoute'
import { useFrappe } from '@/data'
import { resourceErrorMessage } from '@/utils/resource'

const OfflineAttendanceButton = defineAsyncComponent(
	() => import('@/components/Attendance/OfflineAttendanceButton.vue')
)

const props = defineProps<{
	cls: {
		name: string
		title: string
		batch_name: string
		attendees: number
		conferencing_provider: string
	}
	manages: boolean
	ended: boolean
}>()
const emit = defineEmits<{ changed: [] }>()

const route = useRoute()
const router = useRouter()
const { call } = useFrappe()
const removing = ref(false)

const edit = () =>
	openFormRoute(router, {
		name: 'EditLiveClass',
		params: { batchName: props.cls.batch_name, liveClassName: props.cls.name },
		hash: route.hash,
	})

async function remove({ close }: { close: () => void }) {
	try {
		await call.post('frappe.client.delete', {
			doctype: 'LMS Live Class',
			name: props.cls.name,
		})
	} catch (error) {
		toast.error(resourceErrorMessage(error, __('Could not remove the class')))
		return
	}
	close()
	toast.success(__('Class removed'))
	emit('changed')
}
</script>
