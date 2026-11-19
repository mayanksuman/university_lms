"""The course's own PDF viewer setting, read by frontend/src/utils/coursePdfViewer.ts.

Its own endpoint, so this fork adds no field to upstream's lesson endpoints.
"""

import frappe
from frappe.rate_limiter import rate_limit


# nosemgrep: security.guest-whitelisted-method - a display preference; guests get it for a published course only
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
def get_course_pdf_viewer(course: str) -> bool:
	"""Whether the course shows lesson PDFs in LMS's own viewer."""
	filters = {"name": course, "use_inline_pdf_viewer": 1}
	if frappe.session.user == "Guest":
		filters["published"] = 1
	return bool(frappe.db.exists("LMS Course", filters))
