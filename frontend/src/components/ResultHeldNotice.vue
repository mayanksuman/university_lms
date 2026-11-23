<template>
	<div
		data-testid="result-held"
		class="flex items-start gap-x-2 rounded-6 bg-surface-gray-2 p-2.5"
	>
		<span
			class="lucide-hourglass mt-0.5 size-3.5 shrink-0 text-ink-gray-6"
			aria-hidden="true"
		/>
		<p class="text-p-sm text-ink-gray-7">
			{{
				__(
					'Your marks will appear here once every submission from your batch has been graded.',
				)
			}}
		</p>
	</div>
</template>
