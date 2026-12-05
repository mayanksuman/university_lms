"""Which classes the homepages list: those not over yet, soonest first by date and time.
Ordering by date alone, and keeping classes that ended earlier today, could push a running
class off a homepage that shows only a few."""

import frappe
from frappe.utils import now_datetime
from pypika.terms import LiteralValue

# The class's start plus its duration, per database.
_END = {
	"mariadb": "TIMESTAMP(`tabLMS Live Class`.`date`, `tabLMS Live Class`.`time`)"
	" + INTERVAL COALESCE(`tabLMS Live Class`.`duration`, 0) MINUTE",
	"postgres": '("tabLMS Live Class"."date" + "tabLMS Live Class"."time")'
	" + COALESCE(\"tabLMS Live Class\".\"duration\", 0) * INTERVAL '1 minute'",
}


def not_ended():
	"""A criterion on the LMS Live Class table: the class is running or still to come."""
	return LiteralValue(_END["postgres" if frappe.db.db_type == "postgres" else "mariadb"]) > now_datetime()
