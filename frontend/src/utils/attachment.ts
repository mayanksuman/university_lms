// The lesson editor's Link File block (type "attachment"): a file learners download,
// never shown on the page (a book, a dataset, a ZIP of slides). Upload is the
// block that embeds a file instead.
//
// Any file type. Uploaded private and attached to the lesson like Upload's
// files, so get_lesson rewrites its URL to serve_resource and learners reach it
// only through can_access_lesson. Saving a lesson without the block deletes the
// file (lms/lms/lesson_links.py).
import { createApp, h } from 'vue'
import type { App } from 'vue'
import { Paperclip } from 'lucide-vue-next'
import AttachmentBlock from '@/components/AttachmentBlock.vue'
import { registerDirectives } from '@/directives'
import { liveConfig } from '@/utils/pdfUpload'
import translationPlugin from '../translation'
import { attachmentName } from '@/utils/attachmentFile'

export interface AttachmentData {
	file_url?: string
	file_name?: string
	file_size?: number
}

export class Attachment {
	data: AttachmentData
	readOnly: boolean
	config: Record<string, unknown>
	wrapper!: HTMLDivElement
	app: App | null = null

	constructor({
		data,
		config,
		readOnly,
	}: {
		data: AttachmentData
		api?: unknown
		config?: Record<string, unknown>
		readOnly: boolean
	}) {
		this.data = data || {}
		this.readOnly = readOnly
		// Reads the live upload context: the lesson's name arrives after its first save.
		this.config = liveConfig(config || {})
	}

	static get toolbox() {
		const app = createApp({
			render: () => h(Paperclip, { size: 18, strokeWidth: 1.5 }),
		})
		registerDirectives(app)
		const div = document.createElement('div')
		app.mount(div)
		const icon = div.innerHTML
		app.unmount()
		return { title: __('Link File'), icon }
	}

	static get isReadOnlySupported() {
		return true
	}

	render(): HTMLDivElement {
		this.wrapper = document.createElement('div')
		this.wrapper.className = 'not-prose my-4'
		this.mount()
		return this.wrapper
	}

	mount(): void {
		this.app?.unmount()
		this.app = createApp(AttachmentBlock, {
			file: this.data.file_url,
			fileName: this.data.file_name,
			fileSize: this.data.file_size,
			readOnly: this.readOnly,
			uploadContext: this.config,
			onUploaded: (file: AttachmentData) => {
				this.data = {
					file_url: file.file_url,
					file_name: file.file_name,
					file_size: file.file_size,
				}
				this.mount()
			},
		})
		registerDirectives(this.app)
		this.app.use(translationPlugin)
		this.app.mount(this.wrapper)
	}

	validate(saved: AttachmentData): boolean {
		return Boolean(saved.file_url)
	}

	save(): AttachmentData {
		return {
			file_url: this.data.file_url,
			file_name: attachmentName(this.data.file_url, this.data.file_name),
			file_size: this.data.file_size,
		}
	}

	destroy(): void {
		this.app?.unmount()
		this.app = null
	}
}
