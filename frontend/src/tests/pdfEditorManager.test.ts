// pdf.js listens to the whole page; the grading form beside the PDF must not feel it.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createEditorManager } from '@/utils/pdfEditorManager'

const base = {
	keydown: vi.fn(),
	copy: vi.fn(),
	paste: vi.fn(),
	undo: vi.fn(),
	types: vi.fn(),
}
class Base {
	mode = 15
	hasSelection = true
	isEditorHandlingKeyboard = false
	keydown(e: Event) {
		base.keydown(e)
	}
	copy(e: Event) {
		base.copy(e)
	}
	paste(e: Event) {
		base.paste(e)
	}
	undo() {
		base.undo()
	}
	registerEditorTypes(types: unknown[]) {
		base.types(types)
	}
	getMode() {
		return this.mode
	}
	unselectAll() {}
	commitOrRemove() {}
	addCommands() {}
}

describe('createEditorManager', () => {
	const onEdit = vi.fn()
	let manager: any
	const on = (selector: string, event: Event) => {
		const target = document.querySelector(selector)!
		for (const name of ['keydown', 'copy', 'paste'])
			target.addEventListener(name, (e) => manager[name](e), { once: true })
		target.dispatchEvent(event)
		return event
	}
	const key = (k: string, init = {}) =>
		new KeyboardEvent('keydown', { key: k, cancelable: true, ...init })

	beforeEach(() => {
		vi.clearAllMocks()
		document.body.innerHTML = `<div id="form" contenteditable="true"></div>
			<div id="viewer"><textarea></textarea>
			<div class="annotationEditorLayer"><div id="mark"></div></div></div>`
		manager = createEditorManager({
			pdfjsLib: {
				AnnotationEditorUIManager: Base,
				AnnotationEditorType: { NONE: 0 },
			},
			args: [],
			root: () => document.querySelector('#viewer'),
			editable: () => true,
			onEdit,
			setDefaults: () => {},
			toolbar: (editor) => ({ for: editor }),
		})
	})

	it("leaves the page's and a comment's own keys and clipboard alone", () => {
		for (const place of ['#form', 'textarea']) {
			on(place, key('Backspace'))
			on(place, key('z', { ctrlKey: true }))
			on(place, new Event('copy'))
			on(place, new Event('paste'))
		}
		for (const spy of Object.values(base)) expect(spy).not.toHaveBeenCalled()
	})

	it('takes the keys pressed on an annotation', () => {
		on('#mark', key('Delete'))
		expect(base.keydown).toHaveBeenCalledTimes(1)
	})

	it('undoes once, with Caps Lock on or no tool picked', () => {
		on('#mark', key('Z', { ctrlKey: true }))
		manager.mode = 0
		on('#mark', key('z', { ctrlKey: true }))
		expect(base.undo).toHaveBeenCalledTimes(2)
		expect(base.keydown).not.toHaveBeenCalled()
		expect(onEdit).toHaveBeenCalledTimes(2)
	})

	it('reports every edit, and offers pdf.js no stamps', () => {
		manager.addCommands({})
		manager.addCommands({})
		expect(onEdit).toHaveBeenCalledTimes(2)
		class Text {
			static _type = 'freetext'
			_uiManager = manager
		}
		manager.registerEditorTypes([Text, { _type: 'stamp' }])
		expect(base.types).toHaveBeenCalledWith([Text])
		const text: any = new Text()
		expect(text.toolbarButtons).toEqual([['colorPicker', { for: text }]])
	})
})
