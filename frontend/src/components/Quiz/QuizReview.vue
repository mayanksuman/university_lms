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
				class="space-y-3 rounded-7 border border-outline-gray-2 p-4"
			>
				<div class="flex items-start gap-3">
					<span class="w-6 shrink-0 text-sm tabular-nums text-ink-gray-6">{{
						i + 1
					}}</span>
					<div
						class="min-w-0 flex-1 break-words text-p-base text-ink-gray-9 [&_img]:h-auto [&_img]:max-w-full"
						v-safe-html:rich="item.question"
					/>
					<span
						class="shrink-0 text-sm font-medium"
						:class="verdict(item).tone"
					>
						{{ verdict(item).label }}
						<span
							v-if="item.marks !== null"
							class="tabular-nums text-ink-gray-6"
						>
							· {{ __('{0} of {1}').format(item.marks, item.marks_out_of) }}
						</span>
					</span>
				</div>
				<div v-if="item.options.length" class="space-y-2 ps-9">
					<OptionRow
						v-for="(option, j) in item.options"
						:key="j"
						:letter="String.fromCharCode(65 + j)"
						:state="
							option.correct ? 'right' : option.chosen ? 'wrong' : 'faded'
						"
						:tag="
							option.chosen
								? __('Your answer')
								: option.correct
								? __('Correct answer')
								: undefined
						"
					>
						<span v-safe-html:rich="option.text" />
						<template v-if="option.explanation" #explanation>
							<span v-safe-html:rich="option.explanation" />
						</template>
					</OptionRow>
				</div>
				<dl v-else class="space-y-2 ps-9 text-p-base">
					<div>
						<dt class="text-sm text-ink-gray-6">{{ __('Your answer') }}</dt>
						<dd v-if="!item.answer" class="text-ink-gray-6">
							{{ __('Not answered') }}
						</dd>
						<dd
							v-else-if="item.type === 'Open Ended'"
							class="break-words text-ink-gray-9 [&_img]:h-auto [&_img]:max-w-full"
							v-safe-html:rich="item.answer"
						/>
						<dd v-else class="break-words text-ink-gray-9">
							{{ item.answer }}
						</dd>
					</div>
					<div v-if="item.accepted.length">
						<dt class="text-sm text-ink-gray-6">
							{{ __('Accepted answers') }}
						</dt>
						<dd class="break-words text-ink-green-7">
							{{ item.accepted.join(', ') }}
						</dd>
					</div>
				</dl>
			</li>
		</ol>
	</section>
</template>

<script setup lang="ts">
import OptionRow from '@/components/Assessment/OptionRow.vue'
import type { QuizReviewQuestion } from '@/types/quiz'

/** Fork: the answers of a graded quiz, returned once with the last attempt. */
defineProps<{ questions: QuizReviewQuestion[] }>()

const verdict = (item: QuizReviewQuestion) => {
	if (item.type === 'Open Ended')
		return { label: __('Graded by your instructor'), tone: 'text-ink-gray-6' }
	if (item.is_correct === null)
		return { label: __('Not answered'), tone: 'text-ink-gray-6' }
	return item.is_correct
		? { label: __('Correct'), tone: 'text-ink-green-7' }
		: { label: __('Incorrect'), tone: 'text-ink-red-6' }
}
</script>
