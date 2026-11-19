// pdf.js's annotation editor, fitted to a page it shares with a grading form.
//
// pdf.js assumes its editor is the whole page and that its own PDFViewer drives
// it. This subclass of its AnnotationEditorUIManager (4.10) keeps its keyboard,
// clipboard and drag-and-drop to the viewer, reports every edit, and can hand
// over a pen drawing that isn't finished yet.

// pdf.js's private parts have no types.
type Any = any // eslint-disable-line @typescript-eslint/no-explicit-any

interface Options {
	pdfjsLib: Any
	args: unknown[] // AnnotationEditorUIManager's own
	root: () => HTMLElement | null // the viewer
	editable: () => boolean
	onEdit: () => void // something to save changed
	// Sets each tool's colour and size: pdf.js keeps them once for all viewers.
	setDefaults: () => void
}

interface Stroke {
	line: ArrayLike<number>
	points: ArrayLike<number>
}

// The viewer whose tools' colours and sizes pdf.js holds now.
let active: Any = null
// The pen drawing under way: pdf.js keeps its strokes private until it ends, when
// another tool is picked or something else is clicked.
let drawing: { strokes: Stroke[]; empty: () => Any } | null = null

const TYPING =
	'input:not([type="range"]), textarea, select, [contenteditable]:not([contenteditable="false"])'

// Once: pdf.js's pen class, which it doesn't export, is shared by all viewers.
const patched = new WeakSet<object>()
function patchInk(Ink: Any) {
	if (!Ink || patched.has(Ink)) return
	patched.add(Ink)
	const create = Ink.createDrawerInstance
	Ink.createDrawerInstance = function (...args: unknown[]) {
		const draw = create.apply(this, args)
		const strokes: Stroke[] = [draw.getLastElement()]
		const empty = () => {
			const copy = create.apply(this, args)
			copy.removeLastElement()
			return copy
		}
		const { startNew, setLastElement, removeLastElement } = draw
		draw.startNew = (...a: unknown[]) => {
			const result = startNew.apply(draw, a)
			strokes.push(draw.getLastElement())
			return result
		}
		draw.setLastElement = (stroke: Stroke) => {
			strokes.push(stroke)
			return setLastElement.call(draw, stroke)
		}
		draw.removeLastElement = () => {
			strokes.pop()
			return removeLastElement.call(draw)
		}
		drawing = { strokes, empty }
		return draw
	}
	// A saved stroke takes its width from its own viewer's zoom: pdf.js would use
	// the zoom of the first viewer opened.
	const options = Ink.prototype.createDrawingOptions
	Ink.prototype.createDrawingOptions = function (data: unknown) {
		const shared = Ink._defaultDrawingOptions
		Ink._defaultDrawingOptions = new shared.constructor(this._uiManager.viewParameters)
		try {
			options.call(this, data)
		} finally {
			Ink._defaultDrawingOptions = shared
		}
	}
}

// pdf.js (4.10) draws a highlight on a rotated page where it would be on an
// upright one, when it's loaded or its page is built again.
function patchHighlight(Highlight: Any) {
	if (!Highlight || patched.has(Highlight)) return
	patched.add(Highlight)
	const turn = (editor: Any) => editor?.parent && editor.rotate(editor.parent.viewport.rotation)
	const { deserialize } = Highlight
	Highlight.deserialize = async function (data: Any, ...rest: unknown[]) {
		// A freehand one's line is saved unrotated, whatever it was drawn on.
		const editor = await deserialize.call(
			this,
			data.inkLists ? { ...data, rotation: 0 } : data,
			...rest,
		)
		turn(editor)
		return editor
	}
	for (const method of ['rebuild', 'setParent']) {
		const original = Highlight.prototype[method]
		Highlight.prototype[method] = function (...args: unknown[]) {
			original.apply(this, args)
			turn(this)
		}
	}
}

export function createEditorManager(options: Options): Any {
	const { pdfjsLib, args, root, editable, onEdit, setDefaults } = options
	const layers = new Set<Any>()
	let Ink: Any = null
	let session: Any = null // the layer being drawn on
	let finishing = false
	let justDrawn: Any = null // selected by pdf.js as its drawing ended, not by the user
	// Stands in while no page has a layer (all being redrawn).
	const noLayer = {
		div: document.createElement('div'),
		canCreateNewEmptyEditor: () => false,
		addNewEditor: () => {},
		endDrawingSession: () => null,
		hasTextLayer: () => false,
	}

	// Whether a key or clipboard event is the viewer's, not the page around it's.
	const ours = (e: Event) => {
		const el = e.target
		if (!(el instanceof Element) || el === document.body || el === document.documentElement)
			return active === manager
		if (!root()?.contains(el)) return false
		return !!el.closest('.annotationEditorLayer') || !el.closest(TYPING)
	}

	class EditorManager extends pdfjsLib.AnnotationEditorUIManager {
		registerEditorTypes(types: Any[]) {
			Ink = types.find((t) => t._type === 'ink')
			patchInk(Ink)
			patchHighlight(types.find((t) => t._type === 'highlight'))
			// No stamps: the viewer has no tool for them and can't save one.
			super.registerEditorTypes(types.filter((t) => t._type !== 'stamp'))
		}
		dragOver() {}
		drop() {}

		// Before a tool is used here: pdf.js's tools are set up for one viewer.
		claim() {
			if (active === this) return
			active?.finish()
			active = this
			this.unselectAll()
			if (Ink)
				Ink._defaultDrawingOptions = new Ink._defaultDrawingOptions.constructor(
					this.viewParameters,
				)
			setDefaults()
		}
		claimIfFree() {
			if (!active) this.claim()
		}

		addLayer(layer: Any) {
			layers.add(layer)
			super.addLayer(layer)
		}
		removeLayer(layer: Any) {
			layers.delete(layer)
			super.removeLayer(layer)
		}
		// pdf.js counts on one: its viewer always has the current page's.
		get currentLayer() {
			return session ?? super.currentLayer ?? layers.values().next().value ?? noLayer
		}
		// Before a page's layer goes: nothing on it stays open or selected.
		leaveLayer(layer: Any) {
			if (session === layer) layer.commitOrRemove()
			for (const editor of this.getEditors(layer.pageIndex)) {
				if (this.getActive() === editor) editor.commitOrRemove()
				if (this.isSelected(editor)) this.unselect(editor)
			}
		}

		setCurrentDrawingSession(layer: Any) {
			session = layer
			if (!layer) {
				drawing = null
				finishing = true
				queueMicrotask(() => (finishing = false))
			}
			super.setCurrentDrawingSession(layer)
		}
		setSelected(editor: Any) {
			justDrawn = finishing ? editor : null
			super.setSelected(editor)
		}
		// Ends what's still being drawn or typed, so it can be saved.
		finish() {
			session?.commitOrRemove()
			this.commitOrRemove()
		}
		// A colour or size picked for the next stroke is not for the last one.
		finishStroke() {
			session?.commitOrRemove()
			if (justDrawn && this.isSelected(justDrawn)) this.unselect(justDrawn)
			justDrawn = null
		}
		// The drawing under way, as pdf.js will save it once it ends.
		unfinished() {
			if (!session || !drawing?.strokes.length) return null
			const { scale, viewport, pageIndex } = session
			const { pageWidth, pageHeight, pageX, pageY } = viewport.rawDims
			const copy = drawing.empty()
			for (const { line, points } of drawing.strokes)
				copy.setLastElement({
					line: Float32Array.from(line),
					points: Float32Array.from(points),
				})
			const { lines, points, rect } = copy
				.getOutlines(pageWidth * scale, pageHeight * scale, scale, Ink._INNER_MARGIN)
				.serialize([pageX, pageY, pageWidth, pageHeight], false)
			const look = Ink._defaultDrawingOptions
			return {
				annotationType: Ink._editorType,
				color: Ink._colorManager.convert(look.stroke),
				opacity: look['stroke-opacity'],
				thickness: look['stroke-width'],
				paths: { lines, points },
				pageIndex,
				rect,
				rotation: viewport.rotation,
			}
		}

		// Everything pdf.js can undo is an edit; its own event reports only the first.
		addCommands(command: unknown) {
			super.addCommands(command)
			onEdit()
		}
		undo() {
			super.undo()
			onEdit()
		}
		redo() {
			super.redo()
			onEdit()
		}
		translateSelectedEditors(...a: unknown[]) {
			super.translateSelectedEditors(...a)
			onEdit()
		}

		keydown(e: KeyboardEvent) {
			if (!editable() || !ours(e)) return
			const key = e.key.toLowerCase()
			const undoes = (e.ctrlKey || e.metaKey) && !e.altKey && (key === 'z' || key === 'y')
			// pdf.js ignores keys with no tool of its own on (a comment can be undone
			// then too), and a capital Z (Caps Lock).
			if (!undoes || this.isEditorHandlingKeyboard) {
				if (this.getMode() !== pdfjsLib.AnnotationEditorType.NONE) super.keydown(e)
				return
			}
			e.preventDefault()
			if (key === 'y' || e.shiftKey) this.redo()
			else this.undo()
		}
		// Text picked on the page is the browser's to copy.
		copy(e: ClipboardEvent) {
			if (ours(e) && this.hasSelection && document.getSelection()?.isCollapsed !== false)
				super.copy(e)
		}
		cut(e: ClipboardEvent) {
			if (ours(e) && this.hasSelection) super.cut(e)
		}
		async paste(e: ClipboardEvent) {
			if (ours(e) && e.clipboardData?.types.includes('application/pdfjs'))
				await super.paste(e)
		}

		destroy() {
			if (active === this) active = null
			if (session) drawing = null
			super.destroy()
		}
	}
	const manager: Any = new (EditorManager as Any)(...args)
	return manager
}
