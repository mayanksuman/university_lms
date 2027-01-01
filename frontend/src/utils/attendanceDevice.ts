// Fork: this phone's attendance keys (lms/lms/minute_paper.py): an ECDSA P-256
// key WebCrypto keeps non-extractable, so it can't be copied off the phone, and an ML-DSA-65
// key for quantum resistance. WebCrypto has no ML-DSA in Safari yet, so that one is
// @noble/post-quantum, its 32-byte seed kept encrypted under a non-extractable AES key.
// Every message is a JSON array, signed by both as the exact UTF-8 bytes sent.
import { attendanceCall } from '@/utils/attendanceCall'

type Stored = {
	ecdsa: CryptoKeyPair
	spki: Uint8Array
	mldsaPublic: Uint8Array
	seed: ArrayBuffer // AES-GCM ciphertext of the ML-DSA seed
	iv: Uint8Array
	aes: CryptoKey
	keyId: string
}

export type Device = {
	keyId: string
	sign: (items: string[]) => Promise<Signed>
}
export type Signed = {
	message: string
	ecdsa_signature: string
	mldsa_signature: string
}

const DB = 'lms-attendance'
const STORE = 'keys'
const KEY = 'device'

function idb<T>(
	mode: IDBTransactionMode,
	run: (store: IDBObjectStore) => IDBRequest
): Promise<T> {
	return new Promise((resolve, reject) => {
		const open = indexedDB.open(DB, 1)
		open.onupgradeneeded = () => open.result.createObjectStore(STORE)
		open.onerror = () => reject(open.error)
		open.onsuccess = () => {
			const request = run(
				open.result.transaction(STORE, mode).objectStore(STORE)
			)
			request.onsuccess = () => resolve(request.result as T)
			request.onerror = () => reject(request.error)
		}
	})
}

export const b64 = (bytes: Uint8Array) =>
	btoa(String.fromCharCode(...bytes))
		.replace(/\+/g, '-')
		.replace(/\//g, '_')
		.replace(/=+$/, '')

async function keyId(spki: Uint8Array, mldsaPublic: Uint8Array) {
	const joined = new Uint8Array([...spki, ...mldsaPublic])
	const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', joined))
	return [...digest.slice(0, 8)]
		.map((b) => b.toString(16).padStart(2, '0'))
		.join('')
}

async function mldsa() {
	return (await import('@noble/post-quantum/ml-dsa.js')).ml_dsa65
}

function device(stored: Stored): Device {
	return {
		keyId: stored.keyId,
		async sign(items) {
			const message = JSON.stringify(items)
			const data = new TextEncoder().encode(message)
			const ecdsa = new Uint8Array(
				await crypto.subtle.sign(
					{ name: 'ECDSA', hash: 'SHA-256' },
					stored.ecdsa.privateKey,
					data
				)
			)
			const seed = new Uint8Array(
				await crypto.subtle.decrypt(
					{ name: 'AES-GCM', iv: stored.iv as BufferSource },
					stored.aes,
					stored.seed
				)
			)
			const ml = await mldsa()
			const signature = ml.sign(data, ml.keygen(seed).secretKey)
			seed.fill(0)
			return {
				message,
				ecdsa_signature: b64(ecdsa),
				mldsa_signature: b64(signature),
			}
		},
	}
}

/** This install's keys, or null before the phone is set up. */
export async function loadDevice(): Promise<Device | null> {
	const stored = await idb<Stored | undefined>('readonly', (s) =>
		s.get(KEY)
	).catch(() => undefined)
	return stored ? device(stored) : null
}

async function createKeys(): Promise<Stored> {
	const ecdsa = await crypto.subtle.generateKey(
		{ name: 'ECDSA', namedCurve: 'P-256' },
		false,
		['sign', 'verify']
	)
	const spki = new Uint8Array(
		await crypto.subtle.exportKey('spki', ecdsa.publicKey)
	)
	const seed = crypto.getRandomValues(new Uint8Array(32))
	const mldsaPublic = (await mldsa()).keygen(seed).publicKey
	const aes = await crypto.subtle.generateKey(
		{ name: 'AES-GCM', length: 256 },
		false,
		['encrypt', 'decrypt']
	)
	const iv = crypto.getRandomValues(new Uint8Array(12))
	const sealed = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, aes, seed)
	seed.fill(0)
	return {
		ecdsa,
		spki,
		mldsaPublic,
		seed: sealed,
		iv,
		aes,
		keyId: await keyId(spki, mldsaPublic),
	}
}

/** Register this install's keys for the logged-in student, making them first if
 * there are none (or `fresh`, after a revoke). A retry reuses the stored keys, so a
 * lost answer doesn't leave a second device. Returns the device's status and, if
 * Pending, its approval code. */
export async function registerDevice(student: string, fresh = false) {
	let stored = fresh
		? undefined
		: await idb<Stored | undefined>('readonly', (s) => s.get(KEY)).catch(
				() => undefined
		  )
	if (!stored) {
		stored = await createKeys()
		await idb('readwrite', (s) => s.put(stored, KEY))
	}
	navigator.storage?.persist?.().catch(() => {})
	const challenge: string = await attendanceCall(
		'minute_paper.device_challenge'
	)
	const signed = await device(stored).sign([
		'lms-attendance/register/v1',
		student,
		challenge,
		b64(stored.spki),
		b64(stored.mldsaPublic),
	])
	return attendanceCall('minute_paper.device_register', signed)
}

/** The installed app, not a browser tab (guidance only: the keys are the check). */
export const isInstalledApp = () =>
	window.matchMedia?.('(display-mode: standalone)').matches ||
	(navigator as any).standalone === true
