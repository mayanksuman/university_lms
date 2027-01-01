// Stands in for `@/data`: vi.mock('@/data', () => import('./helpers/fakeApi'))
import { computed, ref, toValue, watchEffect } from 'vue'

/** What each method answers now. */
export const answers: Record<string, unknown> = {}
/** Every request sent by a click, in order. */
export const posted: { method: string; params: any }[] = []

const ask = async (method: string, params?: unknown) => {
	posted.push({ method, params })
	return { message: answers[method] ?? null }
}

export const useFrappe = () => ({
	call: {
		post: ask,
		get: async (method: string) => ({ message: answers[method] ?? null }),
	},
})

export const useFrappePostCall = (method: string) => ({
	call: (params: unknown) => ask(method, params),
	loading: ref(false),
})

export const useFrappeGetCall = (method: any) => {
	const data = ref<any>()
	// Answered after setup, as a request is.
	const read = async () => {
		const name = toValue(method)
		await Promise.resolve()
		data.value = name ? { message: answers[name] ?? null } : undefined
	}
	watchEffect(() => void read())
	return {
		data,
		mutate: read,
		error: ref(null),
		isValidating: ref(false),
		isLoading: computed(() => false),
	}
}
