<template>
	<RadioGroup
		:modelValue="type"
		:label="__('Type of class')"
		orientation="horizontal"
		@update:modelValue="choose"
	>
		<Radio value="NewLiveClass" :label="__('Online')" />
		<Radio value="NewOfflineClass" :label="__('Offline')" />
	</RadioGroup>
</template>

<script setup lang="ts">
// Fork: the switch between upstream's form for an online class and the offline one.
import { Radio, RadioGroup } from 'frappe-ui'
import { useRoute, useRouter } from 'vue-router'
import {
	batchRouteLocation,
	type BatchRouteName,
} from '@/composables/useBatchForms'

const props = defineProps<{ type: BatchRouteName; batchName: string }>()
const route = useRoute()
const router = useRouter()

// Replaces the entry, so closing the form still returns to the page behind it.
const choose = (type: unknown) =>
	type !== props.type &&
	router.replace(
		batchRouteLocation(type as BatchRouteName, props.batchName, route.hash)
	)
</script>
