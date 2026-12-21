# Who may see and change what (fork)

One table per kind of object. Each cell holds on every path listed under its table.
`lms/tests/test_permission_matrix.py` reads these tables and checks every cell on
every path, so a change here is a change to the test. Decisions behind the cells are
dated at the end.

## Keys

Roles, for one batch **B** (unpublished, as a university batch is) and a second
batch **B'** of another course:

| Key | Who |
|---|---|
| L | a learner of B, their own work (in group work: the group's captain) |
| G | L's group mate, the group's work |
| C | a classmate in B, L's work |
| T | a TA of B (a Grader in its People), not the assessment's evaluator |
| T' | a TA of B' only |
| I | an instructor of B |
| I' | an instructor of B' only |
| M | a Moderator (site administrators are the same) |
| O | a learner of B' only |
| Guest | signed out |

States of B:

| Key | State |
|---|---|
| Run | running: the batch's work is graded |
| Held | running, and results are held: a submission in B is still ungraded |
| End | past B's end date, not frozen |
| Frz | frozen (it never unfreezes) |

Cells: **W** read and change, **R** read only, **H** read only, without the marks and
feedback (a list, count or lookup leaves the work out), **·** refused, **-** not a case.

## 1. Batch `batch`

The batch itself: its page and details. A published batch's page is upstream's public
page, open to anyone until it freezes; these rows are for an unpublished batch.

Paths. Read: `get_batch_details`, `frappe.client.get`, `frappe.client.get_list`.
Change: `frappe.client.set_value` on the description.

| State | L | G | C | T | T' | I | I' | M | O | Guest |
|---|---|---|---|---|---|---|---|---|---|---|
| Run | R | R | R | R | · | W | · | W | · | · |
| End | R | R | R | R | · | W | · | W | · | · |
| Frz | · | · | · | · | · | R | · | R | · | · |

## 1b. Deleting a batch `delete`

A frozen batch is deleted by its instructors, Moderators and admins; deleting is the
one thing it still allows, and it takes everything of the batch with it
(`batch_deletion.py`). A running batch with learners' work can't be deleted: it is
frozen first, which leaves its archive.

Paths. Change: `frappe.client.delete`. B has learners' work.

| State | L | T | I | M |
|---|---|---|---|---|
| Run | · | · | · | · |
| Frz | · | · | W | W |

## 1c. A frozen batch's archive `archive`

Its instructors, Moderators and admins download it: who may delete the batch.

Paths. Read: `lms.lms.gradebook.download_batch_archive`.

| State | L | T | T' | I | I' | M |
|---|---|---|---|---|---|---|
| Frz | · | · | · | R | · | R |

## 2. Submission `submission`

L's submission to B's group assignment (the group's work, handed in by L).

A group mate has a submission of their own, without the work; they reach the group's
work through the group work view (table 2b), not the captain's document.

Paths. Read: `frappe.client.get`, `frappe.client.get_list`, `frappe.client.get_count`,
`frappe.client.get_value`, `/api/resource` (`frappe.api.v1.read_doc`).
Change: `lms.lms.grading.grade_submission`.

| State | L | G | C | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|---|---|
| Run | R | · | · | W | · | W | · | W | · |
| Held | H | · | · | W | · | W | · | W | · |
| End | R | · | · | W | · | W | · | W | · |
| Frz | · | · | · | · | · | R | · | R | · |

## 2a. Work no person grades `self_graded`

L's work in B that nobody marks by hand: a choice quiz (scored at submit), a programming
exercise (graded on the server), and an assignment with Grade Assignment off. A TA of B
reads it, to answer L's questions about it; they change only work a person grades
(`submission_batch.narrow_permission`).

Paths. Read: `frappe.client.get`, `frappe.client.get_list`, `/api/resource`. Change:
`frappe.client.set_value`.

| Row | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Choice quiz, Run | R | R | · | R | · | R | · |
| Exercise, Run | R | R | · | R | · | R | · |
| Ungraded assignment, Run | R | R | · | R | · | R | · |
| Choice quiz, Frz | · | · | · | R | · | R | · |
| Exercise, Frz | · | · | · | R | · | R | · |
| Ungraded assignment, Frz | · | · | · | R | · | R | · |

## 2b. Group work `group_work`

The group's work as each member sees it: the answer and the file's address.

Paths. Read: `lms.lms.group_work.get_group_work`.

| State | L | G |
|---|---|---|
| Run | R | R |
| End | R | R |
| Frz | · | · |

## 3. Submitted file `file`

The file attached to that submission.

Paths. Read: the file's address as `/private/files` serves it (`find_file_by_url`,
`frappe.utils.response.download_private_file`).

| State | L | G | C | T | T' | I | I' | M | O | Guest |
|---|---|---|---|---|---|---|---|---|---|---|
| Run | R | R | · | R | · | R | · | R | · | · |
| End | · | · | · | R | · | R | · | R | · | · |
| Frz | · | · | · | · | · | R | · | R | · | · |

## 4. Marks `marks`

Paths. My marks: `lms.lms.gradebook.get_my_marks`, for a learner's own marks.
Gradebook: `get_gradebook_setup`, `get_assessment_marks`.

| Row | L | C | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|---|
| My marks, Run | R | R | - | - | - | - | - | · |
| My marks, Held | H | H | - | - | - | - | - | · |
| My marks, Frz | · | · | - | - | - | - | - | · |
| Gradebook, Run | · | · | · | · | R | · | R | · |
| Gradebook, Frz | · | · | · | · | R | · | R | · |

## 5. Assessment content `content`

A quiz and a programming exercise listed by B, for a learner while B's window for
them is not yet open, open, and closed. Changing them is authoring, covered by the
authoring tests.

Paths. Questions: `get_quiz_with_questions` returns the questions. Answer key: the
same payload carries the explanations. Hidden tests: `get_programming_exercise` gives
a hidden case's expected output. A question's own document is its authors' and the
authors' of quizzes using it, Moderators' and admins' (`question_scope.py`): staff
read the answer key through the quiz. Once B is frozen it lends them to its instructors
alone (`frozen_view.py`): its learners and TAs keep nothing, though a later batch reuses
the quiz or exercise; they reach it through that batch only if they are in it.

| Row | L before | L open | L closed | T | T' | I | M |
|---|---|---|---|---|---|---|---|
| Questions | · | R | · | R | · | R | R |
| Answer key | · | · | · | R | · | R | R |
| Hidden tests | · | · | · | R | · | R | R |
| Questions, Frz | · | · | · | · | · | R | R |
| Hidden tests, Frz | · | · | · | · | · | R | R |

A learner's own answers, with the answer key, come back once, with the submit that
uses their last attempt at a quiz with "Show answers" on (`lms/lms/quiz_review.py`).
That is for a quiz a batch lists, as here. A quiz no batch lists (a practice quiz in a
lesson) acts as upstream's: with "Show answers" on, a learner checks answers live and
reads the answer key, and a spent attempt opens the explanations.

## 6. Batch settings `settings`

Paths. Read: `get_batch_assessment_settings`. Change:
`save_batch_assessment_setting` (window and evaluators; an open assessment's close),
and for Unfreeze, `frappe.client.set_value` of the batch's `frozen` flag.

| Row | L | T | T' | I | I' | M |
|---|---|---|---|---|---|---|
| Window and evaluators, Run | · | R | · | W | · | W |
| An open assessment's close, Run | · | W | · | W | · | W |
| Window and evaluators, Frz | · | · | · | R | · | R |
| Unfreeze, Frz | · | · | · | · | · | · |

## 7. Discussions `discussion`

B's discussion.

Paths. Read: `get_discussion_topics`. Change: posting a reply (`Discussion Reply`).

| State | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Run | W | W | · | W | · | W | · |
| Frz | · | · | · | R | · | R | · |

## 8. Attendance `attendance`

An offline class of B.

Paths. My attendance: `get_my_attendance`. Sheet: read `get_offline_attendance`,
change `save_offline_attendance` (unticking a learner) and
`minute_paper.attendance_close`.

| Row | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| My attendance, Run | R | - | - | - | - | - | · |
| Sheet, Run | · | · | · | W | · | W | · |
| My attendance, Frz | · | - | - | - | - | - | · |
| Sheet, Frz | · | · | · | R | · | R | · |

## Decisions

Settled by the user on 2026-12-21:

- Every TA registered to a batch reaches that batch's assignments, evaluator or not,
  and nothing of any other batch.
- A TA of a batch that isn't frozen reads every submission made in it, graded by hand,
  automatically or not at all, to answer learners' questions (2026-12-22); they change
  only work a person grades.
- Upon freeze, learners reach nothing of the frozen batch: not the batch, their
  submissions, files, feedback or marks. Its instructors keep it; its marks are locked.
- A frozen batch is always frozen: it never unfreezes, and nothing of it changes, for
  anyone, Moderators and admins included (2026-12-22). It can only be deleted.
- A TA may see a quiz's correct answers and a programming exercise's hidden tests.
- Quiz review: no live answer checking for learners; marks only while attempts remain;
  with "Show answers" on and an attempt limit, a one-time review with the last attempt.
- TAs have no gradebook and no part in attendance (TC-18, TC-29).

- While results are held, the server keeps a learner's own marks and feedback back, not
  only the screen (2027-01-02, `lms/lms/result_release.py`).
