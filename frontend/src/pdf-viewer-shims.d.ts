// PdfViewer.vue (this fork's PDF viewer) is a plain-JS SFC like upstream's
// PdfBlock.vue; see js-sfc-shims.d.ts. Kept in its own file so that upstream
// file stays untouched.
declare module '@/components/PdfViewer.vue' {
	import type { Component } from 'vue'
	const component: Component
	export default component
}
