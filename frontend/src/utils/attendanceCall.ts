import { useFrappe } from '@/data'

/** A POST to one of the attendance methods (lms/lms/minute_paper.py, lms/lms/offline_class.py). */
export const attendanceCall = async <T = any>(
	method: string,
	params?: Record<string, unknown>
): Promise<T> =>
	(await useFrappe().call.post<{ message: T }>(`lms.lms.${method}`, params))
		.message
