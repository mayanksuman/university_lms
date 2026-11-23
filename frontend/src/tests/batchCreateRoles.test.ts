// Who may create a batch (fork): Moderators and Course Creators, not Batch
// Evaluators. The server's DocPerm (lms_batch.json) is the real gate; this is the
// page's matching UX gate. Kept apart from upstream tests (FORK_GUIDELINES.md).
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'

vi.mock('@/components/InlineEdit/DraftPage.vue', () => ({
	default: defineComponent({
		props: ['canCreate'],
		setup: (props) => () =>
			h('div', { 'data-can-create': String(props.canCreate) }),
	}),
}))
vi.mock('@/pages/Batches/BatchOverview.vue', () => ({
	default: defineComponent({ render: () => h('div') }),
}))
vi.mock('@/pages/Batches/composables/useBatchDraft', async () => {
	const { ref } = await import('vue')
	return { useBatchDraft: () => ({ doc: ref({ title: '' }) }) }
})
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { data: { primary_currency: 'INR' } } }),
}))

import NewBatchPage from '@/pages/Batches/NewBatchPage.vue'

const canCreateAs = (user: Record<string, unknown>) =>
	mount(NewBatchPage, {
		global: { provide: { $user: { data: { name: 'u@x', ...user } } } },
	})
		.get('[data-can-create]')
		.attributes('data-can-create')

describe('who may create a batch', () => {
	it.each([
		[{ is_instructor: true }, 'true'],
		[{ is_moderator: true }, 'true'],
		[{ is_evaluator: true }, 'false'],
	])('%o may create: %s', (user, allowed) => {
		expect(canCreateAs(user)).toBe(allowed)
	})
})
