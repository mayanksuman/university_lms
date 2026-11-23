// The Enroll Students dialog's new members (lms/lms/batch_csv_enrollment.py): a CSV
// adds its rows to the list, the list shows every member's roll number, and an
// email with no account yet is made a member (and sent Frappe's set-password link)
// just before the dialog enrolls everyone as usual. An account's name is not its
// email (users are named by a random hash), so the dialog enrolls each email by
// the account name the server gives back: idOf.
import { call } from 'frappe-ui'
import { watchDebounced } from '@vueuse/core'
import { computed, reactive, ref, type Ref } from 'vue'
import { MAX_STUDENTS, mergeMembers } from '@/components/Enrollment/enrollment'
import type { EnrollTarget } from '@/types'
import type { CsvLearner } from '@/utils/csvEnrollment'

interface Details {
	full_name: string
	roll_number: string
}

interface Account extends Details {
	/** The User's name, the one to enroll. */
	name: string
}

const keyOf = (email: string) => email.trim().toLowerCase()

export function useNewMembers(
	members: Ref<string[]>,
	target: () => EnrollTarget | null,
) {
	/** What a CSV row said about each email. */
	const fromCsv = reactive(new Map<string, Details>())
	/** Each looked-up email's account, or null when it has none: a new member. */
	const accounts = reactive(new Map<string, Details | null>())
	/** Each email's account name, once looked up or made. */
	const ids = reactive(new Map<string, string>())

	const lookUp = async () => {
		const missing = members.value.filter((m) => !accounts.has(keyOf(m)))
		if (!missing.length) return
		const where = target()
		if (!where) return
		const found: Record<string, Account> = await call(
			'lms.lms.batch_csv_enrollment.get_members',
			{ emails: JSON.stringify(missing), doctype: where.doctype, name: where.name },
		)
		for (const email of missing) {
			const account = found[keyOf(email)]
			accounts.set(keyOf(email), account ?? null)
			if (account?.name) ids.set(keyOf(email), account.name)
		}
	}
	watchDebounced(members, () => lookUp().catch(() => {}), {
		debounce: 200,
		immediate: true,
	})

	const isNew = (member: string) => accounts.get(keyOf(member)) === null
	const nameOf = (member: string) =>
		accounts.get(keyOf(member))?.full_name ||
		fromCsv.get(keyOf(member))?.full_name ||
		''
	/** The CSV's roll number wins: the batch's list is the official one. */
	const rollOf = (member: string) =>
		fromCsv.get(keyOf(member))?.roll_number ||
		accounts.get(keyOf(member))?.roll_number ||
		''
	/** An existing account's roll number that enrolling will replace by the CSV's, or null. */
	const rollChange = (member: string): { from: string; to: string } | null => {
		const from = accounts.get(keyOf(member))?.roll_number || ''
		const to = fromCsv.get(keyOf(member))?.roll_number?.trim() || ''
		if (!from || !to || from.toLowerCase() === to.toLowerCase()) return null
		return { from, to }
	}
	/** The account name to enroll a member by: theirs once known, else what the list holds. */
	const idOf = (member: string) => ids.get(keyOf(member)) ?? member
	const newOnes = computed(() => members.value.filter(isNew))
	const creating = ref(false)

	/** A CSV's rows join the list; how many didn't fit under the dialog's cap. */
	const add = (learners: CsvLearner[]): number => {
		for (const l of learners)
			fromCsv.set(keyOf(l.email), {
				full_name: l.full_name,
				roll_number: l.roll_number,
			})
		const { members: next, overflow } = mergeMembers(
			members.value,
			learners.map((l) => keyOf(l.email)),
			MAX_STUDENTS,
		)
		members.value = next
		return overflow
	}

	/** Make each new email a member, one after another; those that failed, with why. */
	const create = async (): Promise<{ member: string; message: string }[]> => {
		const batch = target()
		const failed: { member: string; message: string }[] = []
		if (batch?.doctype !== 'LMS Batch') return failed
		creating.value = true
		for (const member of [...newOnes.value]) {
			const row = fromCsv.get(keyOf(member))
			try {
				const name: string = await call(
					'lms.lms.batch_csv_enrollment.create_member',
					{
						batch: batch.name,
						email: member,
						full_name: row?.full_name ?? '',
						roll_number: row?.roll_number ?? '',
					},
				)
				accounts.set(keyOf(member), row ?? { full_name: '', roll_number: '' })
				if (name) ids.set(keyOf(member), name)
			} catch (e: any) {
				failed.push({ member, message: e?.messages?.[0] || e?.message || '' })
			}
		}
		// Existing members whose roll number differs: the CSV's replaces theirs, or the row is left out.
		for (const member of members.value.filter(
			(m) => !isNew(m) && rollChange(m),
		)) {
			const to = rollChange(member)!.to
			try {
				await call('lms.lms.batch_csv_enrollment.set_roll_number', {
					batch: batch.name,
					member: idOf(member),
					roll_number: to,
				})
				const account = accounts.get(keyOf(member))
				if (account)
					accounts.set(keyOf(member), { ...account, roll_number: to })
			} catch (e: any) {
				failed.push({ member, message: e?.messages?.[0] || e?.message || '' })
			}
		}
		creating.value = false
		return failed
	}

	return {
		add,
		create,
		creating,
		idOf,
		isNew,
		nameOf,
		rollOf,
		rollChange,
		newOnes,
	}
}
