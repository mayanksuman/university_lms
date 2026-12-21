<template>
	<section
		data-testid="quiz-review"
		class="space-y-4 border-t border-outline-gray-1 pt-4"
	>
		<div class="space-y-1">
			<h3 class="text-base font-semibold text-ink-gray-9">
				{{ __('Review of your last attempt') }}
			</h3>
			<p class="text-p-sm text-ink-gray-6">
				{{
					__(
						"This review is shown only now. Once you leave this page you won't see it again."
					)
				}}
			</p>
		</div>
		<ol class="space-y-4">
			<li
				v-for="(item, i) in questions"
				:key="i"
				data-testid="quiz-review-question"
				class="space-y-3 rounded-7 border border-outline-gray-2 p-4"
			>
				<div class="flex items-start gap-3">
					<span class="w-6 shrink-0 text-sm tabular-nums text-ink-gray-6">
						{{ i + 1 }}
					</span>
					<div
						class="min-w-0 flex-1 break-words text-p-base text-ink-gray-9 [&_img]:h-auto [&_img]:max-w-full"
						v-safe-html:rich="item.question"
					/>
					<span
						class="flex shrink-0 items-center gap-1.5 text-sm font-medium"
						:class="verdict(item).tone"
					>
						<span
							:class="verdict(item).icon"
							class="size-4"
							aria-hidden="true"
						/>
						{{ verdict(item).label }}
						<span
							v-if="item.marks !== null && item.marks !== undefined"
							class="tabular-nums text-ink-gray-6"
						>
							· {{ __('{0} of {1}').format(item.marks, item.marks_out_of) }}
						</span>
					</span>
				</div>

				<div v-if="item.options" class="space-y-2 ps-9">
					<OptionRow
						v-for="(option, j) in item.options"
						:key="j"
						:letter="String.fromCharCode(65 + j)"
						:state="optionState(option)"
						:tag="optionTag(option)"
					>
						<span v-safe-html:rich="option.text" />
						<template v-if="option.explanation" #explanation>
							<span v-safe-html:rich="option.explanation" />
						</template>
					</OptionRow>
				</div>

				<div v-else class="space-y-2 ps-9 text-p-base">
					<div>
						<div class="text-sm text-ink-gray-6">{{ __('Your answer') }}</div>
						<div
							v-if="item.answer"
							class="break-words text-ink-gray-9"
							v-safe-html:rich="item.answer"
						/>
						<div v-else class="text-ink-gray-6">{{ __('Not answered') }}</div>
					</div>
					<div v-if="item.accepted?.length">
						<div class="text-sm text-ink-gray-6">
							{{ __('Accepted answers') }}
						</div>
						<div class="break-words text-ink-green-7">
							{{ item.accepted.join(', ') }}
						</div>
					</div>
				</div>
			</li>
		</ol>
	</section>
</template>

<script setup lang="ts">
import OptionRow from '@/components/Assessment/OptionRow.vue'
import type { QuizReviewOption, QuizReviewQuestion } from '@/types/quiz'

/**
 * The review submit_quiz returns once, with the learner's last attempt at a quiz that
 * shows answers (lms/lms/quiz_review.py): their answers, which were right, the correct
 * options and the explanations. Nothing loads it again.
 */
defineProps<{ questions: QuizReviewQuestion[] }>()

const verdict = (item: QuizReviewQuestion) => {
	if (item.type === 'Open Ended')
		return {
			label: __('Graded by your instructor'),
			icon: 'lucide-hourglass',
			tone: 'text-ink-gray-6',
		}
	if (item.is_correct === true)
		return {
			label: __('Correct'),
			icon: 'lucide-check',
			tone: 'text-ink-green-7',
		}
	if (item.is_correct === false)
		return { label: __('Incorrect'), icon: 'lucide-x', tone: 'text-ink-red-6' }
	return {
		label: __('Not answered'),
		icon: 'lucide-minus',
		tone: 'text-ink-gray-6',
	}
}

const optionState = (option: QuizReviewOption) => {
	if (option.correct) return 'right'
	if (option.chosen) return 'wrong'
	return 'faded'
}

const optionTag = (option: QuizReviewOption) => {
	if (option.chosen) return __('Your answer')
	if (option.correct) return __('Correct answer')
	return undefined
}
</script>
