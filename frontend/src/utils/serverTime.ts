import { ref } from 'vue'

// A phone's clock can be off, so class start and end checks use the server's: the
// Date header of one read-only ping, fetched once. Reactive, so cards re-check when it lands.
const offset = ref(0)
let synced = false

async function sync() {
	const sent = Date.now()
	const response = await fetch('/api/method/ping')
	const server = Date.parse(response.headers.get('Date') || '')
	// The header is whole seconds, stamped somewhere between sending and receiving.
	if (!Number.isNaN(server)) offset.value = server - (sent + Date.now()) / 2
}

export function serverNow(): Date {
	if (!synced) {
		synced = true
		sync().catch(() => {}) // the device clock stands in if the ping fails
	}
	return new Date(Date.now() + offset.value)
}
