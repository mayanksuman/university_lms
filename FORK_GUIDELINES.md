# Fork guidelines: keeping rebases onto upstream `version-16` conflict-free

This branch carries local features on top of `frappe/lms` `version-16`, which
changes often (about 1,500 commits since September 2026). Every rebase
replays our commits onto the new `version-16`. A conflict happens when upstream
changed lines **at or next to** lines we changed. These guidelines keep the
number of such lines small, and keep each conflict small and obvious when one
happens.

The rule behind all of them: **add new files; touch upstream files only with
small hook points, placed where upstream rarely edits.**

---

## 1. Where code goes

| Do | Instead of |
|---|---|
| A new module (`lms/lms/<feature>.py`) with the logic, called by one line from the upstream controller | Writing the logic inside `lms_quiz.py`, `api.py`, `utils.py` |
| A new whitelisted endpoint in your own module | Adding fields to an upstream endpoint's return value (`get_lesson`, …) |
| A new component (`components/<Feature>.vue`) mounted by one tag | Growing an upstream component's template and script |
| A composable (`composables/use<Feature>.ts`) that follows state through `watch` | Calling into your code from many places in an upstream component |
| A subclass in a new file, registered in one place (e.g. `PdfUpload extends Upload`, registered in `getEditorTools`) | Editing the upstream class |
| A new doctype for new data | Adding many fields to an upstream doctype |
| A copy of an upstream component under a new name, when you must change it heavily (e.g. `PdfViewer.vue` next to upstream's `PdfBlock.vue`) | Rewriting the upstream file (every upstream edit to it then conflicts) |
| New test files | Adding tests to upstream test files |

Examples already in this branch: `quiz_marks.py`, `quiz_shuffle.py`,
`quiz_attempt_cleanup.py`, `evaluator_annotations.py`, `pdf_viewer.py`,
`useQuizAttemptOrder.ts`, `coursePdfViewer.ts`, `pdfUpload.ts`,
`AssignmentPdfReview.vue`, `PdfViewer.vue`, the `LMS Quiz Attempt Order`
doctype.

Trade-off of copying an upstream component: upstream fixes to the original
(translations, RTL, design tokens) no longer reach the copy. Re-check the
original's history now and then and port what matters.

## 2. How to edit an upstream file when you must

- **Smallest possible change.** A one-line call, one tag, one import. Put
  everything else in your own file.
- **Never append to the end of a list.** Upstream appends there, so two
  appends always conflict. This covers `patches.txt`, `hooks.py` lists
  (`scheduler_events`, `doc_events`, …), `routes.js`, field lists in Python
  (`get_course_fields`, …), `field_order` in doctype JSON, and import blocks.
  Insert in the middle, between two lines that have not changed for a long
  time.
- **Pick cold lines.** Before editing, look at when the neighbouring lines
  last changed (see section 6) and insert next to lines that are months or
  years old.
- **Don't change upstream text you don't need to.** Labels, descriptions,
  comments, formatting and variable names. A cosmetic edit to a hot line is a
  conflict you bought for nothing.
- **Don't reformat upstream files.** Run formatters only on your own files,
  or check that they leave upstream lines alone.
- **Don't move or rename upstream code.**
- **Keep each edit self-contained.** One hunk per concern. An edit that needs
  changes in five places of one file probably belongs in a composable or
  module of its own.

## 3. Frappe backend specifics

- **Doctype JSON: don't bump `"modified"`.** Frappe re-syncs a doctype when its
  file hash (`migration_hash`) changes, so a bump is unnecessary, and upstream
  changes that same line on every edit to the doctype.
- **New fields go in the middle of `field_order` and `fields`**, next to a
  related, long-unchanged field, not at the end.
- **Float precision sets the column type.** On Frappe `version-16`, a Float's
  `"precision"` makes the column `decimal(21, precision)`. Choose it
  deliberately; it is a storage decision, not only a display one.
- **Patches only when existing data must change.** New columns and new
  doctypes are created by `bench migrate`; `reload_doc` patches for new fields
  are unnecessary. If a patch is needed, add its line to the middle of the
  `[post_model_sync]` section of `patches.txt`, not the end.
- **`hooks.py` is busy (about 48 commits a year).** One line, placed in the
  middle of an existing list. Prefer calling your code from a controller line
  you already have over adding a hook.
- **Your own doctypes: point at other records with `Link` fields, and delete
  your rows first.** A `Link` keeps the reference true: no name of a record
  that doesn't exist, and a rename is followed. It also blocks deleting the
  linked record while your row exists, so the fork deletes its rows in the
  linked record's `on_trash`: a doc_events hook, or one line at the start of an
  upstream controller's `on_trash` when that record deletes others before the
  hooks run (LMS Batch deletes its classes). A row that must outlive the record
  it names keeps a `Data` reference.
- **Don't rely on the Redis cache for anything that must survive a deploy.**
  `bench migrate` and `bench clear-cache` delete every cache key on the site,
  and Redis may evict keys. Use a doctype.
- **Permissions:** new doctypes that only the server writes should grant
  System Manager only; `lms/tests/docperms.json` (upstream) then needs no
  change.
- **Guest endpoints** need `@rate_limit` and must return nothing a guest
  could not open (see `AGENTS.md`).

## 4. Frontend specifics

- **Mount, don't merge.** One tag in the upstream template, with its own
  `v-if`, placed on a cold line. Pass what the component needs as props
  (including a resource, so saves keep the parent's copy in sync).
- **Load heavy things lazily** (`defineAsyncComponent(() => import(...).then((m) => m.default))`).
  It keeps bundles small and stops upstream tests from mounting your heavy
  component.
- **Composables that watch instead of being called.** For example,
  `useQuizAttemptOrder` watches the quiz name and the submission result, so
  `Quiz.vue` needs only four small hunks.
- **Imports:** add yours after a long-unchanged import, not at the end of the
  block and not next to a recently added one.
- **Don't mock-patch upstream tests.** If an upstream test breaks because of
  your component, fix the cause (lazy loading, guards), not the upstream test.
- **Upstream lint tests to know:**
  - `designTokens.test.ts`: no literal colours; when one is unavoidable, add
    `// token-exempt: <reason>` on the same line.
  - `unresolvedComponents.test.ts`: no tag that doesn't resolve, comments
    included.
- **File names:** no new file that differs from an existing one only in case
  (`PdfViewer.test.ts` vs `pdfViewer.test.ts` breaks on macOS and in `tsc`).
- **Plain-JS SFCs imported from TypeScript** need a module declaration. Put it
  in your own `*.d.ts` (see `pdf-viewer-shims.d.ts`), not in upstream's
  `js-sfc-shims.d.ts`.

## 5. Commits

- **One commit per feature.** Every commit is replayed separately on each
  rebase, so the same conflict can be resolved several times across a
  feature's commits. Fold fixups into the feature commit
  (`git commit --amend`, or `git commit --fixup <sha>` and squash before the
  next rebase).
- **A feature commit must stand alone:** it builds and its tests pass
  without the commits after it.
- **The message lists the upstream files it touches and why each edit is
  there**, so whoever resolves a conflict knows what the edit has to keep
  doing.
- **Conventional Commits** (`feat(scope):`, `fix(scope):`), as upstream uses.

## 6. Checks before committing

Run these from `repo/lms`.

**How much of upstream do I touch?** Aim for few files and few lines.

```bash
git diff --numstat --diff-filter=M origin/version-16 -- . | sort -k1 -nr
```

**How busy is a file upstream?** Commits in the last 12 and 3 months.

```bash
f=frontend/src/components/Quiz.vue
git rev-list --count --no-merges --since="12 months ago" origin/version-16 -- "$f"
git rev-list --count --no-merges --since="3 months ago"  origin/version-16 -- "$f"
```

**How recently did the lines around my edit change?** Pick cold neighbours.

```bash
git blame --date=short -L 240,252 origin/version-16 -- lms/hooks.py
```

**Where does upstream usually insert in a file?** Avoid those spots.

```bash
git log --no-merges --since="12 months ago" --format=%h origin/version-16 -- lms/patches.txt |
  while read h; do git show "$h" --format= -U0 -- lms/patches.txt | grep '^@@'; done |
  sort | uniq -c | sort -rn | head
```

Checklist:

- [ ] Logic lives in new files; upstream files only get hook points.
- [ ] No append to the end of a list, an import block or `field_order`.
- [ ] No `"modified"` bump; no `patches.txt` line unless data must change
      (then in the middle of `[post_model_sync]`).
- [ ] No cosmetic or formatting change to upstream lines.
- [ ] Each upstream edit sits next to cold lines (checked with `git blame`).
- [ ] New tests are in new files; upstream tests pass unchanged.
- [ ] The commit is one coherent feature and passes on its own.

## 7. Rebasing

One-time setup (already done in this clone):

```bash
git config --local rerere.enabled true      # remember conflict resolutions
git config --local rerere.autoUpdate true   # stage a reapplied resolution
```

Each rebase:

```bash
git fetch origin
git switch deployed_version_v16
git branch backup/deployed_version_v16-$(date +%F)   # cheap undo
git rebase origin/version-16
# on a conflict: resolve, `git add`, `git rebase --continue`
# rerere reapplies resolutions it has seen before
```

After a rebase:

- Run the frontend suite (`cd frontend && yarn test`) and the Python tests for
  the fork's features (`bench --site <site> run-tests --app lms --module lms.tests.<module>`).
- `bench --site <site> migrate`, then check the fork's doctypes and fields.
- If a conflict was in a spot that will clearly keep conflicting (upstream is
  actively working there), move the hook point to a colder line in the same
  commit while you are resolving it.

Rebase often. Several small rebases are easier than one large one: fewer
upstream changes pile up next to each hook point, and each conflict is
fresher.

## 8. When a feature outgrows this

If a feature needs many edits across hot upstream files (as the dropped
component-grading work did, with 43 files), consider a separate Frappe app:
custom fields and property setters as fixtures, `doc_events` and
`override_whitelisted_methods` in its own `hooks.py`, its own doctypes and
pages. The frontend SPA is harder to extend from outside, so keep frontend
hook points as small as section 4 describes.
