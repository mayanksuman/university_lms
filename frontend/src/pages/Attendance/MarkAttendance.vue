<template>
	<div class="mx-auto max-w-md space-y-5 p-5 text-base text-ink-gray-8">
		<h1 class="text-xl font-semibold text-ink-gray-9">
			{{ __('Mark attendance') }}
		</h1>

		<div v-if="!installed" class="space-y-2" data-testid="install-steps">
			<p>
				{{
					__('Attendance is marked in the installed app, not in a browser tab.')
				}}
			</p>
			<p>
				{{ __('iPhone: tap Share, then Add to Home Screen.') }}
				{{ __('Android: open the browser menu, then Install app.') }}
			</p>
			<p>{{ __('Then open the app from your home screen.') }}</p>
		</div>

		<p v-else-if="loading">{{ __('Loading…') }}</p>

		<p v-else-if="!state.enrolled">
			{{ __("Only a batch's students can mark attendance.") }}
		</p>

		<div v-else-if="!state.status" class="space-y-3">
			<p>
				{{
					state.first_phone
						? __(
								'Set up this phone for attendance. As your first phone, it is accepted at once.'
						  )
						: __(
								'Set up this phone for attendance. Your instructor will approve it in class.'
						  )
				}}
			</p>
			<Button variant="solid" :loading="busy" @click="register(false)">
				{{ __('Set up this phone') }}
			</Button>
		</div>

		<div
			v-else-if="state.status === 'Pending'"
			class="space-y-2"
			data-testid="pending"
		>
			<p>
				{{
					__(
						"This phone is waiting for your instructor's approval. Show them this code:"
					)
				}}
			</p>
			<p class="text-3xl font-semibold tracking-widest text-ink-gray-9">
				{{ state.code }}
			</p>
			<Button :loading="busy" @click="load">{{ __('Check again') }}</Button>
		</div>

		<div v-else-if="state.status === 'Revoked'" class="space-y-3">
			<p>
				{{
					__(
						'This phone is no longer registered. Register it again or use your approved phone.'
					)
				}}
			</p>
			<Button :loading="busy" @click="register(true)">{{
				__('Register again')
			}}</Button>
		</div>

		<p
			v-else-if="confirmation"
			class="font-medium text-ink-green-8"
			data-testid="confirmation"
		>
			{{ confirmation }}
		</p>

		<form v-else-if="paper" class="space-y-4" @submit.prevent="submit">
			<p class="text-p-sm text-ink-gray-6">{{ paper.title }}</p>
			<div v-for="field in fields" :key="field.key" class="space-y-1">
				<FormControl
					:modelValue="answers[field.key]"
					type="textarea"
					:label="field.label"
					:required="field.required"
					:rows="3"
					@update:modelValue="(value: string) => setAnswer(field.key, value)"
				/>
				<div class="flex justify-between text-p-sm text-ink-gray-6">
					<span>{{ field.note }}</span>
					<span>{{
						__('{0} / {1} words').format(words(answers[field.key]), MAX_WORDS)
					}}</span>
				</div>
				<p v-if="trimmed[field.key]" class="text-p-sm text-ink-amber-5">
					{{ __('Trimmed to {0} words').format(MAX_WORDS) }}
				</p>
			</div>
			<div class="flex gap-2">
				<Button type="submit" variant="solid" :loading="busy">{{
					__('Mark attendance')
				}}</Button>
				<!-- After "scan again": a new code, the answers kept. -->
				<Button :disabled="busy" @click="photo?.click()">{{
					__('Scan again')
				}}</Button>
			</div>
		</form>

		<div v-else class="space-y-3">
			<p v-if="!open.length">{{ __('No class is taking attendance now.') }}</p>
			<template v-else>
				<p>{{ __('Take a photo of the code on the projector.') }}</p>
				<Button variant="solid" :loading="busy" @click="photo?.click()">
					{{ __('Scan code') }}
				</Button>
			</template>
		</div>

		<input
			ref="photo"
			type="file"
			accept="image/*"
			capture="environment"
			class="hidden"
			:aria-label="__('Scan code')"
			@change="scan"
		/>
		<p v-if="error" class="text-ink-red-5" role="alert">{{ error }}</p>
		<Button v-if="retry" @click="send">{{ __('Try again') }}</Button>
	</div>
</template>

<script setup lang="ts">
// Fork: the student's side of QR attendance (lms/lms/minute_paper.py): set up the phone, take a
// photo of the projected code, write the minute paper when it is asked for, submit.
import { Button, FormControl } from 'frappe-ui'
import { computed, inject, onMounted, reactive, ref } from 'vue'
import { attendanceCall } from '@/utils/attendanceCall'
import { resourceErrorMessage } from '@/utils/resource'
import {
	isInstalledApp,
	loadDevice,
	registerDevice,
	type Device,
	type Signed,
} from '@/utils/attendanceDevice'
import { prepareReader, readCode } from '@/utils/attendanceScan'
import { redirectToLogin } from '@/utils/login'
import { sessionStore } from '@/stores/session'

const MAX_WORDS = 128
const MAX_CHARS = 1500

type Key = 'clearest' | 'muddiest' | 'feedback'

const user = inject<any>('$user')
const dayjs = inject<any>('$dayjs')
const installed = isInstalledApp()
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const retry = ref(false)
const state = ref<any>({})
const open = ref<any[]>([])
const confirmation = ref('')
const paper = ref<any>(null)
const photo = ref<HTMLInputElement | null>(null)
const answers = reactive<Record<Key, string>>({
	clearest: '',
	muddiest: '',
	feedback: '',
})
const trimmed = reactive<Record<Key, boolean>>({
	clearest: false,
	muddiest: false,
	feedback: false,
})
let device: Device | null = null
let pending: { signed: Signed; feedback: string } | null = null

const fields = computed(() => [
	{
		key: 'clearest' as Key,
		label: __("What was the clearest point in today's class?"),
		required: true,
		note: '',
	},
	{
		key: 'muddiest' as Key,
		label: __("What was the muddiest point in today's class?"),
		required: true,
		note: '',
	},
	{
		key: 'feedback' as Key,
		label: __('Any feedback?'),
		required: false,
		note: __(
			'Saved with your name. Your instructor sees feedback without names.'
		),
	},
])

const words = (text: string) => (text.match(/\S+/g) || []).length

/** At most MAX_WORDS runs of non-whitespace and MAX_CHARS characters, as the server checks. */
function limit(text: string): [string, boolean] {
	let cut = false
	const re = /\S+/g
	let count = 0
	let match
	while ((match = re.exec(text))) {
		if (++count > MAX_WORDS) {
			text = text.slice(0, match.index).trimEnd()
			cut = true
			break
		}
	}
	if (text.length > MAX_CHARS) {
		text = text.slice(0, MAX_CHARS)
		cut = true
	}
	return [text, cut]
}

function setAnswer(key: Key, value: string) {
	const [text, cut] = limit(value || '')
	answers[key] = text
	trimmed[key] = cut
}

function confirm(result: any, already = false) {
	const when = [
		result.title,
		dayjs(result.date).format('DD MMM YYYY'),
		dayjs(result.at).format('HH:mm'),
	].join(', ')
	confirmation.value = already
		? __('Already marked present: {0}.').format(when)
		: __('Attendance marked: {0}.').format(when)
}

async function load() {
	busy.value = true
	error.value = ''
	try {
		device = await loadDevice()
		state.value = await attendanceCall('minute_paper.device_mine', {
			key_id: device?.keyId,
		})
		if (state.value.status === 'Active') {
			open.value = await attendanceCall('minute_paper.attendance_my_open')
			// Already present in every open class: say so, and don't open the camera.
			if (open.value.length && open.value.every((c) => c.present))
				confirm(open.value[0].confirmation, true)
		}
	} catch (e) {
		error.value = resourceErrorMessage(e, __('Could not load your attendance.'))
	} finally {
		loading.value = false
		busy.value = false
	}
}

async function register(fresh: boolean) {
	busy.value = true
	error.value = ''
	try {
		prepareReader()
		await registerDevice(user.data.name, fresh)
		await load()
	} catch (e) {
		error.value = resourceErrorMessage(e, __('Could not set up this phone.'))
	} finally {
		busy.value = false
	}
}

async function scan(event: Event) {
	const input = event.target as HTMLInputElement
	const file = input.files?.[0]
	input.value = '' // the same photo again fires change again
	if (!file || !device) return
	busy.value = true
	error.value = ''
	try {
		const code = await readCode(file)
		if (!code) {
			error.value = __('No code found, take the photo again.')
			photo.value?.click()
			return
		}
		const begun: any = await attendanceCall('minute_paper.paper_begin', {
			code,
			key_id: device.keyId,
		})
		if (begun.marked) return confirm(begun, true)
		if (!begun.minute_paper) {
			paper.value = begun
			answers.clearest = answers.muddiest = answers.feedback = ''
			await submit()
		} else {
			paper.value = begun // answers typed before a re-scan are kept
		}
	} catch (e) {
		error.value = resourceErrorMessage(e, __('Could not read the code.'))
	} finally {
		busy.value = false
	}
}

async function submit() {
	if (!device || !paper.value) return
	busy.value = true
	try {
		pending = {
			signed: await device.sign([
				'lms-attendance/paper/v1',
				paper.value.live_class,
				user.data.name,
				paper.value.nonce,
				answers.clearest,
				answers.muddiest,
			]),
			feedback: answers.feedback,
		}
		await send()
	} finally {
		busy.value = false
	}
}

/** Send the signed paper; a lost answer is retried with the same signed message. */
async function send() {
	if (!pending || !device) return
	error.value = ''
	retry.value = false
	try {
		const result = await attendanceCall('minute_paper.paper_submit', {
			...pending.signed,
			feedback: pending.feedback,
			key_id: device.keyId,
		})
		pending = null
		paper.value = null
		confirm(result)
	} catch (e: any) {
		if (e?.messages?.length) {
			error.value = resourceErrorMessage(e, '')
		} else {
			error.value = __("Couldn't reach the server.")
			retry.value = true
		}
	}
}

onMounted(() => {
	// A guest who opens the link logs in first, then comes back here.
	if (!sessionStore().isLoggedIn) return redirectToLogin()
	if (installed) load()
	else loading.value = false
})
</script>
