# Copyright (c) 2026, FOSS United and contributors
# For license information, please see license.txt

import hashlib

import frappe
from frappe.model.document import Document


def response_name(live_class: str, student: str) -> str:
	"""One mark per student per class: the name is derived from the pair, so a second
	submission hits the primary key, whatever ran first."""
	return hashlib.sha256(f"{live_class}\0{student}".encode()).hexdigest()[:32]


class MinutePaperResponse(Document):
	def autoname(self) -> None:
		self.name = response_name(self.live_class, self.student)


def on_doctype_update() -> None:
	# One use of a phone per class (MP-7).
	frappe.db.add_unique("Minute Paper Response", ["live_class", "device"], "unique_class_device")
