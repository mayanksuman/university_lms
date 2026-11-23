// BatchDetail offers its Gradebook tab to the batch's instructors only (the
// server's can_change_instructors). No Batch Evaluator sees it, tagged on the
// batch or not. Setup follows upstream's batchDetailDiscussionsTab.test.ts;
// kept apart from it (FORK_GUIDELINES.md, section 1).
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { defineComponent, h } from 'vue'

vi.stubGlobal('__', (text: string) => text)

const { batchResource, createResourceMock } = vi.hoisted(() => ({
	batchResource: {
		data: {} as Record<string, unknown>,
		loading: false,
		fetched: true,
		reload: vi.fn(),
		submit: vi.fn(),
	},
	createResourceMock: vi.fn(),
}))

vi.mock('frappe-ui', () => ({
	createResource: createResourceMock,
	usePageMeta: () => {},
	toast: { success: vi.fn(), error: vi.fn() },
	Badge: { template: `<span><slot /></span>` },
	Tooltip: { inheritAttrs: false, template: `<div><slot /></div>` },
	Button: {
		inheritAttrs: false,
		template: `<button v-bind="$attrs"><slot /></button>`,
	},
	Dropdown: {
		props: ['options', 'side'],
		template: `<div><slot :open="false" /></div>`,
	},
}))

vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ brand: { favicon: '' } }),
}))

const { inert } = vi.hoisted(() => ({
	inert: () => ({ default: { render: () => null } }),
}))
vi.mock('@/pages/Batches/components/AdminBatchDashboard.vue', inert)
vi.mock('@/pages/Batches/components/BatchDashboard.vue', inert)
vi.mock('@/pages/Batches/components/BatchGradebook.vue', inert)
vi.mock('@/pages/Batches/BatchOverview.vue', inert)
vi.mock('@/pages/Batches/components/LiveClass.vue', inert)
vi.mock('@/pages/Batches/components/Announcements.vue', inert)
vi.mock('@/pages/Batches/BatchForm.vue', inert)
vi.mock('@/components/Discussions.vue', inert)
vi.mock('@/components/SkeletonLoader.vue', inert)
vi.mock('@/pages/Batches/components/BatchHeaderActions.vue', inert)
vi.mock('@/components/InlineEdit/FormSaveButton.vue', inert)
vi.mock('@/components/StudentViewBar.vue', inert)
vi.mock('@/components/Dashboard/ExportAnalyticsDialog.vue', inert)
vi.mock('@/components/Dashboard/DashboardTabActions.vue', inert)
vi.mock('@/pages/NotFound.vue', inert)
// The batch form and its guards: the tab list needs none of them.
vi.mock('@/pages/Batches/composables/useBatchForm', () => ({
	useBatchForm: () => ({}),
}))
vi.mock('@/composables/useRecordForm', () => ({ unsavedChangesOf: () => ({}) }))
vi.mock('@/composables/useDirtyGuard', () => ({
	useUnsavedChangesGuard: () => {},
	confirmUnsavedChanges: async () => true,
}))
vi.mock('@/pages/Batches/composables/useBatchManage', () => ({
	useBatchManage: () => {},
}))
vi.mock('@/composables/useKeyboardShortcuts', () => ({
	useKeyboardShortcuts: () => {},
	saveShortcut: () => ({}),
}))
vi.mock('@/composables/useExamples', () => ({
	useExamples: () => ({ isExampleBatch: () => false }),
}))
vi.mock('@/components/ShortcutTooltip.vue', () => ({
	default: { template: `<div><slot /></div>` },
}))
vi.mock('@/components/HeaderButton.vue', () => ({
	default: { inheritAttrs: false, template: `<button v-bind="$attrs" />` },
}))

const captured = vi.hoisted(() => ({ tabs: [] as any[] }))

vi.mock('@/components/Layouts/pages/TabbedDetailPage.vue', async () => {
	const { defineComponent, watchEffect } = await import('vue')
	return {
		default: defineComponent({
			props: ['tabs', 'breadcrumbs', 'published', 'loading', 'doc', 'docProp'],
			setup(props: { tabs: any[] }) {
				watchEffect(() => {
					captured.tabs = props.tabs
				})
				return () => null
			},
		}),
	}
})

// @ts-expect-error a JS SFC has no generated types (TS7016).
import BatchDetail from '@/pages/Batches/BatchDetail.vue'

const gradebookShownTo = async (
	user: Record<string, unknown>,
	batch: Record<string, unknown>
) => {
	batchResource.data = { name: 'B1', title: 'Batch One', ...batch }
	const router = createRouter({
		history: createMemoryHistory(),
		routes: [
			{
				path: '/batches/:batchName',
				name: 'BatchDetail',
				component: BatchDetail,
				props: true,
			},
		],
	})
	router.push('/batches/B1')
	await router.isReady()
	mount(defineComponent({ render: () => h(RouterView) }), {
		global: {
			plugins: [router],
			provide: {
				$user: { data: { name: 'a@example.com', permissions: {}, ...user } },
			},
			mocks: { __: (text: string) => text },
		},
	})
	await flushPromises()
	return captured.tabs.find((tab: { key: string }) => tab.key === 'gradebook')
		?.when
}

describe("BatchDetail's Gradebook tab", () => {
	beforeEach(() => {
		createResourceMock.mockReset()
		createResourceMock.mockReturnValue(batchResource)
		captured.tabs = []
	})

	it("shows for the batch's instructor", async () => {
		expect(
			await gradebookShownTo(
				{ is_instructor: true },
				{ can_manage: true, can_change_instructors: true }
			)
		).toBe(true)
	})

	it("stays off for the batch's own TA", async () => {
		expect(
			await gradebookShownTo(
				{ is_evaluator: true },
				{ can_manage: true, can_change_instructors: false }
			)
		).toBe(false)
	})

	it('stays off for an evaluator by role alone', async () => {
		expect(
			await gradebookShownTo(
				{ is_evaluator: true },
				{ can_manage: false, can_change_instructors: false }
			)
		).toBe(false)
	})
})
