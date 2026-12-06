// The borders beside an archive's file tree and grading column drag to any width.
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PaneResizer from '@/components/PaneResizer.vue'

const mountResizer = (grows: 'left' | 'right', width = 0.16) => {
	const wrapper = mount(PaneResizer, {
		props: {
			label: 'Resize',
			grows,
			modelValue: width,
			'onUpdate:modelValue': (v: number) => wrapper.setProps({ modelValue: v }),
		},
	})
	return wrapper
}
const widthOf = (wrapper: ReturnType<typeof mountResizer>) =>
	wrapper.props('modelValue') as number

const drag = async (
	wrapper: ReturnType<typeof mountResizer>,
	from: number,
	to: number,
) => {
	const el = wrapper.get('[role="separator"]')
	el.element.dispatchEvent(new MouseEvent('pointerdown', { clientX: from }))
	el.element.dispatchEvent(new MouseEvent('pointermove', { clientX: to }))
	el.element.dispatchEvent(new MouseEvent('pointerup'))
	await wrapper.vm.$nextTick()
}

describe('PaneResizer', () => {
	it('widens a pane on its left as the border moves right, with no 20% cap', async () => {
		window.innerWidth = 1000
		const wrapper = mountResizer('right')
		await drag(wrapper, 300, 600)
		expect(widthOf(wrapper)).toBeCloseTo(0.46)
	})

	it('widens a pane on its right as the border moves left', async () => {
		window.innerWidth = 1000
		const wrapper = mountResizer('left')
		await drag(wrapper, 800, 700)
		expect(widthOf(wrapper)).toBeCloseTo(0.26)
	})

	it('moves 1% per arrow key, never below nothing', async () => {
		const wrapper = mountResizer('right', 0.005)
		const el = wrapper.get('[role="separator"]')
		await el.trigger('keydown', { key: 'ArrowRight' })
		expect(widthOf(wrapper)).toBeCloseTo(0.015)
		await el.trigger('keydown', { key: 'ArrowLeft' })
		await el.trigger('keydown', { key: 'ArrowLeft' })
		expect(widthOf(wrapper)).toBe(0)
	})
})
