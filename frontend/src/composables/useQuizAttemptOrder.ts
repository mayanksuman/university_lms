// Server-drawn shuffle order for one quiz attempt: the question order and each
// MCQ's option order. Drawn by lms.lms.quiz_shuffle.start_quiz_attempt when the
// quiz loads (the server keeps it and stores it on the LMS Quiz Submission),
// cached in localStorage so a mid-attempt reload keeps the same layout, and
// dropped on submit and on retake so the next attempt draws a fresh order.
//
// A composable in its own file that follows the quiz through watchers, so
// Quiz.vue (a busy upstream file) only creates it and asks it for the order.
import { ref, watch } from 'vue'
import { createResource } from 'frappe-ui'

export interface AttemptOrder {
	seed: number | null
	question_order: string[]
	option_orders: Record<string, number[]>
}

export const quizAttemptOrderStorageKey = (
	userName: string | null | undefined,
	quizName: string | null | undefined
): string => `lms:quiz-attempt-order:${userName || 'guest'}:${quizName || ''}`

interface Options {
	quizName: () => string | null | undefined
	userName: () => string | null | undefined
	shuffles: () => boolean
	// Quiz.vue's populateQuestions: runs once the order is known.
	populate: () => void
	// The submission result: set when an attempt is submitted, cleared on retake.
	submitted: () => unknown
}

export function useQuizAttemptOrder(options: Options) {
	const attemptOrder = ref<AttemptOrder | null>(null)
	// The server refused an order: Quiz.vue falls back to its own shuffle.
	const failed = ref(false)

	const storageKey = () =>
		quizAttemptOrderStorageKey(options.userName(), options.quizName())

	const read = (): AttemptOrder | null => {
		try {
			const raw = localStorage.getItem(storageKey())
			return raw ? (JSON.parse(raw) as AttemptOrder) : null
		} catch {
			return null
		}
	}

	// Storage full or disabled: the attempt still works, it just loses its
	// order across reloads. Not worth failing the quiz for.
	const clear = (): void => {
		try {
			localStorage.removeItem(storageKey())
		} catch {
			// See above.
		}
	}

	const resource = createResource<AttemptOrder>({
		url: 'lms.lms.quiz_shuffle.start_quiz_attempt',
		method: 'POST',
		makeParams() {
			return { quiz: options.quizName() }
		},
		onSuccess(data: AttemptOrder) {
			attemptOrder.value = data
			failed.value = false
			try {
				localStorage.setItem(storageKey(), JSON.stringify(data))
			} catch {
				// See clear().
			}
			options.populate()
		},
		onError() {
			attemptOrder.value = null
			failed.value = true
			options.populate()
		},
	})

	const draw = (): void => {
		if (!options.shuffles()) {
			options.populate()
			return
		}
		failed.value = false
		resource.submit()
	}

	// The quiz loaded: replay a cached order (a mid-attempt reload must show
	// what the learner saw before), else draw a new one.
	const begin = (): void => {
		const cached = read()
		attemptOrder.value = cached
		if (cached) options.populate()
		else draw()
	}

	watch(
		() => options.quizName(),
		(name) => {
			if (name) begin()
		},
		{ immediate: true }
	)

	// Submitted: a reload or later visit must draw a new order. Retake (the
	// result is cleared): draw a fresh order, not the one just submitted. A
	// reset with nothing submitted (Quiz.vue resets on load) keeps the order.
	watch(
		() => Boolean(options.submitted()),
		(isSubmitted, wasSubmitted) => {
			if (isSubmitted && !wasSubmitted) clear()
			if (!isSubmitted && wasSubmitted) {
				attemptOrder.value = null
				draw()
			}
		}
	)

	return {
		attemptOrder,

		// The shuffled questions. Empty while the order is on its way (Start is
		// gated on the question count, so nobody starts an unrecorded order);
		// the caller's own shuffle if the server refused one.
		order<T extends { question?: string }>(rows: T[], fallback: (rows: T[]) => T[]): T[] {
			if (failed.value) return fallback([...rows])
			const order = attemptOrder.value?.question_order
			if (!attemptOrder.value) return []
			if (!order?.length) return rows
			const byName = new Map(rows.map((row) => [row.question, row]))
			return order.map((name) => byName.get(name)).filter((row): row is T => !!row)
		},

		// Option slots (1-indexed) of a question in display order; 1..max when
		// the attempt has no order for it. Empty slots are skipped by the caller.
		slots(question: string | null | undefined, max: number): number[] {
			const recorded = question ? attemptOrder.value?.option_orders?.[question] : null
			if (recorded?.length) return recorded
			return Array.from({ length: max }, (_, i) => i + 1)
		},
	}
}
