# Copyright (c) 2026, FOSS United and contributors
# For license information, please see license.txt

import hashlib

from frappe.model.document import Document


def attempt_order_name(quiz: str, member: str) -> str:
	"""One row per learner per quiz: the name is derived from the pair, so a
	retake or two tabs starting at once update the same row."""
	return hashlib.sha256(f"{member}\0{quiz}".encode()).hexdigest()[:32]


class LMSQuizAttemptOrder(Document):
	def autoname(self):
		self.name = attempt_order_name(self.quiz, self.member)
