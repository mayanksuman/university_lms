"""Course-level settings for the LMS PDF viewer.

Its own module and endpoint (instead of extra fields on utils.get_lesson /
get_lesson_creation_details) so this fork does not edit those busy upstream
functions. Read by frontend/src/utils/coursePdfViewer.ts.
"""

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import cint


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=500, seconds=60 * 60)
def get_course_pdf_viewer(course: str) -> dict:
	"""Whether the course shows lesson PDFs in LMS's own viewer.

	Guests read lessons of published free-preview courses, so a guest gets the
	flag of a published course only. It is a display preference, not content.
	"""
	off = {"use_inline_pdf_viewer": 0}
	if not isinstance(course, str) or not course:
		return off
	row = frappe.db.get_value("LMS Course", course, ["published", "use_inline_pdf_viewer"], as_dict=True)
	if not row:
		return off
	if frappe.session.user == "Guest" and not row.published:
		return off
	return {"use_inline_pdf_viewer": cint(row.use_inline_pdf_viewer)}
