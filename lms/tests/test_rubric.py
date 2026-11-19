"""A rubric on an LMS Assignment (spec-assignment-rubric.md §5.1, §7)."""

import io
import zipfile

import frappe

from lms.lms.course_import_export import create_main_assessment_docs, frappe_json_dumps
from lms.lms.rubric import active_rubric, rubric_total
from lms.lms.test_helpers import BaseTestUtils


def rubric(*criteria, **overrides):
	"""criteria: (key, [(level_key, marks), ...]) -> the assignment's `rubric` field."""
	return {
		"rubric": {
			"description": "How the essay is judged.",
			"criteria": [
				{
					"key": key,
					"question": f"Question {key}",
					"levels": [
						{"key": level, "label": level, "description": f"{level} work", "marks": mark}
						for level, mark in marks
					],
				}
				for key, marks in criteria
			],
		}
		| overrides
	}


# Adds up to 20: 12 + 8.
TWENTY = rubric(("c1", [("c1-low", 0), ("c1-high", 12)]), ("c2", [("c2-low", 4), ("c2-high", 8)]))


class RubricCase(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.assignment = frappe.get_doc(
			{
				"doctype": "LMS Assignment",
				"title": f"Rubric Assignment {frappe.generate_hash(length=6)}",
				"question": "Q",
				"type": "Text",
				"grade_assignment": 1,
				"max_marks": 20,
			}
		).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _save(self, **values):
		doc = frappe.get_doc("LMS Assignment", self.assignment.name)
		doc.update(values)
		return doc.save()

	def _stored(self, *fields):
		return frappe.db.get_value("LMS Assignment", self.assignment.name, list(fields))


class TestRubricOnAssignment(RubricCase):
	def test_a_rubric_adding_up_to_max_marks_turns_on(self):
		self._save(use_rubric=1, **TWENTY)
		self.assertEqual(self._stored("use_rubric", "max_marks"), (1, 20))

	def test_a_rubric_not_adding_up_is_refused_and_nothing_is_written(self):
		too_much = rubric(("c1", [("a", 0), ("b", 25)]))
		with self.assertRaisesRegex(frappe.ValidationError, "adds up to 25.0 but max marks is 20.0"):
			self._save(use_rubric=1, **too_much)
		self.assertEqual(self._stored("use_rubric", "rubric"), (0, None))

	def test_a_new_assignment_can_be_inserted_with_its_rubric(self):
		doc = frappe.get_doc(
			{"doctype": "LMS Assignment", "title": "Inserted With Rubric", "question": "Q", "type": "Text"}
			| {"grade_assignment": 1, "max_marks": 20, "use_rubric": 1}
			| TWENTY
		).insert()
		self.assertEqual(len(frappe.parse_json(doc.rubric)["criteria"]), 2)

	def test_max_marks_is_locked_while_the_rubric_is_active(self):
		self._save(use_rubric=1, **TWENTY)
		for value in (30, 0):
			with self.subTest(value=value):
				self._save(max_marks=value)
				self.assertEqual(self._stored("max_marks", "use_rubric"), (20, 1))
		self._save(use_rubric=0)
		self._save(max_marks=25)
		self.assertEqual(self._stored("max_marks"), 25)
		with self.assertRaises(frappe.ValidationError):  # the old 20-mark rubric no longer fits
			self._save(use_rubric=1)

	def test_moving_marks_between_criteria_keeps_max_marks(self):
		self._save(use_rubric=1, **TWENTY)
		self._save(
			**rubric(("c1", [("c1-low", 0), ("c1-high", 10)]), ("c2", [("c2-low", 4), ("c2-high", 10)]))
		)
		self.assertEqual(self._stored("max_marks"), 20)

	def test_zero_max_marks_turns_the_rubric_off_and_keeps_it(self):
		self._save(max_marks=0, use_rubric=1, **TWENTY)
		self.assertEqual(self._stored("use_rubric"), 0)
		self.assertTrue(self._stored("rubric"))
		self.assertIsNone(active_rubric(self.assignment.name))

	def test_a_malformed_rubric_is_refused_even_while_off(self):
		cases = {
			"not a rubric": {"rubric": ["nope"]},
			"no marks": rubric(("c1", [("a", 0), ("b", None)])),
			"negative marks": rubric(("c1", [("a", -1), ("b", 20)])),
			"no question": {
				"rubric": {
					"criteria": [
						{
							"key": "c1",
							"levels": [
								{"key": "a", "label": "A", "description": "A", "marks": 0},
								{"key": "b", "label": "B", "description": "B", "marks": 20},
							],
						}
					]
				}
			},
			"one level": rubric(("c1", [("a", 20)])),
			"blank key": rubric(("", [("a", 0), ("b", 20)])),
			"duplicate key": rubric(("c1", [("a", 0), ("a", 20)])),
			"key shared by a criterion and a level": rubric(("c1", [("c1", 0), ("b", 20)])),
		}
		for name, fields in cases.items():
			with self.subTest(name), self.assertRaises(frappe.ValidationError):
				self._save(use_rubric=0, **fields)

	def test_an_active_rubric_needs_criteria_and_a_graded_assignment(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Define a rubric"):
			self._save(use_rubric=1)
		self._save(use_rubric=1, **TWENTY)
		with self.assertRaisesRegex(frappe.ValidationError, "graded assignment"):
			self._save(grade_assignment=0)

	def test_marks_round_to_two_places_before_the_total_is_checked(self):
		quarters = rubric(*[(f"c{i}", [(f"c{i}-low", 0), (f"c{i}-high", 2.5)]) for i in range(4)])
		self._save(max_marks=10, use_rubric=1, **quarters)
		self.assertEqual(rubric_total(active_rubric(self.assignment.name)), 10)


class TestStoredRubric(RubricCase):
	def test_levels_are_stored_ascending_under_their_criterion(self):
		self._save(use_rubric=1, **TWENTY)
		result = active_rubric(self.assignment.name)
		self.assertEqual([c["key"] for c in result["criteria"]], ["c1", "c2"])
		self.assertEqual([lv["key"] for lv in result["criteria"][1]["levels"]], ["c2-low", "c2-high"])
		self.assertEqual(result["description"], "How the essay is judged.")

	def test_the_stored_rubric_is_cleaned_and_its_levels_sorted(self):
		messy = rubric(("c1", [("high", 12), ("low", 0)]), ("c2", [("c2-low", 4), ("c2-high", 8)]))
		messy["rubric"]["criteria"][0]["levels"][0]["script"] = "<b>x</b>"
		self._save(use_rubric=1, **messy)
		stored = frappe.parse_json(self._stored("rubric"))
		self.assertEqual([lv["key"] for lv in stored["criteria"][0]["levels"]], ["low", "high"])
		self.assertNotIn("script", stored["criteria"][0]["levels"][1])

	def test_a_course_export_and_import_carries_the_rubric(self):
		self._save(use_rubric=1, **TWENTY)
		exported = frappe.get_doc("LMS Assignment", self.assignment.name).as_dict()
		exported.update(name=f"{self.assignment.name}-imported", title="Imported Rubric Assignment")
		buffer = io.BytesIO()
		with zipfile.ZipFile(buffer, "w") as archive:
			archive.writestr(f"assessments/lms_assignment_{exported.name}.json", frappe_json_dumps(exported))
		with zipfile.ZipFile(buffer) as archive:
			create_main_assessment_docs(archive)
		imported = frappe.get_doc("LMS Assignment", {"title": "Imported Rubric Assignment"})
		self.assertEqual((imported.use_rubric, imported.max_marks), (1, 20))
		self.assertEqual(frappe.parse_json(imported.rubric), frappe.parse_json(self._stored("rubric")))
