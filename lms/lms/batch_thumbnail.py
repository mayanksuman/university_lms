"""Fork: a batch's card shows its image (meta_image), or else a color, as a course's does."""

import random

from frappe.model.document import Document


def set_card_gradient(batch: Document) -> None:
	if not batch.meta_image and not batch.card_gradient:
		batch.card_gradient = random.choice(batch.meta.get_field("card_gradient").options.split())
