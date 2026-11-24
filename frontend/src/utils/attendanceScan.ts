// Read the attendance code from a photo the system camera took (<input capture>), so the
// app never asks for camera permission (spec MP-21). zxing-wasm, since Safari has no
// BarcodeDetector; its .wasm is served from our own assets, not a CDN.
import { prepareZXingModule, readBarcodes } from 'zxing-wasm/reader'
import wasmUrl from 'zxing-wasm/reader/zxing_reader.wasm?url'

let prepared = false

/** Fetch the reader ahead of need (the registration screen does), so 200 phones don't
 * download it at once in the lecture hall. */
export function prepareReader() {
	if (prepared) return
	prepared = true
	prepareZXingModule({
		overrides: {
			locateFile: (path: string, prefix: string) =>
				path.endsWith('.wasm') ? wasmUrl : prefix + path,
		},
		fireImmediately: true,
	})
}

const LONG_SIDE = 1600

function pixels(bitmap: ImageBitmap, crop = 1): ImageData {
	const sw = bitmap.width * crop
	const sh = bitmap.height * crop
	const scale = Math.min(1, LONG_SIDE / Math.max(sw, sh))
	const canvas = document.createElement('canvas')
	canvas.width = Math.round(sw * scale)
	canvas.height = Math.round(sh * scale)
	const context = canvas.getContext('2d')!
	context.drawImage(
		bitmap,
		(bitmap.width - sw) / 2,
		(bitmap.height - sh) / 2,
		sw,
		sh,
		0,
		0,
		canvas.width,
		canvas.height,
	)
	return context.getImageData(0, 0, canvas.width, canvas.height)
}

/** The QR code's text in the photo, or null. Tries the whole frame, then its centre. */
export async function readCode(photo: Blob): Promise<string | null> {
	prepareReader()
	const bitmap = await createImageBitmap(photo)
	try {
		for (const crop of [1, 0.5]) {
			const [found] = await readBarcodes(pixels(bitmap, crop), {
				formats: ['QRCode'],
				tryHarder: true,
				tryInvert: true, // a dark-mode projector shows the code light on dark
				maxNumberOfSymbols: 1,
			})
			if (found?.text) return found.text
		}
		return null
	} finally {
		bitmap.close()
	}
}
