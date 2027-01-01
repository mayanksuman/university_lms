# Who may see and change what (fork)

One table per kind of object. `lms/tests/test_permissions_page.py` reads these tables and
checks every cell on every path listed under its table, so a change here changes the test.

## Keys

People, for one unpublished batch **B** and another batch **B'** of the same course:

| Key | Who |
|---|---|
| L | a learner of B, and their own work (in group work, the group's captain) |
| G | L's group mate |
| C | a classmate in another group |
| T | a Grader of B: a TA, who holds the site role LMS Evaluator |
| T' | a Grader of B' only |
| I | an instructor of B, who neither owns it nor holds LMS Evaluator |
| I' | an instructor of B' only |
| M | a Moderator |
| O | a learner of B' only |
| Guest | signed out |

Only an LMS Evaluator or a Moderator grades (upstream's rule): an instructor who marks work
needs the Evaluator role too.

States of B: **Run** (running), **Held** (running, L is graded and C isn't yet, so L's results
are held), **End** (past its end date), **Frz** (frozen, for good).

Cells: **W** read and change, **R** read only, **H** read only, without the marks and feedback,
**·** refused, **-** not a case.

## 1. The batch `batch`

A published batch has upstream's public page until it freezes.

Read: `get_batch_details`. Change: saving the batch.

| State | L | C | T | T' | I | I' | M | O | Guest |
|---|---|---|---|---|---|---|---|---|---|
| Run | R | R | R | · | W | · | W | · | · |
| End | R | R | R | · | W | · | W | · | · |
| Frz | · | · | · | · | R | · | R | · | · |

## 2. Deleting it `delete`

A running batch is deleted as upstream: by its owner or a Moderator, and its submissions
outlive it. Deleting a frozen one takes everything of it along.

Change: `frappe.client.delete`.

| State | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Run | · | · | · | · | · | W | · |
| Frz | · | · | · | W | · | W | · |

## 3. A frozen batch's archive `archive`

Read: `download_archive`, `get_record_sheets`.

| State | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Frz | · | · | · | R | · | R | · |

## 4. A submission `submission`

L's submission to B's group assignment. G has a submission of their own, which shows the
group's work.

Read: `get_submission`, `can_read`, `get_readable_list`. Change: `grade_group`.

| State | L | G | C | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|---|---|
| Run | R | · | · | W | · | R | · | W | · |
| Held | H | · | · | W | · | R | · | W | · |
| End | R | · | · | W | · | R | · | W | · |
| Frz | · | · | · | · | · | R | · | R | · |

## 5. Work nobody grades by hand `self_graded`

L's choice quiz and programming exercise. B's Graders read them, to answer L's questions.

Read: `can_read`, `get_readable_list`.

| Row | L | C | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|---|
| Quiz, Run | R | · | R | · | R | · | R | · |
| Exercise, Run | R | · | R | · | R | · | R | · |
| Quiz, Frz | · | · | · | · | R | · | R | · |
| Exercise, Frz | · | · | · | · | R | · | R | · |

## 6. A submitted file `file`

Read: the file's address, as `/private/files` serves it. G opens it from the group's page
(`serve_work_file`, tested in test_group_work.py), for as long as L can.

| State | L | G | C | T | T' | I | I' | M | O | Guest |
|---|---|---|---|---|---|---|---|---|---|---|
| Run | R | · | · | R | · | R | · | R | · | · |
| End | · | · | · | R | · | R | · | R | · | · |
| Frz | · | · | · | · | · | R | · | R | · | · |

## 7. Marks `marks`

Read: `get_my_marks`; `get_gradebook` and `get_grading`.

| Row | L | C | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|---|
| My marks, Run | R | R | - | - | - | - | - | · |
| My marks, Held | H | R | - | - | - | - | - | · |
| My marks, Frz | · | · | - | - | - | - | - | · |
| Gradebook, Run | · | · | · | · | R | · | R | · |
| Gradebook, Frz | · | · | · | · | R | · | R | · |

## 8. A quiz and an exercise B lists `content`

Once B is frozen, its learners and Graders reach them only through another batch or course of
theirs that uses them.

Read: `get_quiz_with_questions`; `get_exercise`, and a hidden test's expected output in it.

| Row | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Quiz, Run | R | R | · | R | · | R | · |
| Exercise, Run | R | R | · | R | · | R | · |
| Hidden tests, Run | · | R | · | R | · | R | · |
| Quiz, Frz | · | · | · | R | · | R | · |
| Exercise, Frz | · | · | · | R | · | R | · |
| Hidden tests, Frz | · | · | · | R | · | R | · |

## 9. An assessment's settings in B `settings`

Read: `get_batch_assessment_settings`. Change: `save_batch_assessment_setting`; a Grader moves
only the close of an open assessment. Only its editors reopen a closed one for a single learner who has not submitted.

| State | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Run | · | W | · | W | · | W | · |
| Frz | · | · | · | R | · | R | · |

## 10. Discussions `discussion`

Read: `get_topics`, `get_replies`. Change: `post_reply`.

| State | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Run | W | W | · | W | · | W | · |
| Frz | · | · | · | R | · | R | · |

## 11. Attendance `attendance`

Read: `get_my_attendance`; `get_offline_attendance`. Change: `save_offline_attendance`.

| Row | L | T | T' | I | I' | M | O |
|---|---|---|---|---|---|---|---|
| Mine, Run | R | - | - | - | - | - | · |
| Mine, Frz | · | - | - | - | - | - | · |
| Sheet, Run | · | · | · | W | · | W | · |
| Sheet, Frz | · | · | · | R | · | R | · |
