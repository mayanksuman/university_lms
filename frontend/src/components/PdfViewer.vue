<template>
	<div
		ref="rootEl"
		class="pdf-block mb-4"
		:class="{ 'pdf-block--fullscreen': isFullscreen }"
		@keydown="onViewerKey"
	>
		<div class="pdf-toolbar">
			<div class="pdf-toolbar-group">
				<button
					type="button"
					class="pdf-btn"
					:class="{ 'pdf-btn--active': showOutline }"
					:disabled="loading || !!error || !outline.length"
					:aria-label="showOutline ? 'Hide bookmarks' : 'Show bookmarks'"
					:aria-pressed="showOutline"
					:title="
						outline.length
							? showOutline
								? 'Hide bookmarks'
								: 'Show bookmarks'
							: 'This PDF has no bookmarks'
					"
					@click="togglePanel('outline')"
				>
					<BookMarked :size="16" :stroke-width="1.5" />
				</button>
				<button
					type="button"
					class="pdf-btn"
					:class="{ 'pdf-btn--active': showSearch }"
					:disabled="loading || !!error"
					:aria-label="showSearch ? __('Hide search') : __('Search')"
					:aria-pressed="showSearch"
					:title="showSearch ? __('Hide search') : __('Search')"
					@click="togglePanel('search')"
				>
					<Search :size="16" :stroke-width="1.5" />
				</button>
				<button
					type="button"
					class="pdf-btn"
					:disabled="loading || !!error || currentPage <= 1"
					:aria-label="__('Previous page')"
					@click="goToPage(currentPage - 1)"
				>
					<ChevronLeft :size="18" :stroke-width="1.5" class="rtl:rotate-180" />
				</button>
				<form
					v-if="editingPage"
					class="pdf-page-indicator"
					@submit.prevent="commitPageInput"
				>
					<input
						ref="pageInputEl"
						v-model="pageInput"
						class="pdf-page-input"
						type="number"
						min="1"
						:max="numPages"
						inputmode="numeric"
						aria-label="Go to page"
						@keydown.esc.prevent="cancelPageInput"
						@blur="cancelPageInput"
					/>
					<span>/ {{ numPages }}</span>
				</form>
				<button
					v-else
					type="button"
					class="pdf-page-indicator pdf-page-indicator--jump"
					:disabled="!numPages"
					:title="numPages ? 'Go to page' : undefined"
					:aria-label="
						numPages
							? `Page ${currentPage} of ${numPages}. Go to page`
							: undefined
					"
					@click="startPageInput"
				>
					{{ numPages ? currentPage + ' / ' + numPages : '-' }}
				</button>
				<button
					type="button"
					class="pdf-btn"
					:disabled="loading || !!error || currentPage >= numPages"
					:aria-label="__('Next page')"
					@click="goToPage(currentPage + 1)"
				>
					<ChevronRight :size="18" :stroke-width="1.5" class="rtl:rotate-180" />
				</button>
			</div>
			<div
				v-if="toolsVisible"
				class="pdf-toolbar-group"
				role="group"
				:aria-label="__('Annotation tools')"
			>
				<button
					type="button"
					class="pdf-btn"
					:class="{ 'pdf-btn--active': tool === 'laser' }"
					:disabled="loading || !!error"
					:aria-label="__('Laser pointer')"
					:aria-pressed="tool === 'laser'"
					:title="__('Laser pointer') + ' (L)'"
					@click="selectTool('laser')"
				>
					<Pointer :size="16" :stroke-width="1.5" />
				</button>
				<!-- The pen, highlight and text tools are pdf.js's own annotation
				     editors. Their edits are stored in the document's annotationStorage;
				     from the host's point of view they are one opaque JSON payload. -->
				<!-- Hovering (or focusing) a tool shows its colours: a colour starts the
				     tool with it; the tool itself starts with the colour last used. -->
				<div
					v-if="editable"
					class="pdf-tool"
					@mouseenter="colorMenuFor = 'ink'"
					@mouseleave="colorMenuFor = null"
					@focusin="colorMenuFor = 'ink'"
					@focusout="
						(e) =>
							!e.currentTarget.contains(e.relatedTarget) && (colorMenuFor = null)
					"
				>
					<button
						type="button"
						class="pdf-btn"
						:class="{ 'pdf-btn--active': editorMode === 'ink' }"
						:disabled="loading || !!error || !editorReady"
						:aria-label="__('Pen')"
						:aria-pressed="editorMode === 'ink'"
						aria-haspopup="true"
						:aria-expanded="colorMenuFor === 'ink'"
						:title="__('Pen') + ' (P)'"
						@click="selectEditorMode('ink')"
					>
						<Pen :size="16" :stroke-width="1.5" />
					</button>
					<div
						v-if="colorMenuFor === 'ink' && editorReady && !loading && !error"
						class="pdf-color-menu"
						role="group"
						:aria-label="__('Pen colours')"
					>
						<button
							v-for="c in EDITOR_COLORS"
							:key="c.value"
							v-bind="swatch('ink', c)"
							:aria-label="__(c.label)"
							:title="__(c.label)"
						></button>
						<label class="pdf-size" :title="__('Pen thickness')">
							<input
								type="range"
								:min="SIZES.ink.min"
								:max="SIZES.ink.max"
								:value="editorSizes.ink"
								:aria-label="__('Pen thickness')"
								@input="setEditorSize('ink', Number($event.target.value))"
							/>
							<span aria-hidden="true">{{ editorSizes.ink }}</span>
						</label>
						<label class="pdf-size" :title="__('Pen opacity')">
							<input
								type="range"
								:min="SIZES.inkOpacity.min"
								:max="SIZES.inkOpacity.max"
								:value="editorSizes.inkOpacity"
								:aria-label="__('Pen opacity')"
								@input="setEditorSize('inkOpacity', Number($event.target.value))"
							/>
							<span aria-hidden="true">{{ editorSizes.inkOpacity }}%</span>
						</label>
					</div>
				</div>
				<div
					v-if="editable"
					class="pdf-tool"
					@mouseenter="colorMenuFor = 'highlight'"
					@mouseleave="colorMenuFor = null"
					@focusin="colorMenuFor = 'highlight'"
					@focusout="
						(e) =>
							!e.currentTarget.contains(e.relatedTarget) && (colorMenuFor = null)
					"
				>
					<button
						type="button"
						class="pdf-btn"
						:class="{ 'pdf-btn--active': editorMode === 'highlight' }"
						:disabled="loading || !!error || !editorReady"
						:aria-label="__('Highlight')"
						:aria-pressed="editorMode === 'highlight'"
						aria-haspopup="true"
						:aria-expanded="colorMenuFor === 'highlight'"
						:title="__('Highlight') + ' (H)'"
						@click="selectEditorMode('highlight')"
					>
						<Highlighter :size="16" :stroke-width="1.5" />
					</button>
					<div
						v-if="colorMenuFor === 'highlight' && editorReady && !loading && !error"
						class="pdf-color-menu"
						role="group"
						:aria-label="__('Highlight colours')"
					>
						<button
							v-for="c in HIGHLIGHT_COLORS"
							:key="c.value"
							v-bind="swatch('highlight', c)"
							:aria-label="__(c.label)"
							:title="__(c.label)"
						></button>
					</div>
				</div>
				<div
					v-if="editable"
					class="pdf-tool"
					@mouseenter="colorMenuFor = 'freetext'"
					@mouseleave="colorMenuFor = null"
					@focusin="colorMenuFor = 'freetext'"
					@focusout="
						(e) =>
							!e.currentTarget.contains(e.relatedTarget) && (colorMenuFor = null)
					"
				>
					<button
						type="button"
						class="pdf-btn"
						:class="{ 'pdf-btn--active': editorMode === 'freetext' }"
						:disabled="loading || !!error || !editorReady"
						:aria-label="__('Text')"
						:aria-pressed="editorMode === 'freetext'"
						aria-haspopup="true"
						:aria-expanded="colorMenuFor === 'freetext'"
						:title="__('Text') + ' (T)'"
						@click="selectEditorMode('freetext')"
					>
						<Type :size="16" :stroke-width="1.5" />
					</button>
					<div
						v-if="colorMenuFor === 'freetext' && editorReady && !loading && !error"
						class="pdf-color-menu"
						role="group"
						:aria-label="__('Text colours')"
					>
						<button
							v-for="c in EDITOR_COLORS"
							:key="c.value"
							v-bind="swatch('freetext', c)"
							:aria-label="__(c.label)"
							:title="__(c.label)"
						></button>
						<label class="pdf-size" :title="__('Text size')">
							<input
								type="range"
								:min="SIZES.freetext.min"
								:max="SIZES.freetext.max"
								:value="editorSizes.freetext"
								:aria-label="__('Text size')"
								@input="setEditorSize('freetext', Number($event.target.value))"
							/>
							<span aria-hidden="true">{{ editorSizes.freetext }}</span>
						</label>
					</div>
				</div>
				<button
					v-if="editable"
					type="button"
					class="pdf-btn"
					:class="{ 'pdf-btn--active': editorMode === 'comment' }"
					:disabled="loading || !!error || !editorReady"
					:aria-label="__('Comment')"
					:aria-pressed="editorMode === 'comment'"
					:title="__('Comment')"
					@click="selectEditorMode('comment')"
				>
					<MessageSquare :size="16" :stroke-width="1.5" />
				</button>
				<button
					v-if="editable"
					type="button"
					class="pdf-btn"
					:disabled="!canUndo"
					@mousedown.prevent
					:aria-label="__('Undo')"
					:title="__('Undo') + ' (Ctrl+Z)'"
					@click="editorUndo"
				>
					<Undo2 :size="16" :stroke-width="1.5" />
				</button>
				<button
					v-if="editable"
					type="button"
					class="pdf-btn"
					:disabled="!canRedo"
					@mousedown.prevent
					:aria-label="__('Redo')"
					:title="__('Redo') + ' (Ctrl+Y)'"
					@click="editorRedo"
				>
					<Redo2 :size="16" :stroke-width="1.5" />
				</button>
				<!-- Autosave toggle. Hidden when persistence is 'disabled' (the host
				     doesn't want writes at all: lesson defaults) and shown as a
				     non-interactive indicator when 'forced'. -->
				<button
					v-if="autosaveVisible"
					type="button"
					class="pdf-btn"
					:class="{ 'pdf-btn--active': autosave }"
					:disabled="loading || !!error || autosaveLocked"
					:aria-label="
						autosave ? __('Autosave on') : __('Autosave off')
					"
					:aria-pressed="autosave"
					:title="
						autosaveLocked
							? __('Autosave is always on for this document')
							: autosave
								? __('Autosave on — click to turn off')
								: __('Autosave off — click to turn on')
					"
					@click="toggleAutosave"
				>
					<SaveAll v-if="autosave" :size="16" :stroke-width="1.5" />
					<Save v-else :size="16" :stroke-width="1.5" />
				</button>
			</div>
			<div class="pdf-toolbar-group">
				<!-- A course component's package: browse the files the PDF links to. -->
				<button
					v-if="pkg"
					type="button"
					class="pdf-btn"
					:aria-label="__('Package files')"
					:title="__('Package files')"
					@click="openPackage({ kind: 'folder', path: '', dest: null })"
				>
					<FolderOpen :size="16" :stroke-width="1.5" />
				</button>
				<button
					type="button"
					class="pdf-btn"
					:disabled="loading || !!error"
					:aria-label="__('Zoom out')"
					@click="zoomOut"
				>
					<ZoomOut :size="18" :stroke-width="1.5" />
				</button>
				<button
					type="button"
					class="pdf-btn"
					:disabled="loading || !!error"
					:aria-label="isFullscreen ? __('Fit page') : __('Fit width')"
					@click="fit"
				>
					<Maximize2 :size="16" :stroke-width="1.5" />
				</button>
				<button
					type="button"
					class="pdf-btn"
					:disabled="loading || !!error"
					:aria-label="__('Zoom in')"
					@click="zoomIn"
				>
					<ZoomIn :size="18" :stroke-width="1.5" />
				</button>
				<button
					type="button"
					class="pdf-btn"
					:disabled="loading || !!error"
					:aria-label="isFullscreen ? 'Exit full screen' : 'Full screen'"
					:title="isFullscreen ? 'Exit full screen (Esc)' : 'Full screen'"
					@click="toggleFullscreen"
				>
					<Shrink v-if="isFullscreen" :size="16" :stroke-width="1.5" />
					<Expand v-else :size="16" :stroke-width="1.5" />
				</button>
				<!-- Download the PDF with the viewer's own annotations baked in
				     (pdf.js's saveDocument()). Shown whenever annotations may exist;
				     a learner viewing their graded submission reaches it here too. -->
				<button
					v-if="downloadAnnotatedVisible"
					type="button"
					class="pdf-btn"
					:disabled="loading || !!error || downloadingAnnotated"
					:aria-label="__('Download annotated copy')"
					:title="__('Download annotated copy')"
					@click="downloadAnnotated"
				>
					<Download
						v-if="!downloadingAnnotated"
						:size="16"
						:stroke-width="1.5"
					/>
					<Loader2 v-else :size="16" :stroke-width="1.5" class="pdf-spin" />
				</button>
				<a
					class="pdf-btn"
					:href="safeUrl(file)"
					v-external
					:aria-label="__('Open in new tab')"
				>
					<ExternalLink
						:size="16"
						:stroke-width="1.5"
						class="rtl:-scale-x-100"
					/>
				</a>
			</div>
		</div>

		<div class="pdf-body">
			<nav v-if="showOutline" class="pdf-toc" aria-label="Bookmarks">
				<div
					v-for="item in visibleOutline"
					:key="item.id"
					class="pdf-toc-item"
					:class="{ 'pdf-toc-item--active': item.id === activeOutlineId }"
					:style="{ paddingInlineStart: 4 + item.depth * 14 + 'px' }"
				>
					<button
						v-if="item.hasChildren"
						type="button"
						class="pdf-toc-twisty"
						:aria-label="expandedOutline.has(item.id) ? 'Collapse' : 'Expand'"
						:aria-expanded="expandedOutline.has(item.id)"
						@click="toggleOutlineItem(item.id)"
					>
						<ChevronDown
							v-if="expandedOutline.has(item.id)"
							:size="14"
							:stroke-width="1.5"
						/>
						<ChevronRight v-else :size="14" :stroke-width="1.5" />
					</button>
					<span v-else class="pdf-toc-twisty" />
					<button
						type="button"
						class="pdf-toc-link"
						:disabled="item.page == null"
						:title="item.title"
						@click="openOutlineItem(item)"
					>
						{{ item.title }}
					</button>
				</div>
			</nav>
			<section v-if="showSearch" class="pdf-toc" :aria-label="__('Search')">
				<form class="pdf-search-form" role="search" @submit.prevent="runSearch">
					<input
						ref="searchInputEl"
						v-model="searchQuery"
						type="search"
						class="pdf-search-input"
						:placeholder="__('Search in document')"
						:aria-label="__('Search in document')"
						@keydown.esc="togglePanel('search')"
					/>
				</form>
				<p class="pdf-search-status" aria-live="polite">{{ searchStatus }}</p>
				<button
					v-for="(hit, n) in searchResults"
					:key="n"
					type="button"
					class="pdf-toc-link pdf-search-hit"
					:class="{ 'pdf-search-hit--active': hit.page === currentPage }"
					@click="openPage(hit.page)"
				>
					<span class="pdf-search-page">{{ __('Page {0}').format(hit.page) }}</span>
					{{ hit.before }}<mark>{{ hit.match }}</mark>{{ hit.after }}
				</button>
			</section>
			<div
				ref="scrollEl"
				tabindex="-1"
				class="pdf-scroll"
				@pointerdown.capture="claimTools"
				@dragstart="(e) => editorMode !== 'none' && e.preventDefault()"
				:class="{
					'pdf-scroll--opening': opening,
					'pdf-scroll--drawing': !['none', 'highlight'].includes(editorMode),
				}"
				@scroll.passive="scheduleUpdate"
			>
				<!-- Laid out but hidden until it stands at the page it opens at. -->
				<div v-if="opening && !loading && !error" class="pdf-status pdf-status--over">
					<Loader2 :size="20" :stroke-width="1.5" class="pdf-spin" />
					<span>Loading PDF…</span>
				</div>
				<div v-if="loading" class="pdf-status">
					<Loader2 :size="20" :stroke-width="1.5" class="pdf-spin" />
					<span>Loading PDF…</span>
				</div>
				<div v-else-if="error" class="pdf-status pdf-error">
					<span>{{ error }}</span>
					<a class="pdf-fallback-link" :href="safeUrl(file)" v-external>
						Open the PDF in a new tab
					</a>
				</div>
				<div
					v-for="(meta, i) in pageMeta"
					v-else
					:key="i"
					:ref="(el) => setPageEl(el, i)"
					class="pdf-page"
					:style="{
						width: Math.floor(meta.width * scale) + 'px',
						height: Math.floor(meta.height * scale) + 'px',
					}"
					@pointerdown="onLaserDown($event, i)"
					@pointermove="onLaserMove($event, i)"
					@pointerup="onLaserUp($event, i)"
					@pointerleave="onLaserLeave($event, i)"
					@click="addComment($event, i)"
				>
					<!-- canvasWrapper: pdf.js places drawn ink and highlights by it. -->
					<div
						class="pdf-canvas-wrapper canvasWrapper"
						:ref="(el) => setCanvasWrapperEl(el, i)"
					>
						<canvas :ref="(el) => setCanvasEl(el, i)"></canvas>
					</div>
					<!-- Laser pointer overlay. Stays PdfViewer-owned (not a pdf.js
					     annotation): the laser is a presenter gesture, not persistent ink. -->
					<svg
						v-if="laser.page === i"
						class="pdf-laser"
						:viewBox="`0 0 1 ${meta.height / meta.width}`"
						preserveAspectRatio="none"
						aria-hidden="true"
					>
						<polyline
							v-if="laser.trail.length > 1"
							:points="laser.trail.map((t) => `${t[0]},${t[1]}`).join(' ')"
							:stroke-width="LASER_TRAIL_WIDTH"
							class="pdf-laser-trail"
						/>
						<circle
							:cx="laser.x"
							:cy="laser.y"
							:r="LASER_RADIUS"
							class="pdf-laser-dot"
						/>
					</svg>
					<template v-for="c in comments" :key="c.id">
						<template v-if="c.pageIndex === i">
							<button
								type="button"
								class="pdf-comment-pin"
								:style="{ left: c.x * 100 + '%', top: c.y * 100 + '%' }"
								:aria-label="__('Comment')"
								:aria-expanded="openComment === c.id"
								:title="c.text"
								@click.stop="openComment = openComment === c.id ? null : c.id"
								@pointerdown.stop
							>
								<MessageSquare :size="14" :stroke-width="2" />
							</button>
							<div
								v-if="openComment === c.id"
								class="pdf-comment"
								:class="{ 'pdf-comment--left': c.x > 0.6 }"
								:style="{ left: c.x * 100 + '%', top: c.y * 100 + '%' }"
								@click.stop
								@pointerdown.stop
							>
								<p class="pdf-comment-author">
									<span v-if="c.author">{{ c.author }}</span>
									<time :datetime="commentDate(c).toISOString()">
										{{ commentTime.format(commentDate(c)) }}
									</time>
								</p>
								<template v-if="editable">
									<textarea
										v-model="c.text"
										class="pdf-comment-text"
										rows="3"
										:aria-label="__('Comment')"
										:placeholder="__('Add a comment')"
										@vue:mounted="({ el }) => el.focus()"
										@input="editComment(c)"
									></textarea>
									<div class="pdf-comment-actions">
										<button
											type="button"
											class="pdf-comment-action"
											@click="removeComment(c)"
										>
											{{ __('Delete') }}
										</button>
										<button
											type="button"
											class="pdf-comment-action"
											@click="closeComment"
										>
											{{ __('Done') }}
										</button>
									</div>
								</template>
								<p v-else class="pdf-comment-text">{{ c.text }}</p>
							</div>
						</template>
					</template>
					<div
						v-if="pageLinks(i).length"
						class="pdf-links"
						:class="{ 'pdf-links--off': editorMode !== 'none' }"
					>
						<template v-for="link in pageLinks(i)" :key="link.id">
							<a
								v-if="link.kind === 'external'"
								class="pdf-link"
								:style="linkBox(link)"
								:href="safeUrl(link.url)"
								target="_blank"
								rel="noopener noreferrer"
								:title="link.url"
								:aria-label="link.url"
							></a>
							<a
								v-else-if="link.kind === 'internal'"
								class="pdf-link"
								:style="linkBox(link)"
								href="#"
								:title="__('Go to linked slide')"
								:aria-label="__('Go to linked slide')"
								@click.prevent="followLink(link)"
							></a>
							<a
								v-else-if="link.target"
								class="pdf-link"
								:class="{ 'pdf-link--movie': link.movie }"
								:style="linkBox(link)"
								href="#"
								:title="__('Open {0}').format(link.target.path)"
								:aria-label="__('Open {0}').format(link.target.path)"
								@click.prevent="openPackage(link.target)"
							>
								<Play v-if="link.movie" :size="20" :stroke-width="1.5" />
							</a>
							<span
								v-else
								class="pdf-link pdf-link--missing"
								:style="linkBox(link)"
								:title="
									(pkg
										? __('This file is not in the package: {0}')
										: __('This file was not uploaded with the PDF: {0}')
									).format(link.path)
								"
							></span>
						</template>
					</div>
				</div>
			</div>
		</div>
		<PackageFileDialog
			v-if="pkg && packageDialog.target"
			v-model:open="packageDialog.open"
			:component="pkg.component"
			:target="packageDialog.target"
		/>
	</div>
</template>

<script setup>
import {
	ref,
	reactive,
	computed,
	nextTick,
	watch,
	onBeforeUnmount,
	defineAsyncComponent,
	inject,
} from 'vue'
import { call, toast } from 'frappe-ui'
import { createPdfWorker } from '@/utils/pdfWorker'
import {
	ChevronLeft,
	ChevronRight,
	ChevronDown,
	BookMarked,
	Search,
	ZoomIn,
	ZoomOut,
	Maximize2,
	Expand,
	Shrink,
	ExternalLink,
	FolderOpen,
	Play,
	Loader2,
	Pointer,
	Pen,
	Highlighter,
	MessageSquare,
	Type,
	Undo2,
	Redo2,
	Save,
	SaveAll,
	Download,
} from 'lucide-vue-next'
import { safeUrl } from '@/utils/safeUrl'
import { toPdfLink } from '@/utils/pdfLinks'
import { addCommentNotes, NOTE_MARK } from '@/utils/pdfCommentNotes'
import { createEditorManager } from '@/utils/pdfEditorManager'
import { parsePackageUrl, parseFragment } from '@/utils/packageLinks'
import { findOutlineItem, outlinePath } from '@/utils/pdfOutline'
import { findInPage, highlightMatches, pageText } from '@/utils/pdfSearch'
// pdf.js's editor layer needs its stylesheet to render the ink, highlight and
// freetext editors correctly.
import 'pdfjs-dist/web/pdf_viewer.css'

const props = defineProps({
	file: { type: String, required: true },
	// The page the viewer opens at (1-based), e.g. where a lesson's slides begin.
	startPage: { type: Number, default: 1 },
	// Or a bookmark to open at, by its path of titles (utils/pdfOutline). Found
	// again by title, so it survives slides being added or removed; startPage is
	// the fallback when the PDF no longer has it.
	startBookmark: { type: Array, default: () => [] },
	// Or a named destination to open at (a link into this PDF from another one).
	startDest: { type: String, default: '' },
	// Called with the PDF's bookmarks ({ title, page, depth, path }) once read,
	// so the lesson editor can offer them as starting points.
	onOutline: { type: Function, default: null },
	// Set in the lesson editor (one key per lesson and PDF): the viewer remembers
	// the last page under it in the browser and reopens there, before the start
	// bookmark. Empty on students' lesson pages, which always open at the start.
	positionKey: { type: String, default: '' },
	// Whether the viewer offers annotation tools at all. false hides the laser,
	// pen, highlight, text and autosave buttons entirely: the file is for reading.
	editable: { type: Boolean, default: true },
	// What happens to annotations the viewer accepts:
	//   'disabled'     – tools work in-memory only; nothing is emitted. Today's
	//                    behaviour for lessons.
	//   'optional-off' – autosave toggle shown, starts off. Edits are ephemeral
	//                    unless the viewer turns autosave on.
	//   'optional-on'  – autosave toggle shown, starts on. Edits are emitted as
	//                    they happen. Default for evaluator grading.
	//   'forced'       – autosave is always on; the toggle is a non-interactive
	//                    indicator. For institutionally-mandated feedback.
	annotationPersistence: {
		type: String,
		default: 'disabled',
		validator: (v) =>
			['disabled', 'optional-off', 'optional-on', 'forced'].includes(v),
	},
	// Previously-saved annotations to re-hydrate on load. Opaque to the host:
	// it's pdf.js's own annotationStorage snapshot ({[editorId]: serializedRecord}).
	// Keeping the shape pdf.js owns means we don't translate at either end.
	initialAnnotations: { type: Object, default: null },
	// False hides "Download annotated copy" (a learner reviewing an archive).
	downloadable: { type: Boolean, default: true },
})

// @change(serialized) fires at most once per AUTOSAVE_DEBOUNCE_MS while
// autosave is on, with the same shape as initialAnnotations. The host persists
// it (e.g. into a field on LMS Assignment Submission). No event fires when
// persistence is 'disabled' or when autosave is off.
const emit = defineEmits(['change'])

// iOS Safari blanks a canvas past its area/memory limit: pdf.js's own failure
// mode on large or high-DPI pages. Cap the backing store to pdf.js's default.
const MAX_CANVAS_PIXELS = 16_777_216
const MIN_SCALE = 0.25
const MAX_SCALE = 5

const rootEl = ref(null)
const scrollEl = ref(null)
const isFullscreen = ref(false)
// PDF bookmarks, flattened in document order: { id, title, page, depth, parentId, hasChildren }.
// `page` is 1-based, or null when the bookmark doesn't point to a page.
const outline = ref([])
// The side pane: '' (closed), 'outline' (bookmarks) or 'search'.
const panel = ref('')
const showOutline = computed(() => panel.value === 'outline')
const showSearch = computed(() => panel.value === 'search')
const expandedOutline = ref(new Set())
// Clicking the page indicator swaps it for a page number input.
const editingPage = ref(false)
const pageInput = ref('')
const pageInputEl = ref(null)

// Tool state. 'laser' is PdfViewer's own overlay (ephemeral by nature); the
// editor modes (ink/highlight/freetext) are driven through pdf.js's
// AnnotationEditorUIManager. The two are mutually exclusive — turning one on
// clears the other — so a single reactive var covers both.
const hasMouse = () => !!window.matchMedia?.('(any-pointer: fine)').matches
const toolsVisible = computed(() => props.editable || true /* laser for readers too */)
const tool = ref(hasMouse() ? 'laser' : 'none')
const editorMode = ref('none') // 'none' | 'ink' | 'highlight' | 'freetext' | 'comment'
const canUndo = ref(false)
const canRedo = ref(false)
const editorReady = ref(false) // true once the UIManager is built

// Autosave state. For 'forced' the toggle is a non-interactive indicator and
// autosave is always on; for 'optional-on' it starts on, 'optional-off' it
// starts off, 'disabled' it stays off and the button is hidden. The viewer
// can flip it at any time while persistence is 'optional-*'.
const AUTOSAVE_DEBOUNCE_MS = 800
const autosave = ref(
	props.annotationPersistence === 'optional-on' ||
		props.annotationPersistence === 'forced'
)
const autosaveVisible = computed(
	() => props.editable && props.annotationPersistence !== 'disabled'
)
const autosaveLocked = computed(() => props.annotationPersistence === 'forced')
let autosaveTimer = null

// Download button sits beside fullscreen. Shown when there could plausibly be
// annotations to download — either the viewer can edit (and so may have added
// some this session) or the host supplied some to hydrate (learner review).
const downloadAnnotatedVisible = computed(
	() => props.downloadable && (props.editable || !!props.initialAnnotations)
)
const downloadingAnnotated = ref(false)

// Each tool's colour. The UIManager holds the real value; mirror it here for the
// swatch highlights so the user can tell which colour they'd lay down next.
// Without one, pdf.js draws pen and text in the system's CanvasText: white in a
// dark colour scheme.
const EDITOR_COLORS = [
	{ value: '#e03131', label: 'Red' }, // token-exempt: ink colour written into the PDF
	{ value: '#1971c2', label: 'Blue' }, // token-exempt: ink colour written into the PDF
	{ value: '#2f9e44', label: 'Green' }, // token-exempt: ink colour written into the PDF
	{ value: '#212529', label: 'Black' }, // token-exempt: ink colour written into the PDF
]
// pdf.js's own highlight shades: light, so the text under them stays readable.
// token-exempt-start: highlight colours written into the PDF
const HIGHLIGHT_COLORS = [
	{ value: '#fff066', label: 'Yellow' },
	{ value: '#53ffbc', label: 'Green' },
	{ value: '#80ebff', label: 'Blue' },
	{ value: '#ffcbe6', label: 'Pink' },
]
// token-exempt-end
// The pen's thickness and opacity and the text's size, each set on a slider
// beside the tool's colours: pdf.js's ranges; each starts off pdf.js's own
// (1, fully opaque and 10). Opacity shows as a percentage; pdf.js takes 0-1.
const SIZES = {
	ink: { mode: 'ink', param: 'INK_THICKNESS', min: 1, max: 20 },
	inkOpacity: { mode: 'ink', param: 'INK_OPACITY', min: 10, max: 100, per: 100 },
	freetext: { mode: 'freetext', param: 'FREETEXT_SIZE', min: 6, max: 36 },
}
const editorSizes = reactive({ ink: 3, inkOpacity: 75, freetext: 12 })
const sizeLabel = (key) =>
	({ ink: __('Pen thickness'), inkOpacity: __('Pen opacity') })[key] || __('Text size')
const sizeParam = (key) => pdfjsLib.AnnotationEditorParamsType[SIZES[key].param]
const toParam = (key, value) => value / (SIZES[key].per || 1)
const editorColors = reactive({
	ink: EDITOR_COLORS[0].value,
	highlight: HIGHLIGHT_COLORS[0].value,
	freetext: EDITOR_COLORS[0].value,
})
// The pdf.js parameter each tool's colour is set through.
const colorParam = (mode) =>
	pdfjsLib?.AnnotationEditorParamsType[
		{
			ink: 'INK_COLOR',
			highlight: 'HIGHLIGHT_DEFAULT_COLOR',
			freetext: 'FREETEXT_COLOR'
		}[mode]
	]
// A colour in a tool's menu: picks it, and starts the tool with it.
const swatch = (mode, c) => ({
	type: 'button',
	class: ['pdf-swatch', { 'pdf-swatch--active': editorColors[mode] === c.value }],
	style: { background: c.value },
	'aria-pressed': editorColors[mode] === c.value,
	onClick: () => {
		setEditorColor(mode, c.value)
		if (editorMode.value !== mode) selectEditorMode(mode)
		colorMenuFor.value = null
	},
})
// The tool whose colours show: 'ink' | 'highlight' | 'freetext'
const colorMenuFor = ref(null)

// Comments: our own, as pdf.js 4.10 has no comment editor. A pin on the page,
// with its text in a box beside it; saved with the annotations, keyed comment_*.
// { id, pageIndex, x, y, text, author, date }: x and y as fractions of the page;
// author and date are the last edit's (no history), date in ms
const comments = ref([])
// A comment's author: whoever last changed it, the signed-in user (the app
// provides it).
const sessionUser = inject('$user', null)
const me = () => sessionUser?.data?.full_name || ''
const commentTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })
const openComment = ref(null) // the id whose box is open

const LASER_RADIUS = 0.007
const LASER_TRAIL_WIDTH = 0.005
const LASER_TRAIL_MS = 400
// The dot hides half a second after its trail has faded out.
const LASER_IDLE_MS = LASER_TRAIL_MS + 500

// Links per page index, loaded when the page first comes near the viewport.
const links = ref({})
const linksRequested = new Set()

// A PDF of a course component's package (utils/packageLinks): its links to the
// package's files, and its Movie annotations, which pdf.js skips, come from the
// link index the server built when it unpacked the package.
const PackageFileDialog = defineAsyncComponent(
	() => import('@/components/CoursePackage/PackageFileDialog.vue'),
)
const pkg = parsePackageUrl(props.file)
const packageLinks = pkg
	? call('lms.lms.course_packages.get_link_index', {
			component: pkg.component,
			path: pkg.path,
		}).catch(() => [])
	: Promise.resolve([])
const packageDialog = reactive({ open: false, target: null })

function openPackage(target) {
	packageDialog.target = target
	packageDialog.open = true
}
const laser = reactive({ page: -1, x: 0, y: 0, trail: [] }) // trail: [x, y, time]
let laserRaf = null
let laserIdleTimer = null
const loading = ref(true)
const error = ref(null)
const numPages = ref(0)
const currentPage = ref(1)
const scale = ref(1)
const pageMeta = ref([]) // per-page { width, height } at scale 1
// Until the viewer stands at the page it opens at: nothing is drawn or shown,
// so a reader sent to a bookmark never sees the first page flash by.
const opening = ref(true)

// Heavy pdf.js objects stay out of Vue reactivity on purpose.
let pdfjsLib = null
let pdfViewerLib = null
let pdfDoc = null
let eventBus = null
let uiManager = null
// page index: saved annotations not yet shown (applyInitialAnnotations)
let savedByPage = {}
// Those of them not on a page yet, which a save and a download must keep: each
// as it was saved, with its data as pdf.js reads it.
const notShown = new Map()
let l10n = null
let pageEls = []
let canvasEls = []
let canvasWrapperEls = []
// per-page { layer, drawLayer, wrapperDiv, textLayer, textDiv, viewport }
let editorLayers = []
let renderTasks = [] // active RenderTask per page index
let rendered = [] // bool per page index
let rafId = null
// pdf.js keeps a drawn page's instructions and images, and the worker its fonts
// and images, until told: a page's go when it leaves the screen, the rest once
// nothing has been drawn for this long (pdf.js's own viewer waits as long).
const IDLE_CLEANUP_MS = 30_000
let idleCleanupTimer = null
let task = null // in-flight PDFDocumentLoadingTask

// --- shared, ref-counted worker (multi-instance safe; terminated on last unmount) ---
// A leaked pdf.js worker is worse than a leaked <audio>, so we always release it.
// The ref is taken synchronously at mount and dropped on unmount, so an unmount
// that races an in-flight load() can never strand a ref (and its worker).
let heldWorker = false
let disposed = false

function setPageEl(el, i) {
	if (el) pageEls[i] = el
}
function setCanvasEl(el, i) {
	if (el) canvasEls[i] = el
}
function setCanvasWrapperEl(el, i) {
	if (el) canvasWrapperEls[i] = el
}

// A tiny l10n stub satisfying the shape AnnotationEditorLayer / UIManager read.
// Everything resolves to the fallback or an empty string — tooltips inside
// pdf.js's editor controls stay in English regardless of site locale. The host's
// own toolbar strings still go through __() for Crowdin.
function makeL10n() {
	return {
		getLanguage: () => 'en',
		getDirection: () =>
			document?.documentElement?.dir === 'rtl' ? 'rtl' : 'ltr',
		async get(_ids, _args, fallback) {
			return fallback ?? ''
		},
		async translate(_el) {},
		pause() {},
		resume() {},
	}
}

async function load() {
	try {
		// Dynamic import: there is no manualChunks here, so a static import would
		// fold ~144kB gzip of pdf.js into the main entry that every LMS page pays.
		pdfjsLib = await import('pdfjs-dist/legacy/build/pdf.mjs')
		// The web module ships EventBus. We only need it when the editor is on,
		// but loading it always keeps the per-tool branching simple — it adds
		// a small, lazy chunk that only runs when PdfViewer is mounted.
		pdfViewerLib = await import('pdfjs-dist/legacy/web/pdf_viewer.mjs')
		if (disposed) return
		// Wrap the raw port in our own PDFWorker and pass it explicitly. Via
		// GlobalWorkerOptions.workerPort, pdf.js hands each loading task
		// ownership of the shared worker, so one viewer's pdfDoc.destroy()
		// tears down the port-level message handler every *sibling* viewer is
		// still listening on. Their getDocument() then never settles and the
		// spinner runs forever. Passing `worker` keeps ownership here.
		if (sharedWorker && !sharedPdfWorker) {
			sharedPdfWorker = new pdfjsLib.PDFWorker({ port: sharedWorker })
		}

		const base = import.meta.env.BASE_URL || '/'
		const loadingTask = pdfjsLib.getDocument({
			url: safeUrl(props.file),
			worker: sharedPdfWorker || undefined,
			cMapUrl: `${base}pdfjs/cmaps/`,
			cMapPacked: true,
			standardFontDataUrl: `${base}pdfjs/standard_fonts/`,
			// No eval in font handling: the path of CVE-2024-4367. Fonts render a
			// little slower; PDFs here include student uploads that staff open.
			isEvalSupported: false,
			// No PDF JavaScript. pdf.js 4.x reads this only in its annotation layer
			// and viewer, which LMS doesn't use (off by default there); stated here
			// so it stays off if either is added.
			enableScripting: false,
		})
		task = loadingTask
		pdfDoc = await loadingTask.promise
		task = null
		if (disposed) return
		numPages.value = pdfDoc.numPages

		// Every page sized as the first until readPageSizes() has read its own
		// (as pdf.js's viewer does): the first page shows without waiting for all.
		const first = (await pdfDoc.getPage(1)).getViewport({ scale: 1 })
		if (disposed) return
		const n = pdfDoc.numPages
		pageMeta.value = Array.from({ length: n }, () => ({
			width: first.width,
			height: first.height,
		}))
		renderTasks = new Array(n).fill(null)
		rendered = new Array(n).fill(false)
		editorLayers = new Array(n).fill(null)

		// Build the UIManager once the document is ready. It survives zoom and
		// page re-rendering; only the per-page AnnotationEditorLayer cycles.
		// A reader's too: pdf.js shows pen, text and highlights only as editors.
		// With no tools to pick, it stays idle, and its layers take no pointer.
		initEditor()
		// Pre-seed the annotation storage from the host's saved blob so editors
		// mount with the right content the first time their page comes into view.
		applyInitialAnnotations(props.initialAnnotations)
		loading.value = false

		await nextFrame()
		if (disposed) return
		fitWidth()
		const sized = readPageSizes()
		const outlineLoaded = loadOutline()
		// Where to open: the page this reader was last on, else the start bookmark,
		// else the start page.
		let start = rememberedPage() || props.startPage
		if (!rememberedPage() && props.startBookmark?.length) {
			await outlineLoaded
			if (disposed) return
			start = findOutlineItem(outline.value, props.startBookmark)?.page || start
		}
		if (props.startDest)
			start = (await resolveDestPage(props.startDest)) || start
		if (start > 1) {
			// The pages above it at their own sizes, so the jump lands on it.
			await sized
			if (disposed) return
			// Let the fitted scale lay the pages out before scrolling to one.
			await nextFrame()
			await nextFrame()
			if (!disposed) goToPage(start)
		}
		opening.value = false
		scheduleUpdate()
		// Only now: the page shown while loading mustn't overwrite the stored one.
		trackPosition = true
	} catch (e) {
		loading.value = false
		error.value = 'This PDF could not be displayed.'
		// eslint-disable-next-line no-console
		console.error('PdfViewer: failed to load PDF', e)
	}
}

// Synchronous so the ref is taken at mount, before load()'s first await. The
// GlobalWorkerOptions.workerPort wiring happens later in load() once pdf.js is
// imported. pdf.js falls back to its main-thread worker if none is available.
function acquireWorker() {
	if (heldWorker) return
	heldWorker = true
	sharedWorkerRefs++
	if (!sharedWorker) {
		try {
			sharedWorker = createPdfWorker()
		} catch (e) {
			// No worker (blocked / unsupported) -> pdf.js falls back to its
			// main-thread fake worker. Slower, but the viewer still works.
			sharedWorker = null
			// eslint-disable-next-line no-console
			console.warn('PdfViewer: pdf.js worker unavailable', e)
		}
	}
}

function releaseWorker() {
	if (!heldWorker) return
	heldWorker = false
	sharedWorkerRefs = Math.max(0, sharedWorkerRefs - 1)
	// Not guarded on the per-instance `pdfjsLib`: an instance that unmounts
	// before its dynamic import resolves would otherwise strand a terminated
	// worker in module scope.
	if (sharedWorkerRefs === 0) {
		sharedPdfWorker?.destroy()
		sharedPdfWorker = null
		sharedWorker?.terminate()
		sharedWorker = null
	}
}

// --- editor (pdf.js AnnotationEditorUIManager + per-page AnnotationEditorLayer) ---

function initEditor() {
	if (!pdfjsLib || !pdfViewerLib || !pdfDoc) return
	const { EventBus } = pdfViewerLib
	eventBus = new EventBus()
	l10n = makeL10n()
	// Constructor args, matching pdf.js 4.10 PDFViewer's invocation:
	// (container, viewer, altTextManager, eventBus, pdfDocument, pageColors,
	//  highlightColors, enableHighlightFloatingButton, enableUpdatedAddImage,
	//  enableNewAltTextWhenAddingImage, mlManager, editorUndoBar,
	//  supportsPinchToZoom)
	uiManager = createEditorManager({
		pdfjsLib,
		args: [
			scrollEl.value,
			scrollEl.value,
			null,
			eventBus,
			pdfDoc,
			null,
			// "yellow=#fff066,…": a highlight looks its colour's name up here.
			HIGHLIGHT_COLORS.map((c) => `${c.label.toLowerCase()}=${c.value}`).join(','),
			false,
			false,
			false,
			null,
			null,
			true,
		],
		root: () => rootEl.value,
		editable: () => props.editable,
		onEdit: scheduleEmit,
		setDefaults: setEditorDefaults,
	})
	tellScale()
	eventBus.on('annotationeditorstateschanged', onEditorStatesChanged)
	// A colour picked on a selected highlight's toolbar (pdf.js's own viewer
	// forwards this event too), and the pen and text toolbars' picker.
	eventBus.on('switchannotationeditorparams', ({ type, value }) =>
		uiManager?.updateParams(type, value)
	)
	eventBus.on('annotationeditorparamschanged', addToolbarColorPicker)
	// A text box double-clicked with another tool on: pdf.js asks for its own tool,
	// which closes the box, so open it again.
	eventBus.on('switchannotationeditormode', async ({ mode }) => {
		if (mode !== pdfjsLib.AnnotationEditorType.FREETEXT) return
		const box = uiManager.firstSelectedEditor
		editorMode.value = 'freetext'
		tool.value = 'none'
		await uiManager.updateMode(mode)
		box?.enterInEditMode?.()
	})
	// Start in "none" (no editor active); laser is PdfViewer's default.
	uiManager.updateMode(pdfjsLib.AnnotationEditorType.NONE)
	editorReady.value = true
}

function onEditorStatesChanged({ details }) {
	canUndo.value = !!details.hasSomethingToUndo
	canRedo.value = !!details.hasSomethingToRedo
}

// pdf.js's 100% is 96 dpi; the viewer's scale is pixels per PDF point.
function tellScale() {
	uiManager.onScaleChanging({
		scale: scale.value / pdfjsLib.PixelsPerInch.PDF_TO_CSS_UNITS,
	})
}

async function ensureEditorLayer(i) {
	if (!uiManager || !pdfDoc || editorLayers[i]) return
	const wrapper = canvasWrapperEls[i]
	if (!wrapper) return
	const { AnnotationEditorLayer, DrawLayer, TextLayer } = pdfjsLib
	const page = await pdfDoc.getPage(i + 1)
	if (disposed || editorLayers[i]) return
	const viewport = page.getViewport({ scale: scale.value, dontFlip: true })
	// pdf.js sizes its text layer, and text annotations, by --scale-factor.
	wrapper.style.setProperty('--scale-factor', viewport.scale)
	// The highlighter works only on a text layer: it highlights the text picked,
	// or what's drawn over it. Under the editor layer, as in pdf.js's viewer.
	const textDiv = document.createElement('div')
	textDiv.className = 'textLayer'
	wrapper.appendChild(textDiv)
	const textLayer = new TextLayer({
		textContentSource: page.streamTextContent(),
		container: textDiv,
		viewport,
	})
	// cancelled on teardown
	textLayer.render().then(() => markSearch(textDiv), () => {})
	const div = document.createElement('div')
	div.className = 'annotationEditorLayer'
	div.style.position = 'absolute'
	div.style.inset = '0'
	// A reader sees saved annotations but can't click, right-click or tab into
	// them, so pdf.js never selects one or opens its edit toolbar.
	if (!props.editable) div.setAttribute('inert', '')
	wrapper.appendChild(div)
	const drawLayer = new DrawLayer({ pageIndex: i })
	drawLayer.setParent(wrapper)
	const layer = new AnnotationEditorLayer({
		uiManager,
		pageIndex: i,
		div,
		structTreeLayer: null,
		accessibilityManager: null,
		l10n,
		viewport,
		annotationLayer: null,
		textLayer: { div: textDiv },
		drawLayer,
	})
	layer.render({ viewport })
	editorLayers[i] = { layer, drawLayer, wrapperDiv: div, textLayer, textDiv, viewport }
	// pdf.js ignores updateParams until a layer has registered the editor types.
	uiManager.claimIfFree()
	// Once: a later rebuild of this layer gets its editors back from pdf.js itself.
	const saved = savedByPage[i] || []
	while (saved.length) {
		const { data, value } = saved[0]
		// Scrolled away meanwhile: what's left is shown when the page is back.
		const gone = () => disposed || editorLayers[i]?.layer !== layer
		try {
			const editor = await layer.deserialize(data)
			if (gone()) return
			if (editor) {
				showSaved(layer, editor)
				notShown.delete(value)
				if (editor.editorType === 'freetext') placeAsSaved(editor, data.rect)
			}
		} catch (e) {
			if (gone()) return
			// eslint-disable-next-line no-console
			console.warn('PdfViewer: could not show a saved annotation', e)
		}
		saved.shift()
	}
	// pdf.js hid the layer as empty: text boxes, unlike drawn ink and
	// highlights, are inside it, so they'd stay hidden until a tool is picked.
	if (!layer.isEmpty && !disposed) layer.div.hidden = false
}

// pdf.js makes each stroke or highlight it adds undoable, as if just drawn: Undo
// would take a saved one away, and showing it would count as an edit to save.
function showSaved(layer, editor) {
	layer.addUndoableEditor = () => {}
	try {
		layer.addOrRebuild(editor)
	} finally {
		delete layer.addUndoableEditor // the class's own again
	}
}

// pdf.js rebuilds a text box as it pastes one: moved off by its own size, and
// saving adds its padding to the rect, so each reload (and the save after it)
// would creep it further. Put it back where the saved rect says.
function placeAsSaved(editor, rect) {
	const [pageWidth, pageHeight] = editor.pageDimensions
	const pad = editor.constructor._internalPadding * editor.parentScale
	const bare = editor.getRect(0, 0)
	const padded = editor.getRect(pad, pad)
	const [x, y] = editor.getRectInCurrentCoords(
		// less the page's own corner, which a cropped page has away from 0, 0
		rect.map((v, k) => v - (padded[k] - bare[k]) - editor.pageTranslation[k % 2]),
		pageHeight
	)
	editor.x = x / pageWidth
	editor.y = y / pageHeight
	editor.fixAndSetPosition()
}

// pdf.js gives only a highlight's toolbar a colour picker: a selected pen
// stroke or text box gets ours, in pdf.js's markup so its styles apply, and
// beside it its thickness and opacity, or size, each a number that opens a slider.
function addToolbarColorPicker() {
	const editor = uiManager?.firstSelectedEditor
	const mode = editor?.editorType
	if (mode !== 'ink' && mode !== 'freetext') return
	if (!editor._editToolbar || editor.div?.querySelector('.colorPicker')) return
	editor._editToolbar.addColorPicker(toolbarControls(editor, mode))
}

const make = (tag, className) =>
	Object.assign(document.createElement(tag), { className })

// pdf.js's toolbar takes one picker: its element, and to close its dropdowns
// when the toolbar hides; nothing to tear down.
function toolbarControls(editor, mode) {
	const pickers = [toolbarColorPicker(editor, mode)].concat(
		Object.keys(SIZES)
			.filter((key) => SIZES[key].mode === mode)
			.map((key) => toolbarSizePicker(editor, key))
	)
	const hideAll = () => pickers.forEach((p) => p.show(false))
	const group = make('div', 'lms-toolbarControls')
	for (const picker of pickers) {
		picker.onOpen = hideAll // one dropdown open at a time
		if (group.childElementCount) group.append(make('div', 'divider'))
		group.append(picker.element)
	}
	return { renderButton: () => group, hideDropdown: hideAll, destroy: () => {} }
}

// The thickness, opacity or size, as a number; it opens a vertical slider, as
// the colour opens its colours.
function toolbarSizePicker(editor, key) {
	const type = sizeParam(key)
	const label = sizeLabel(key)
	const shown = (value) => (SIZES[key].per ? `${value}%` : `${value}`)
	const picker = { element: make('div', 'colorPicker sizePicker') }
	const button = make('button', 'sizeValue')
	button.type = 'button'
	button.title = label
	button.setAttribute('aria-label', label)
	button.setAttribute('aria-haspopup', 'true')
	const dropdown = make('div', 'dropdown hidden')
	const slider = make('input', '')
	Object.assign(slider, { type: 'range', min: SIZES[key].min, max: SIZES[key].max })
	slider.setAttribute('orient', 'vertical') // Firefox before 120
	slider.setAttribute('aria-label', label)
	dropdown.append(slider)
	const sync = () => {
		const value = new Map(editor.propertiesToUpdate).get(type)
		const now = Math.round(value * (SIZES[key].per || 1))
		button.textContent = shown(now)
		slider.value = now
	}
	picker.show = (open) => {
		if (open) picker.onOpen?.()
		dropdown.classList.toggle('hidden', !open)
		button.setAttribute('aria-expanded', open)
	}
	slider.addEventListener('input', () => {
		const value = Number(slider.value)
		// Resizes the selected editor, and is the tool's size from now on.
		uiManager.updateParams(type, toParam(key, value))
		editorSizes[key] = value
		button.textContent = shown(value)
	})
	dropdown.addEventListener('click', (e) => e.stopPropagation())
	button.addEventListener('click', (e) => {
		e.stopPropagation()
		sync()
		picker.show(dropdown.classList.contains('hidden'))
	})
	picker.element.addEventListener('focusout', (e) => {
		if (!picker.element.contains(e.relatedTarget)) picker.show(false)
	})
	picker.element.append(button, dropdown)
	sync()
	picker.show(false)
	return picker
}

function toolbarColorPicker(editor, mode) {
	const type = colorParam(mode)
	const picker = {}
	const button = make('button', 'colorPicker')
	button.type = 'button'
	button.title = __('Colour')
	button.setAttribute('aria-label', __('Colour'))
	button.setAttribute('aria-haspopup', 'listbox')
	const swatch = make('span', 'swatch')
	const dropdown = make('div', 'dropdown hidden')
	dropdown.role = 'listbox'
	const sync = () => {
		const now = new Map(editor.propertiesToUpdate).get(type)
		swatch.style.backgroundColor = now
		for (const option of dropdown.children)
			option.setAttribute('aria-selected', option.dataset.color === now)
	}
	const show = (picker.show = (open) => {
		if (open) picker.onOpen?.()
		dropdown.classList.toggle('hidden', !open)
		button.setAttribute('aria-expanded', open)
	})
	for (const c of EDITOR_COLORS) {
		const option = make('button', '')
		option.type = 'button'
		option.role = 'option'
		option.title = __(c.label)
		option.setAttribute('aria-label', __(c.label))
		option.dataset.color = c.value
		option.append(make('span', 'swatch'))
		option.firstChild.style.backgroundColor = c.value
		option.addEventListener('click', (e) => {
			e.stopPropagation()
			// Recolours the selected editor, and is the tool's colour from now on.
			uiManager.updateParams(type, c.value)
			editorColors[mode] = c.value
			sync()
			show(false)
		})
		dropdown.append(option)
	}
	button.addEventListener('click', (e) => {
		e.stopPropagation()
		sync()
		show(dropdown.classList.contains('hidden'))
	})
	button.addEventListener('focusout', (e) => {
		if (!button.contains(e.relatedTarget)) show(false)
	})
	swatch.setAttribute('aria-hidden', 'true')
	button.append(swatch, dropdown)
	sync()
	show(false)
	picker.element = button
	return picker
}

function destroyEditorLayer(i) {
	const entry = editorLayers[i]
	if (!entry) return
	try {
		uiManager.leaveLayer(entry.layer)
		entry.layer.destroy()
	} catch (e) {
		/* already torn down */
	}
	try {
		entry.drawLayer.destroy()
	} catch (e) {
		/* noop */
	}
	entry.textLayer?.cancel()
	entry.textDiv?.remove()
	entry.wrapperDiv?.remove()
	editorLayers[i] = null
}

function updateEditorViewport(i) {
	const entry = editorLayers[i]
	if (!entry) return
	const viewport = entry.viewport.clone({ scale: scale.value, dontFlip: true })
	entry.viewport = viewport
	canvasWrapperEls[i]?.style.setProperty('--scale-factor', viewport.scale)
	entry.textLayer?.update({ viewport })
	entry.layer.update({ viewport })
}

// pdf.js keeps its tools' settings once for every viewer on the page.
function claimTools() {
	if (props.editable) uiManager?.claim()
}

function selectEditorMode(mode) {
	if (!uiManager || !pdfjsLib) return
	const { AnnotationEditorType } = pdfjsLib
	const target = {
		none: AnnotationEditorType.NONE,
		ink: AnnotationEditorType.INK,
		highlight: AnnotationEditorType.HIGHLIGHT,
		freetext: AnnotationEditorType.FREETEXT,
		comment: AnnotationEditorType.NONE, // ours: pdf.js stays idle
	}[mode]
	if (target == null) return
	// Clicking an active mode turns it off, matching how the laser toggle works.
	const off = editorMode.value === mode
	// Picking an editor mode drops the laser.
	if (!off && tool.value === 'laser') hideLaser()
	if (!off) tool.value = 'none'
	openComment.value = null
	uiManager.claim()
	const changed = uiManager.updateMode(off ? AnnotationEditorType.NONE : target)
	// Text picked before the highlighter: highlight it.
	const picked = document.getSelection()
	const from = picked?.anchorNode?.parentElement?.closest('.textLayer')
	if (!off && mode === 'highlight' && !picked?.isCollapsed && scrollEl.value?.contains(from))
		Promise.resolve(changed).then(() => uiManager?.highlightSelection())
	// Only pdf.js's full PDFViewer sends annotationeditormodechanged: the mode is ours.
	editorMode.value = off ? 'none' : mode
}

// Only when this viewer's tools take over (claim), with nothing selected:
// updateParams would recolour it too.
function setEditorDefaults() {
	for (const mode of Object.keys(editorColors))
		uiManager.updateParams(colorParam(mode), editorColors[mode])
	for (const key of Object.keys(SIZES))
		uiManager.updateParams(sizeParam(key), toParam(key, editorSizes[key]))
}

// Like a colour: the pen's thickness or opacity or the text's size from now on
// (and the selected stroke's or box's), and it starts the tool.
function setEditorSize(key, value) {
	editorSizes[key] = value
	if (!uiManager || !pdfjsLib) return
	uiManager.claim()
	uiManager.finishStroke()
	uiManager.updateParams(sizeParam(key), toParam(key, value))
	const { mode } = SIZES[key]
	if (editorMode.value !== mode) selectEditorMode(mode)
}

function addComment(e, i) {
	if (editorMode.value !== 'comment' || !props.editable) return
	const open = comments.value.find((c) => c.id === openComment.value)
	if (open) return closeComment() // a click away closes the open one first
	const rect = e.currentTarget.getBoundingClientRect()
	const comment = {
		id: `comment_${Date.now().toString(36)}_${comments.value.length}`,
		pageIndex: i,
		x: (e.clientX - rect.left) / rect.width,
		y: (e.clientY - rect.top) / rect.height,
		text: '',
		author: me(),
		date: Date.now(),
	}
	comments.value.push(comment)
	openComment.value = comment.id
}

// The comment as its box opened: an edit changes its author and date only if
// its text, without leading or trailing spaces, differs from this.
let beforeEdit = null
// All of them as they were then: closing the box makes what changed one step to undo.
let commentsBefore = null
watch(
	openComment,
	(id) => {
		recordComments()
		const c = comments.value.find((x) => x.id === id)
		beforeEdit = c && { text: c.text.trim(), author: c.author, date: c.date }
		commentsBefore = c && writtenComments()
	},
	{ flush: 'sync' }
)

const writtenComments = () =>
	comments.value
		.filter((c) => c.text.trim())
		.map((c) => ({ ...c, text: c.text.trim() }))

function recordComments() {
	const before = commentsBefore
	if (!before || !uiManager) return
	const after = writtenComments()
	comments.value = after
	if (JSON.stringify(after) === JSON.stringify(before)) return
	const show = (list) => () => {
		commentsBefore = null
		openComment.value = null
		comments.value = list.map((c) => ({ ...c }))
	}
	uiManager.addCommands({ cmd: show(after), undo: show(before), mustExec: false })
}

function editComment(c) {
	const changed = !beforeEdit || c.text.trim() !== beforeEdit.text
	c.author = changed ? me() || c.author : beforeEdit.author
	c.date = changed ? Date.now() : beforeEdit.date
	scheduleEmit()
}

function closeComment() {
	openComment.value = null // an empty comment isn't kept: recordComments
	flushEmit() // saved now, not after the debounce: a reload right after keeps it
}

function removeComment(c) {
	comments.value = comments.value.filter((x) => x.id !== c.id)
	openComment.value = null
	scheduleEmit()
}

function setEditorColor(mode, value) {
	editorColors[mode] = value
	if (!uiManager || !pdfjsLib) return
	uiManager.claim()
	uiManager.finishStroke()
	uiManager.updateParams(colorParam(mode), value)
}

function editorUndo() {
	openComment.value = null
	uiManager?.undo()
}

function editorRedo() {
	openComment.value = null
	uiManager?.redo()
}

function serializeAnnotations() {
	if (!pdfDoc) return null
	const { map } = pdfDoc.annotationStorage.serializable
	// Bitmaps (from the stamp tool) don't JSON-serialise; skip them for now and
	// log so this isn't silent. v1 omits the stamp tool, so this is defensive.
	const out = {}
	for (const [key, value] of map || []) {
		if (key.startsWith(NOTE_MARK)) continue // a download's placeholder: not saved
		if (value && typeof value === 'object' && value.bitmap) {
			// eslint-disable-next-line no-console
			console.warn('PdfViewer: skipping stamp with bitmap in autosave', key)
			continue
		}
		out[key] = value
	}
	const unfinished = uiManager?.unfinished()
	if (unfinished) out.unfinished = unfinished
	// pdf.js doesn't have these yet. Not under their old keys: it may have reused them.
	let n = 0
	for (const value of notShown.keys()) out[`not_shown_${n++}`] = value
	for (const { id, pageIndex, x, y, text, author, date } of comments.value)
		if (text.trim())
			out[id] = {
				annotationType: 'comment',
				pageIndex,
				x,
				y,
				text: text.trim(),
				author,
				date,
			}
	return out
}

// Saves once the burst of edits pauses, or every few seconds while it doesn't.
const AUTOSAVE_MAX_WAIT_MS = 5000
let unsavedSince = 0
function scheduleEmit() {
	if (!autosave.value || disposed) return
	if (autosaveTimer == null) unsavedSince = Date.now()
	clearTimeout(autosaveTimer)
	const left = unsavedSince + AUTOSAVE_MAX_WAIT_MS - Date.now()
	autosaveTimer = setTimeout(flushEmit, Math.max(0, Math.min(AUTOSAVE_DEBOUNCE_MS, left)))
}

function flushEmit() {
	if (autosaveTimer == null) return
	clearTimeout(autosaveTimer)
	autosaveTimer = null
	if (autosave.value) emit('change', serializeAnnotations() ?? {})
}

// The page is going: what's still being drawn or typed counts as done.
function finishAndFlush() {
	openComment.value = null
	uiManager?.finish()
	flushEmit()
}

function flushWhenHidden() {
	if (document.hidden) flushEmit()
}

function toggleAutosave() {
	if (autosaveLocked.value) return
	autosave.value = !autosave.value
	if (autosave.value) scheduleEmit()
	else {
		clearTimeout(autosaveTimer)
		autosaveTimer = null
	}
}

// The host's saved annotations. An editable viewer rebuilds them as editors
// when each page's layer is first built (ensureEditorLayer): pdf.js shows only
// editors, and their keys are editor ids, which a new editor would reuse and so
// never be stored. A read-only viewer seeds the storage, for the annotated download.
function applyInitialAnnotations(payload) {
	savedByPage = {}
	notShown.clear()
	commentsBefore = null
	openComment.value = null
	comments.value = []
	if (!payload || !pdfDoc) return
	const pdfjsOwn = Object.entries(payload).filter(([id, value]) => {
		if (value?.annotationType !== 'comment') return true
		comments.value.push({ ...value, id })
		return false
	})
	if (uiManager) {
		for (const [, value] of pdfjsOwn) {
			const data = reviveArrays(value)
			// pdf.js saves a free highlight's line as outlines.points, but rebuilds
			// one only from inkLists: without, it's half made and can't be saved.
			if (
				data.annotationType === pdfjsLib.AnnotationEditorType.HIGHLIGHT &&
				!data.quadPoints &&
				data.outlines?.points
			)
				data.inkLists = data.outlines.points
			;(savedByPage[data.pageIndex] ||= []).push({ data, value })
			notShown.set(value, data)
		}
		return
	}
	try {
		for (const [key, value] of pdfjsOwn) {
			pdfDoc.annotationStorage.setValue(key, reviveArrays(value))
		}
	} catch (e) {
		// eslint-disable-next-line no-console
		console.warn('PdfViewer: could not hydrate annotations', e)
	}
}

// JSON writes pdf.js's typed arrays (a stroke's points) as {"0": x, "1": y, …},
// and their NaN gaps as null: put both back, or pdf.js can't read them.
function reviveArrays(value) {
	if (value === null || typeof value !== 'object') return value
	if (Array.isArray(value)) return value.map(reviveArrays)
	const keys = Object.keys(value)
	if (keys.length && keys.every((k, n) => k === String(n)))
		return Float32Array.from(keys, (k) => value[k] ?? NaN)
	return Object.fromEntries(keys.map((k) => [k, reviveArrays(value[k])]))
}

// --- Phase C: download annotated PDF ---
async function downloadAnnotated() {
	if (!pdfDoc || downloadingAnnotated.value) return
	downloadingAnnotated.value = true
	try {
		openComment.value = null
		uiManager?.finish()
		const notes = await placeCommentNotes()
		const added = notes.map((note) => note.marker)
		let bytes
		try {
			// pdf.js has only the annotations of pages opened so far: lend it the rest.
			for (const data of notShown.values()) {
				const key = `${NOTE_MARK}not_shown_${added.length}`
				pdfDoc.annotationStorage.setValue(key, data)
				added.push(key)
			}
			bytes = await pdfDoc.saveDocument()
		} finally {
			for (const key of added) pdfDoc.annotationStorage.remove(key)
		}
		bytes = addCommentNotes(bytes, notes)
		if (disposed) return
		const blob = new Blob([bytes], { type: 'application/pdf' })
		const url = URL.createObjectURL(blob)
		const a = document.createElement('a')
		a.href = url
		a.download = suggestedFilename(props.file)
		document.body.appendChild(a)
		a.click()
		a.remove()
		// Give the download a tick to start before revoking.
		setTimeout(() => URL.revokeObjectURL(url), 1000)
	} catch (e) {
		// eslint-disable-next-line no-console
		console.error('PdfViewer: saveDocument() failed', e)
		toast.error(__('The annotated copy could not be made.'))
	} finally {
		downloadingAnnotated.value = false
	}
}

// Each comment, as a free-text placeholder for the download only: pdf.js adds it
// to its page, and addCommentNotes then makes it a sticky note.
// When a comment was last changed; one saved before comments kept a date was
// written when its id says (it starts with the time, in base 36).
function commentDate(c) {
	const made = c.date || parseInt(c.id.split('_')[1], 36)
	return new Date(made > Date.UTC(2000, 0) ? made : Date.now()) // else: not a time
}

async function placeCommentNotes() {
	const notes = []
	for (const c of comments.value) {
		if (!c.text.trim()) continue
		const page = await pdfDoc.getPage(c.pageIndex + 1)
		const viewport = page.getViewport({ scale: 1 })
		// A note keeps upright (NoRotate): readers pin its box's top-left corner,
		// in unrotated page space, and draw the icon from there. So that corner
		// goes where the icon's top-left is on screen, 10pt up-left of the pin.
		const [x, y] = viewport.convertToPdfPoint(
			c.x * viewport.width - 10,
			c.y * viewport.height - 10
		)
		const rect = [x, y - 20, x + 20, y]
		const marker = NOTE_MARK + c.id
		pdfDoc.annotationStorage.setValue(marker, {
			annotationType: pdfjsLib.AnnotationEditorType.FREETEXT,
			color: [0, 0, 0],
			fontSize: 10,
			value: marker,
			pageIndex: c.pageIndex,
			rect,
			rotation: 0,
		})
		notes.push({
			marker,
			rect,
			text: c.text.trim(),
			date: commentDate(c),
			author: c.author,
		})
	}
	return notes
}

function suggestedFilename(url) {
	try {
		const last = (url.split('?')[0].split('/').pop() || '').trim()
		const base = last || 'document.pdf'
		if (base.toLowerCase().endsWith('.pdf')) {
			return base.replace(/\.pdf$/i, '-annotated.pdf')
		}
		return base + '-annotated.pdf'
	} catch (e) {
		return 'document-annotated.pdf'
	}
}

async function renderPage(i) {
	if (rendered[i] || renderTasks[i]) return
	const canvas = canvasEls[i]
	if (!canvas || !pdfDoc) return
	rendered[i] = true // claim the slot before awaiting to avoid double-render races
	try {
		const page = await pdfDoc.getPage(i + 1)
		const viewport = page.getViewport({ scale: scale.value })

		let outputScale = window.devicePixelRatio || 1
		let bw = Math.floor(viewport.width * outputScale)
		let bh = Math.floor(viewport.height * outputScale)
		if (bw * bh > MAX_CANVAS_PIXELS) {
			outputScale *= Math.sqrt(MAX_CANVAS_PIXELS / (bw * bh))
			bw = Math.floor(viewport.width * outputScale)
			bh = Math.floor(viewport.height * outputScale)
		}
		// An opaque canvas is black until pdf.js paints it: hidden till then, over
		// the white page (as pdf.js's own viewer keeps it).
		canvas.style.visibility = 'hidden'
		const show = () => (canvas.style.visibility = '')
		canvas.width = bw
		canvas.height = bh
		canvas.style.width = Math.floor(viewport.width) + 'px'
		canvas.style.height = Math.floor(viewport.height) + 'px'

		const task = page.render({
			// As pdf.js's own viewer: a canvas kept in memory, not on the GPU. pdf.js reads
			// pixels back to compose soft masks (beamer's shaded bullets), and Firefox's
			// accelerated canvas lost them.
			canvasContext: canvas.getContext('2d', {
				alpha: false,
				willReadFrequently: true,
			}),
			viewport,
			transform:
				outputScale !== 1 ? [outputScale, 0, 0, outputScale, 0, 0] : null,
		})
		// A long page shows as it draws: pdf.js pauses between chunks.
		task.onContinue = (next) => {
			show()
			next()
		}
		renderTasks[i] = task
		await task.promise
		show()
		renderTasks[i] = null
		scheduleIdleCleanup()
		// With the canvas in place the editor layer can now overlay it.
		if (uiManager) ensureEditorLayer(i)
	} catch (e) {
		renderTasks[i] = null
		rendered[i] = false
		// RenderingCancelledException on scale change / teardown is expected.
		if (e?.name !== 'RenderingCancelledException') {
			// eslint-disable-next-line no-console
			console.error('PdfViewer: failed to render page', i + 1, e)
		}
	}
}

// `release`: also free what pdf.js kept to draw it; not on a zoom, which draws
// it again at once.
function clearPage(i, release = true) {
	const task = renderTasks[i]
	if (task) {
		task.cancel()
		renderTasks[i] = null
	}
	// pdf.js waits for a cancelled render to end before it frees anything.
	if (release && rendered[i]) pdfDoc?.getPage(i + 1).then((page) => page.cleanup())
	rendered[i] = false
	const canvas = canvasEls[i]
	if (canvas) {
		canvas.width = 0
		canvas.height = 0
	}
	// A zoom keeps the annotations, resized, with what's selected on them.
	if (release) destroyEditorLayer(i)
}

// Render pages within a screenful of the viewport, clear the rest, and track
// the most-visible page as `currentPage`. Bounds memory so iOS doesn't OOM.
function updateVisible() {
	const el = scrollEl.value
	if (!el || loading.value || error.value || opening.value) return
	const cRect = el.getBoundingClientRect()
	const margin = cRect.height
	let best = { i: 0, area: -1 }
	for (let i = 0; i < pageEls.length; i++) {
		const pel = pageEls[i]
		if (!pel) continue
		const r = pel.getBoundingClientRect()
		const near =
			r.bottom >= cRect.top - margin && r.top <= cRect.bottom + margin
		if (near) {
			renderPage(i)
			loadPageLinks(i)
		}
		else clearPage(i)
		const visible =
			Math.min(r.bottom, cRect.bottom) - Math.max(r.top, cRect.top)
		// On a tie (small pages, several wholly on screen) keep the current one.
		if (
			visible > best.area ||
			(visible === best.area && i === currentPage.value - 1)
		)
			best = { i, area: visible }
	}
	currentPage.value = best.i + 1
}

function scheduleIdleCleanup() {
	clearTimeout(idleCleanupTimer)
	idleCleanupTimer = setTimeout(() => {
		if (disposed || !pdfDoc) return
		// pdf.js refuses while a page draws: then after the next idle spell.
		pdfDoc.cleanup().catch(scheduleIdleCleanup)
	}, IDLE_CLEANUP_MS)
}

function scheduleUpdate() {
	if (rafId != null) return
	rafId = requestAnimationFrame(() => {
		rafId = null
		updateVisible()
	})
}

function nextFrame() {
	return new Promise((resolve) => requestAnimationFrame(() => resolve()))
}

function relayout() {
	// scale changed: drop every canvas, then re-render what's on screen.
	for (let i = 0; i < pageEls.length; i++) clearPage(i, false)
	scheduleUpdate()
}

function setScale(next) {
	const clamped = Math.min(MAX_SCALE, Math.max(MIN_SCALE, next))
	if (clamped === scale.value) return
	const anchor = scaleAnchor()
	scale.value = clamped
	nextTick(() => restoreScaleAnchor(anchor))
	if (uiManager) {
		tellScale()
		for (let i = 0; i < editorLayers.length; i++) updateEditorViewport(i)
	}
	nextFrame().then(relayout)
}

// Where the reader is on the current page, so a zoom keeps them on it: the
// viewport's top as a fraction of the page's height (or the pixel gap above the
// page when its top is still on screen), and the viewport's horizontal centre.
function scaleAnchor() {
	const el = scrollEl.value
	const i = currentPage.value - 1
	const pel = pageEls[i]
	const meta = pageMeta.value[i]
	if (!el || !pel || !meta) return null
	const h = Math.floor(meta.height * scale.value)
	const w = Math.floor(meta.width * scale.value)
	const above = el.scrollTop - pel.offsetTop
	return {
		i,
		gap: above < 0 ? above : null,
		y: above >= 0 && h > 0 ? above / h : 0,
		x: w > 0 ? (el.scrollLeft + el.clientWidth / 2 - pel.offsetLeft) / w : 0.5,
	}
}

function restoreScaleAnchor(anchor) {
	const el = scrollEl.value
	const pel = anchor && pageEls[anchor.i]
	const meta = anchor && pageMeta.value[anchor.i]
	if (!el || !pel || !meta) return
	const h = Math.floor(meta.height * scale.value)
	const w = Math.floor(meta.width * scale.value)
	el.scrollTop = pel.offsetTop + (anchor.gap ?? anchor.y * h)
	el.scrollLeft = pel.offsetLeft + anchor.x * w - el.clientWidth / 2
	currentPage.value = anchor.i + 1
}

function zoomIn() {
	setScale(scale.value * 1.25)
}
function zoomOut() {
	setScale(scale.value * 0.8)
}
let fittedScale = null // the scale fitWidth() last set
function fitWidth() {
	const el = scrollEl.value
	if (!el || !pageMeta.value.length) return
	const widest = Math.max(...pageMeta.value.map((m) => m.width))
	// leave room for scrollbar / padding
	const avail = el.clientWidth - 24
	if (widest > 0 && avail > 0) {
		setScale(avail / widest)
		fittedScale = scale.value
	}
}

// Each page's own size, read once the first page shows. Most documents' pages
// all match the first: then nothing changes. Else the pages take their sizes
// at once, the reader stays where they were, and an unzoomed view is refitted.
async function readPageSizes() {
	const meta = []
	try {
		for (let n = 1; n <= pageMeta.value.length; n++) {
			const vp = (await pdfDoc.getPage(n)).getViewport({ scale: 1 })
			meta.push({ width: vp.width, height: vp.height })
		}
	} catch (e) {
		return // closed meanwhile: pdf.js rejects once the document is destroyed
	}
	const old = pageMeta.value
	const same = (m, i) => m.width === old[i].width && m.height === old[i].height
	if (disposed || meta.every(same)) return
	const refit = scale.value === fittedScale
	const anchor = scaleAnchor()
	pageMeta.value = meta
	await nextTick()
	restoreScaleAnchor(anchor)
	if (refit) fitWidth()
	scheduleUpdate()
}

function goToPage(n) {
	const target = Math.min(numPages.value, Math.max(1, n))
	const pel = pageEls[target - 1]
	const el = scrollEl.value
	if (pel && el) {
		// .pdf-scroll is position: relative, so offsetTop is within it; keep the
		// container's 12px top padding above the page.
		el.scrollTop = pel.offsetTop - 12
		currentPage.value = target
		scheduleUpdate()
	}
}

// The Fit button: in full screen the whole current slide, otherwise its width.
function fit() {
	const page = currentPage.value
	if (isFullscreen.value) {
		fitPage(page)
		// A whole page per screen: line the slide up with the top too.
		nextTick(() => goToPage(page))
	} else fitWidth()
}

// Scale so the given page fits the viewport whole: one page per screen.
function fitPage(n = currentPage.value) {
	const el = scrollEl.value
	const meta = pageMeta.value[n - 1]
	if (!el || !meta) return
	const availW = el.clientWidth - 24
	const availH = el.clientHeight - 24
	if (availW > 0 && availH > 0) {
		setScale(Math.min(availW / meta.width, availH / meta.height))
	}
}

// --- jump to page ---
async function startPageInput() {
	if (!numPages.value) return
	pageInput.value = String(currentPage.value)
	editingPage.value = true
	await nextTick()
	pageInputEl.value?.focus()
	pageInputEl.value?.select()
}

function commitPageInput() {
	const n = parseInt(pageInput.value, 10)
	editingPage.value = false
	if (Number.isFinite(n)) goToPage(n) // goToPage clamps to 1..numPages
}

function cancelPageInput() {
	editingPage.value = false
}

// --- bookmarks (PDF outline) ---
async function loadOutline() {
	let raw
	try {
		raw = await pdfDoc.getOutline()
	} catch (e) {
		props.onOutline?.([])
		return // a broken outline shouldn't break the viewer
	}
	if (disposed) return
	if (!raw?.length) {
		props.onOutline?.([])
		return
	}

	// Destinations stay out of reactive state: they hold pdf.js object refs.
	const flat = []
	const dests = []
	const walk = (items, depth, parentId) => {
		for (const it of items) {
			const id = flat.length
			const children = it.items || []
			flat.push({
				id,
				title: (it.title || '').trim() || 'Untitled',
				page: null,
				depth,
				parentId,
				hasChildren: children.length > 0,
			})
			dests.push(it.dest)
			if (children.length) walk(children, depth + 1, id)
		}
	}
	walk(raw, 0, null)

	const pages = await Promise.all(dests.map(resolveDestPage))
	if (disposed) return
	flat.forEach((item, i) => (item.page = pages[i]))
	// Top level open, so its first level of children shows.
	expandedOutline.value = new Set(
		flat.filter((i) => i.depth === 0 && i.hasChildren).map((i) => i.id)
	)
	outline.value = flat
	props.onOutline?.(
		flat.map((item) => ({
			title: item.title,
			page: item.page,
			depth: item.depth,
			path: outlinePath(flat, item),
		}))
	)
}

// A destination is a name (looked up in the PDF) or an explicit array whose
// first entry is a page reference or a 0-based page index.
async function resolveDestPage(dest) {
	try {
		const explicit =
			typeof dest === 'string' ? await pdfDoc.getDestination(dest) : dest
		if (!Array.isArray(explicit)) return null
		const target = explicit[0]
		if (Number.isInteger(target)) return target + 1
		if (target && typeof target === 'object') {
			return (await pdfDoc.getPageIndex(target)) + 1
		}
	} catch (e) {
		/* unresolvable bookmark: shown, but not clickable */
	}
	return null
}

const visibleOutline = computed(() =>
	outline.value.filter((item) => {
		for (let p = item.parentId; p != null; p = outline.value[p].parentId) {
			if (!expandedOutline.value.has(p)) return false
		}
		return true
	})
)

// The bookmark for the current page: the last one starting on or before it.
const activeOutlineId = computed(() => {
	let best = null
	for (const item of outline.value) {
		if (item.page != null && item.page <= currentPage.value) {
			if (!best || item.page >= best.page) best = item
		}
	}
	return best?.id ?? null
})

function toggleOutlineItem(id) {
	const next = new Set(expandedOutline.value)
	if (next.has(id)) next.delete(id)
	else next.add(id)
	expandedOutline.value = next
}

// On narrow screens the panel covers the pages instead of sitting beside them.
function outlineOverlays() {
	return window.matchMedia('(max-width: 640px)').matches
}

async function togglePanel(which) {
	const wasOpen = !!panel.value
	panel.value = panel.value === which ? '' : which
	if (showSearch.value) {
		nextTick(() => searchInputEl.value?.focus())
		readAllTexts()
	}
	// Switching between bookmarks and search keeps the pane's width.
	if (outlineOverlays() || wasOpen === !!panel.value) return
	// The pages' width changed: refit and stay on the same page.
	const page = currentPage.value
	await nextFrame()
	if (isFullscreen.value) fitPage(page)
	else fitWidth()
	await nextFrame()
	await nextFrame()
	goToPage(page)
}

function openOutlineItem(item) {
	if (item.page != null) openPage(item.page)
}

function openPage(page) {
	goToPage(page)
	if (outlineOverlays()) panel.value = ''
}

// --- text search ---
const MAX_HITS = 500
const searchQuery = ref('')
const searchResults = ref([])
const searchInputEl = ref(null)
const searchProgress = ref(null) // the page being searched, while a search runs
const searchedFor = ref('')
const pageTexts = [] // page index -> a promise of its text, read once
let searchRun = 0

const searchStatus = computed(() => {
	if (searchProgress.value) {
		return __('Searching… page {0} of {1}').format(searchProgress.value, numPages.value)
	}
	if (!searchedFor.value) return ''
	const n = searchResults.value.length
	if (!n) return __('No results')
	return n >= MAX_HITS ? __('First {0} results').format(n) : __('{0} results').format(n)
})

// The search's matches, marked on each page drawn, while the search pane is open.
function markSearch(textDiv) {
	highlightMatches(textDiv, showSearch.value ? searchedFor.value : '')
}
watch([searchedFor, showSearch], () => {
	for (const entry of editorLayers) if (entry?.textDiv) markSearch(entry.textDiv)
})

function textOf(i) {
	pageTexts[i] ??= pdfDoc
		.getPage(i + 1)
		.then((page) => page.getTextContent())
		.then(
			(content) => pageText(content.items),
			() => '' // an unreadable page just has no matches
		)
	return pageTexts[i]
}

// Opening the search pane starts reading every page's text, so most of it is
// in by the time the query is typed. It goes on if the pane closes: what's
// read is kept, so the next search starts from it.
let readingTexts = false
async function readAllTexts() {
	if (readingTexts) return
	readingTexts = true
	for (let i = 0; i < numPages.value && pdfDoc; i++) {
		await textOf(i)
	}
	readingTexts = false
}

async function runSearch() {
	const run = ++searchRun
	const query = searchQuery.value
	searchResults.value = []
	searchedFor.value = query.trim()
	if (!searchedFor.value || !pdfDoc) return
	const hits = []
	for (let i = 0; i < numPages.value && hits.length < MAX_HITS; i++) {
		searchProgress.value = i + 1
		const text = await textOf(i)
		if (run !== searchRun || disposed) return // a newer search took over
		hits.push(...findInPage(text, query, i + 1))
		searchResults.value = hits.slice(0, MAX_HITS)
	}
	searchProgress.value = null
}

// pdf.js acts on the current page's layer (to paste, to take the focus back).
watch(currentPage, (pageNumber) => eventBus?.dispatch('pagechanging', { pageNumber }), {
	flush: 'sync',
})

// --- remembered position (lesson page only) ---
const POSITION_PREFIX = 'lms-pdf-page:'
let trackPosition = false

// localStorage can be full or blocked (e.g. private windows); then nothing is remembered.
function rememberedPage() {
	if (!props.positionKey) return 0
	try {
		const page = Math.floor(Number(localStorage.getItem(POSITION_PREFIX + props.positionKey)))
		return Number.isFinite(page) && page > 1 ? page : 0
	} catch (e) {
		return 0
	}
}

watch(currentPage, (page) => {
	if (!trackPosition || !props.positionKey) return
	try {
		localStorage.setItem(POSITION_PREFIX + props.positionKey, String(page))
	} catch (e) {
		/* storage full or blocked: not remembered */
	}
})

// --- links: page jumps, web links, and files that sat next to the PDF ---
async function loadPageLinks(i) {
	if (linksRequested.has(i) || !pdfDoc) return
	linksRequested.add(i)
	try {
		const page = await pdfDoc.getPage(i + 1)
		const annotations = (await page.getAnnotations?.()) || []
		if (disposed) return
		const viewport = page.getViewport({ scale: 1 })
		const convert = (rect) => viewport.convertToViewportRectangle(rect)
		const found = []
		const indexed = (await packageLinks).filter((l) => l.page === i + 1)
		if (disposed) return
		indexed.forEach((l, k) => {
			const box = toPdfLink(
				{ subtype: 'Link', rect: l.rect, unsafeUrl: l.target },
				convert,
				viewport.width,
				viewport.height,
				`m${i}-${k}`,
			)
			const target = l.exists && {
				kind: l.folder ? 'folder' : 'file',
				path: l.target,
				dest: parseFragment(l.dest),
			}
			if (box) found.push({ ...box, movie: l.kind === 'movie', target })
		})
		annotations.forEach((a, k) => {
			const link = toPdfLink(
				a,
				convert,
				viewport.width,
				viewport.height,
				`p${i}-${k}`
			)
			// A package PDF's file links come from its index, resolved.
			if (link && !(pkg && link.kind === 'file')) found.push(link)
		})
		if (found.length) links.value[i] = found
	} catch (e) {
		linksRequested.delete(i) // retried when the page next comes into view
	}
}

function pageLinks(i) {
	return links.value[i] || []
}

function linkBox(link) {
	return {
		left: link.left * 100 + '%',
		top: link.top * 100 + '%',
		width: link.width * 100 + '%',
		height: link.height * 100 + '%',
	}
}

async function followLink(link) {
	const page = await resolveDestPage(link.dest)
	if (page) goToPage(page)
}

// --- laser pointer (PdfViewer's own overlay; not a persisted annotation) ---
function selectTool(next) {
	if (next === 'laser') {
		// The laser and the editor modes are mutually exclusive.
		if (editorMode.value !== 'none') selectEditorMode(editorMode.value)
		tool.value = tool.value === 'laser' ? 'none' : 'laser'
		if (tool.value !== 'laser') hideLaser()
	}
}

function pointerPos(e, el = e.currentTarget) {
	const rect = el.getBoundingClientRect()
	return [
		(e.clientX - rect.left) / rect.width,
		(e.clientY - rect.top) / rect.width,
	]
}

function onLaserDown(e, i) {
	if (tool.value !== 'laser' || e.button > 0) return
	moveLaser(i, pointerPos(e))
}

function onLaserMove(e, i) {
	if (
		tool.value !== 'laser' ||
		(e.pointerType !== 'mouse' && e.buttons === 0)
	)
		return
	moveLaser(i, pointerPos(e))
}

function onLaserUp(e, i) {
	// A finger or stylus lifted: the laser goes away; a mouse keeps pointing.
	if (tool.value === 'laser' && e.pointerType !== 'mouse') hideLaser()
}

function onLaserLeave(e, i) {
	if (laser.page === i && e.pointerType === 'mouse') hideLaser()
}

function moveLaser(i, p) {
	if (laser.page !== i) laser.trail = []
	laser.page = i
	laser.x = p[0]
	laser.y = p[1]
	laser.trail.push([p[0], p[1], performance.now()])
	if (laserRaf == null) laserRaf = requestAnimationFrame(fadeLaser)
	// Hidden again once the pointer rests; the next movement brings it back.
	clearTimeout(laserIdleTimer)
	laserIdleTimer = setTimeout(hideLaser, LASER_IDLE_MS)
}

// Drops trail points older than LASER_TRAIL_MS, so the trail fades behind the dot.
function fadeLaser() {
	const now = performance.now()
	laser.trail = laser.trail.filter((t) => now - t[2] < LASER_TRAIL_MS)
	laserRaf = laser.trail.length ? requestAnimationFrame(fadeLaser) : null
}

function hideLaser() {
	clearTimeout(laserIdleTimer)
	laser.page = -1
	laser.trail = []
}

// --- full screen ---
// iPhone Safari has no element Fullscreen API, so there the block falls back to
// a fixed overlay covering the viewport (same class, no browser full screen).
function fullscreenElement() {
	return document.fullscreenElement || document.webkitFullscreenElement || null
}

function toggleFullscreen() {
	if (isFullscreen.value) exitFullscreen()
	else enterFullscreen()
}

function enterFullscreen() {
	const el = rootEl.value
	if (!el) return
	const request = el.requestFullscreen || el.webkitRequestFullscreen
	if (request) {
		// onFullscreenChange does the rest once the browser has switched.
		Promise.resolve(request.call(el)).catch(() => setFullscreen(true))
	} else {
		setFullscreen(true)
	}
}

function exitFullscreen() {
	if (fullscreenElement() === rootEl.value) {
		const exit = document.exitFullscreen || document.webkitExitFullscreen
		exit?.call(document)
	} else {
		setFullscreen(false)
	}
}

function onFullscreenChange() {
	const active = fullscreenElement() === rootEl.value
	if (active !== isFullscreen.value) setFullscreen(active)
}

async function setFullscreen(active) {
	const page = currentPage.value
	isFullscreen.value = active
	// Full screen is for presenting: if the laser was switched off, bring it
	// back (mouse or trackpad only). A tool picked by hand (pen) stays.
	if (active && tool.value === 'none' && editorMode.value === 'none' && hasMouse())
		tool.value = 'laser'
	if (active) document.addEventListener('keydown', onFullscreenKey)
	else document.removeEventListener('keydown', onFullscreenKey)
	// Wait for the new size to apply, rescale, then return to the same page.
	await nextFrame()
	if (active) fitPage(page)
	else fitWidth()
	await nextFrame()
	await nextFrame()
	goToPage(page)
}

const isTyping = (el) =>
	el instanceof HTMLInputElement ||
	el instanceof HTMLTextAreaElement ||
	!!el?.isContentEditable

// The letters in the tools' titles.
function pickToolByKey(e) {
	const key = e.key.toLowerCase()
	const mode = { p: 'ink', h: 'highlight', t: 'freetext' }[key]
	if (key === 'l') selectTool('laser')
	else if (mode && props.editable) selectEditorMode(mode)
	else return false
	e.preventDefault()
	return true
}

// Outside full screen the letters work once the viewer has the focus.
function onViewerKey(e) {
	if (isFullscreen.value || isTyping(e.target)) return
	if (!e.altKey && !e.ctrlKey && !e.metaKey) pickToolByKey(e)
}

// Arrow keys, PageUp/PageDown (what presentation clickers send), Space, Home, End.
function onFullscreenKey(e) {
	// Typing in the page number input (or a FreeText editor): leave its keys alone.
	if (isTyping(e.target)) return
	if (e.altKey || e.ctrlKey || e.metaKey) return // undo, redo: pdfEditorManager
	if (pickToolByKey(e)) return
	// The arrows move a selected annotation, not the page.
	if (e.key.startsWith('Arrow') && uiManager?.hasSelection) return
	const keys = {
		ArrowRight: currentPage.value + 1,
		ArrowDown: currentPage.value + 1,
		PageDown: currentPage.value + 1,
		' ': e.shiftKey ? currentPage.value - 1 : currentPage.value + 1,
		ArrowLeft: currentPage.value - 1,
		ArrowUp: currentPage.value - 1,
		PageUp: currentPage.value - 1,
		Home: 1,
		End: numPages.value,
	}
	if (e.key === 'Escape' && !fullscreenElement()) {
		// Overlay fallback: the browser won't handle Esc for us.
		e.preventDefault()
		setFullscreen(false)
	} else if (e.key in keys) {
		e.preventDefault()
		goToPage(keys[e.key])
	}
}

document.addEventListener('fullscreenchange', onFullscreenChange)
document.addEventListener('webkitfullscreenchange', onFullscreenChange)
document.addEventListener('visibilitychange', flushWhenHidden)
window.addEventListener('beforeunload', finishAndFlush)

// Who may annotate can change while the PDF is open (a grade locks it).
watch(
	() => props.editable,
	(editable) => {
		if (!editable && editorMode.value !== 'none') selectEditorMode(editorMode.value)
		for (const entry of editorLayers)
			entry?.wrapperDiv.toggleAttribute('inert', !editable)
	}
)
watch(
	() => props.annotationPersistence,
	(how) => (autosave.value = how === 'optional-on' || how === 'forced')
)
// A reader's annotations can come, change or go after the PDF has loaded (held
// results). An evaluator's own saves come back here too: those are shown already.
watch(
	() => JSON.stringify(props.initialAnnotations),
	() => {
		if (props.editable || loading.value || !pdfDoc) return
		for (let i = 0; i < numPages.value; i++)
			for (const editor of uiManager?.getEditors(i) ?? []) editor.remove()
		applyInitialAnnotations(props.initialAnnotations)
		for (let i = 0; i < pageEls.length; i++) clearPage(i)
		scheduleUpdate()
	}
)

acquireWorker()
load()

onBeforeUnmount(() => {
	// Before anything is torn down: edits made right before leaving still land.
	finishAndFlush()
	disposed = true
	document.removeEventListener('visibilitychange', flushWhenHidden)
	window.removeEventListener('beforeunload', finishAndFlush)
	document.removeEventListener('fullscreenchange', onFullscreenChange)
	document.removeEventListener('webkitfullscreenchange', onFullscreenChange)
	document.removeEventListener('keydown', onFullscreenKey)
	if (fullscreenElement() === rootEl.value) {
		const exit = document.exitFullscreen || document.webkitExitFullscreen
		exit?.call(document)
	}
	if (rafId != null) cancelAnimationFrame(rafId)
	if (laserRaf != null) cancelAnimationFrame(laserRaf)
	clearTimeout(laserIdleTimer)
	clearTimeout(idleCleanupTimer)
	for (let i = 0; i < renderTasks.length; i++) {
		try {
			renderTasks[i]?.cancel()
		} catch (e) {
			/* already settled */
		}
	}
	for (let i = 0; i < editorLayers.length; i++) destroyEditorLayer(i)
	renderTasks = []
	editorLayers = []
	try {
		uiManager?.destroy()
	} catch (e) {
		/* noop */
	}
	uiManager = null
	eventBus = null
	l10n = null
	try {
		pdfDoc?.destroy()
		// A load that never resolved leaves pdfDoc null, so cancel the task too.
		task?.destroy()
	} catch (e) {
		/* noop */
	}
	pdfDoc = null
	task = null
	releaseWorker()
})

defineExpose({ fitWidth, goToPage, toggleFullscreen })
</script>

<script>
// Module-scoped so every PdfViewer instance shares one pdf.js worker.
let sharedWorker = null
let sharedWorkerRefs = 0
// The pdf.js-side wrapper for `sharedWorker`. Owned here, never by a loading
// task, so one document's destroy() can't tear it out from under another's.
let sharedPdfWorker = null
</script>

<style scoped>
.pdf-block {
	border-radius: var(--radius-7);
	overflow: hidden;
	background: var(--surface-gray-1);
}
.pdf-toolbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 6px 8px;
	border-bottom: 1px solid var(--outline-gray-2);
	background: var(--surface-base);
}
.pdf-toolbar-group {
	display: flex;
	align-items: center;
	gap: 4px;
}
.pdf-btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	height: 28px;
	min-width: 28px;
	padding: 0 6px;
	border-radius: 6px;
	color: var(--ink-gray-7);
	background: transparent;
	cursor: pointer;
	border: none;
}
.pdf-btn:hover:not(:disabled) {
	background: var(--surface-gray-2);
}
.pdf-btn:disabled {
	opacity: 0.4;
	cursor: default;
}
.pdf-page-indicator--jump {
	cursor: pointer;
	user-select: none;
	border: none;
	border-radius: 4px;
	padding: 2px 4px;
	background: transparent;
	font: inherit;
}
.pdf-page-indicator--jump:hover:not(:disabled) {
	background: var(--surface-gray-2);
}
.pdf-page-indicator--jump:disabled {
	cursor: default;
}
form.pdf-page-indicator {
	display: inline-flex;
	align-items: center;
	gap: 4px;
}
.pdf-page-input {
	width: 3.5em;
	height: 24px;
	padding: 0 4px;
	border: 1px solid var(--outline-gray-3);
	border-radius: 4px;
	background: var(--surface-base);
	color: var(--ink-gray-9);
	font: inherit;
	text-align: center;
	-moz-appearance: textfield;
	appearance: textfield;
}
.pdf-page-input::-webkit-outer-spin-button,
.pdf-page-input::-webkit-inner-spin-button {
	-webkit-appearance: none;
	margin: 0;
}
.pdf-page-indicator {
	min-width: 56px;
	text-align: center;
	font-size: 13px;
	color: var(--ink-gray-7);
	font-variant-numeric: tabular-nums;
}
.pdf-body {
	position: relative;
	display: flex;
	height: 700px;
	max-height: 80vh;
}
.pdf-scroll {
	position: relative;
	outline: none; /* takes the focus back from a deleted annotation */
	flex: 1 1 auto;
	min-width: 0;
	overflow: auto;
	display: flex;
	flex-direction: column;
	align-items: center;
	gap: 12px;
	padding: 12px;
	/* Keep the browser's native pinch-zoom and panning on touch devices. */
	touch-action: pan-x pan-y pinch-zoom;
	-webkit-overflow-scrolling: touch;
}
/* Full screen: browser full screen, or a fixed overlay where that's unsupported. */
.pdf-block--fullscreen {
	position: fixed;
	inset: 0;
	z-index: 1000;
	display: flex;
	flex-direction: column;
	width: 100vw;
	height: 100vh;
	height: 100dvh;
	margin: 0;
	border-radius: 0;
}
.pdf-block--fullscreen .pdf-body {
	flex: 1 1 auto;
	min-height: 0;
	height: auto;
	max-height: none;
}
/* Else a stroke selects the text under it, and the next one, started on that
   selection, becomes the browser's drag and stops. */
.pdf-scroll--drawing :deep(.textLayer),
.pdf-scroll.noUserSelect {
	user-select: none;
}
.pdf-block--fullscreen .pdf-scroll {
	background: var(--surface-gray-7);
}
.pdf-btn--active {
	background: var(--surface-gray-3);
	color: var(--ink-gray-9);
}
.pdf-toc {
	flex: 0 0 260px;
	overflow-y: auto;
	padding: 6px 4px;
	border-inline-end: 1px solid var(--outline-gray-2);
	background: var(--surface-base);
	font-size: 13px;
}
.pdf-toc-item {
	display: flex;
	align-items: center;
	gap: 2px;
	border-radius: 6px;
}
.pdf-toc-item--active {
	background: var(--surface-gray-2);
}
.pdf-toc-item--active .pdf-toc-link {
	color: var(--ink-gray-9);
	font-weight: 500;
}
.pdf-toc-twisty {
	flex: 0 0 20px;
	height: 20px;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	padding: 0;
	border: none;
	border-radius: 4px;
	background: transparent;
	color: var(--ink-gray-5);
	cursor: pointer;
}
span.pdf-toc-twisty {
	cursor: default;
}
.pdf-toc-link {
	flex: 1 1 auto;
	min-width: 0;
	padding: 4px 6px;
	border: none;
	border-radius: 6px;
	background: transparent;
	color: var(--ink-gray-7);
	font: inherit;
	text-align: start;
	white-space: nowrap;
	overflow: hidden;
	text-overflow: ellipsis;
	cursor: pointer;
}
.pdf-toc-link:hover:not(:disabled) {
	background: var(--surface-gray-2);
}
.pdf-toc-link:disabled {
	opacity: 0.5;
	cursor: default;
}
.pdf-search-form {
	padding: 2px 2px 6px;
}
.pdf-search-input {
	width: 100%;
	padding: 4px 8px;
	border: 1px solid var(--outline-gray-2);
	border-radius: 6px;
	background: var(--surface-base);
	color: var(--ink-gray-9);
	font: inherit;
}
.pdf-search-status {
	padding: 0 6px 4px;
	color: var(--ink-gray-5);
	font-size: 12px;
}
.pdf-search-hit {
	display: block;
	width: 100%;
	white-space: normal;
	font-size: 12px;
}
.pdf-search-hit--active {
	background: var(--surface-gray-2);
}
.pdf-search-page {
	display: block;
	color: var(--ink-gray-5);
	font-size: 11px;
}
.pdf-search-hit mark {
	background: var(--surface-amber-2);
	color: inherit;
	border-radius: 2px;
}
@media (max-width: 640px) {
	.pdf-toc {
		position: absolute;
		inset-block: 0;
		inset-inline-start: 0;
		z-index: 2;
		width: min(85%, 300px);
		box-shadow: var(--elevation-md);
	}
}
.pdf-page {
	position: relative;
	/* The page substrate is paper, white in either theme; the canvas pdf.js
	   draws covers it entirely once the page has rendered. */
	background: #fff; /* token-exempt: paper */
	box-shadow: var(--elevation-sm);
	flex: 0 0 auto;
}
.pdf-canvas-wrapper {
	position: relative;
	width: 100%;
	height: 100%;
}
.pdf-canvas-wrapper canvas {
	display: block;
}
/* The editor layer — pdf.js's own styling comes from pdf_viewer.css, imported
   above. We pin its position so it covers the canvas. */
:deep(.annotationEditorLayer) {
	position: absolute !important;
	inset: 0;
}
/* pdf.js's drawn ink and highlights. Its own viewer keeps them beneath the
   text and editor layers; here pdf.js appends them after, so they'd catch the
   pointer meant for the text layer (the highlighter) or an editor. */
:deep(.canvasWrapper > svg) {
	pointer-events: none;
}
/* pdf.js's edit toolbar inherits the page's scaled font size; its icons,
   inline, would sit on a line far taller than the button, out of sight.
   (!important: pdf.js's own rule for it is the more specific.) */
:deep(.editToolbar .buttons .delete::before) {
	display: block !important;
}
/* A highlight's colour button: its swatch opens the colours; the arrow beside
   it only adds width. */
:deep(.highlightEditor .editToolbar .buttons .colorPicker::after) {
	display: none;
}
/* pdf.js styles a toolbar colour picker for highlights only: the same for
   ours, on pen strokes and text boxes. */
:deep(:is(.inkEditor, .freeTextEditor) .editToolbar .buttons .colorPicker) {
	position: relative;
	display: flex;
	align-items: center;
	justify-content: center;
	width: auto;
	padding: 4px;
}
:deep(:is(.inkEditor, .freeTextEditor) .editToolbar .colorPicker .dropdown) {
	position: absolute;
	inset-block-start: calc(100% + 4px);
	display: flex;
	flex-direction: column;
	align-items: center;
	gap: 11px;
	width: calc(100% + 2 * var(--editor-toolbar-padding));
	padding-block: 8px;
	border: 1px solid var(--editor-toolbar-border-color);
	border-radius: 6px;
	background-color: var(--editor-toolbar-bg-color);
	box-shadow: var(--editor-toolbar-shadow);
}
:deep(.editToolbar .lms-toolbarControls) {
	display: flex;
	align-items: stretch;
}
/* The toolbar inherits the page's scaled font size: the number sets its own. */
:deep(.editToolbar .sizePicker .sizeValue) {
	min-width: 28px;
	padding: 0 4px;
	border: none;
	background: none;
	color: var(--editor-toolbar-fg-color);
	font-size: 12px;
	line-height: 1;
	font-variant-numeric: tabular-nums;
	cursor: pointer;
}
:deep(.editToolbar .sizePicker .dropdown input) {
	writing-mode: vertical-lr;
	direction: rtl; /* bigger upwards */
	width: 20px;
	height: 120px;
}
:deep(:is(.inkEditor, .freeTextEditor) .editToolbar .colorPicker .dropdown.hidden) {
	display: none;
}
:deep(:is(.inkEditor, .freeTextEditor) .editToolbar .colorPicker .dropdown button) {
	display: flex;
	justify-content: center;
	width: 100%;
	border: none;
	background: none;
	cursor: pointer;
}
:deep(
		:is(.inkEditor, .freeTextEditor)
			.editToolbar
			.colorPicker
			.dropdown
			button[aria-selected='true']
			> .swatch
	) {
	outline: 2px solid var(--selected-outline-color);
}
:deep(
		:is(.inkEditor, .freeTextEditor)
			.editToolbar
			.colorPicker
			.dropdown
			button:is(:hover, :focus-visible)
			> .swatch
	) {
	outline: 2px solid var(--hover-outline-color);
}
.pdf-tool {
	position: relative;
	display: inline-flex;
}
.pdf-color-menu {
	position: absolute;
	top: 100%; /* no gap: the pointer moves from the tool onto its colours */
	left: 50%;
	z-index: 20;
	display: flex;
	gap: 4px;
	padding: 6px;
	transform: translateX(-50%);
	border-radius: 8px;
	background: var(--surface-base);
	box-shadow: var(--elevation-md);
}
.pdf-size {
	display: flex;
	align-items: center;
	gap: 6px;
	padding-inline: 6px 2px;
	font-size: 12px;
	color: var(--ink-gray-7);
	font-variant-numeric: tabular-nums;
}
.pdf-size input {
	width: 96px;
}
.pdf-size span {
	min-width: 2ch;
	text-align: end;
}
.pdf-comment-pin {
	position: absolute;
	z-index: 15;
	display: flex;
	align-items: center;
	justify-content: center;
	width: 24px;
	height: 24px;
	padding: 0;
	transform: translate(-50%, -50%);
	border: 1px solid #b08800; /* token-exempt: a sticky note on paper */
	border-radius: 6px;
	background: #ffd43b; /* token-exempt: a sticky note on paper */
	color: #212529; /* token-exempt: a sticky note on paper */
	cursor: pointer;
}
.pdf-comment {
	position: absolute;
	z-index: 16;
	width: 220px;
	padding: 8px;
	margin: 14px 0 0 14px;
	border-radius: 8px;
	background: var(--surface-base);
	color: var(--ink-gray-9);
	box-shadow: var(--elevation-md);
}
.pdf-comment--left {
	/* Near the right edge: open to the pin's left, so the page doesn't clip it. */
	transform: translateX(calc(-100% - 28px));
}
.pdf-comment-text {
	width: 100%;
	margin: 0;
	padding: 4px 6px;
	border: 1px solid var(--outline-gray-2);
	border-radius: 6px;
	background: var(--surface-gray-1);
	color: var(--ink-gray-9);
	font-size: 13px;
	white-space: pre-wrap;
	resize: vertical;
}
p.pdf-comment-text {
	border: none;
	background: none;
	padding: 0;
}
/* One line: a long name shortens, the date stays whole. */
.pdf-comment-author {
	display: flex;
	justify-content: space-between;
	gap: 8px;
	margin: 0 0 4px;
	white-space: nowrap;
	font-size: 12px;
	font-weight: 500;
	color: var(--ink-gray-6);
}
.pdf-comment-author span {
	overflow: hidden;
	text-overflow: ellipsis;
}
.pdf-comment-actions {
	display: flex;
	justify-content: flex-end;
	gap: 8px;
	margin-top: 6px;
}
.pdf-comment-action {
	font-size: 12px;
	color: var(--ink-gray-7);
}
/* Laser overlay: never participates in pointer capture. */
.pdf-laser {
	position: absolute;
	inset: 0;
	width: 100%;
	height: 100%;
	pointer-events: none;
	overflow: visible;
}
/* The laser is red on paper in either theme. */
.pdf-laser-dot {
	fill: #ff2d2d; /* token-exempt: laser on paper */
}
.pdf-laser-trail {
	fill: none;
	stroke: #ff2d2d; /* token-exempt: laser on paper */
	stroke-opacity: 0.45;
	stroke-linecap: round;
	stroke-linejoin: round;
}
/* Links sit above the editor layer. With an editor active they're switched off
   so the editor can own pointer events on the page. */
.pdf-links {
	position: absolute;
	inset: 0;
	pointer-events: none;
}
.pdf-link {
	position: absolute;
	pointer-events: auto;
	cursor: pointer;
	border-radius: 2px;
}
.pdf-link:hover,
.pdf-link:focus-visible {
	background: var(--surface-blue-2);
	opacity: 0.35;
	outline: none;
}
.pdf-link--missing {
	cursor: not-allowed;
}
.pdf-link--movie {
	display: flex;
	align-items: center;
	justify-content: center;
	color: var(--ink-gray-9);
	background: var(--surface-gray-3);
	opacity: 0.75;
}
.pdf-links--off .pdf-link {
	pointer-events: none;
}
.pdf-swatch {
	width: 18px;
	height: 18px;
	margin: 0 2px;
	padding: 0;
	border: 2px solid var(--surface-base);
	border-radius: 50%;
	box-shadow: 0 0 0 1px var(--outline-gray-3);
	cursor: pointer;
}
.pdf-swatch--active {
	box-shadow: 0 0 0 2px var(--ink-gray-9);
}
.pdf-status {
	display: flex;
	align-items: center;
	gap: 8px;
	padding: 40px 12px;
	color: var(--ink-gray-6);
	font-size: 14px;
}
.pdf-error {
	flex-direction: column;
}
.pdf-status--over {
	position: absolute;
	inset: 0 0 auto;
	justify-content: center;
}
.pdf-scroll--opening > .pdf-page {
	visibility: hidden;
}
.pdf-fallback-link,
.pdf-status a {
	color: var(--ink-blue-5);
	text-decoration: underline;
}
.pdf-spin {
	animation: pdf-spin 1s linear infinite;
}
@keyframes pdf-spin {
	to {
		transform: rotate(360deg);
	}
}
</style>
