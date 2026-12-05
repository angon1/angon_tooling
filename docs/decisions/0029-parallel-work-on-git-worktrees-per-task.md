# 0029 — Parallel work on git worktrees per task

- **Status:** accepted. Amended 2026-11-30 by task #0221: decision 11, stacked PR target. Amended 2026-12-01 by
  task #0246: decision 6, one task per monorepo part. Amended 2026-12-05 by task #0287: decision 11, stacking
  opt-in.
- **Date:** 2026-11-30
- **Decided by:** project owner, 2026-11-29, task #0192 (design review, M10 plan) / #0208
- **Supersedes:** for worktree-enabled git roots only: [0013](0013-contract-model.md) section 3 (the busy-repo
  rule) and [0026](0026-monorepo-parts-logical-repos-sharing-one-git-root.md) decision 4 (v1 sequential)
- **Relates to:** ADR 0004 (L1 limits), ADR 0017/0019 (close and commit gate), ADR 0018 (report capture),
  vision A9

## Context
angon runs one agent per git root: `next` holds a ready task while another task on the same repo or git root is
in progress or picked (ADR 0013 section 3, ADR 0026 decision 4), the new-task skill refuses a parallel set that
shares a repo, and report capture needs to tell tasks apart. Everything that reads a working tree (test runs,
the close gate, contract checks, report headers, status, HUD) reads the configured repo path, so two tasks on one
repo would share one checkout, branch and index. Monorepo parts (ADR 0026) run one after another for the same
reason.

M10 lets two or more tasks of one repo, or of disjoint parts of one monorepo, run at once, each on its own git
worktree and branch. The design and the facts it rests on are in the M10 design review (task #0192). Vision A9
names the opt-in `repos[].parallel: "worktree"`; this ADR replaces that wording.

## Decision
1. **Config key `repos[].worktrees: N`** (int >= 2). Absent = sequential, exactly as today. It is an opt-in and a
   cap: at most N tasks in progress on that git root. All parts of one git root carry the same value (config
   error otherwise); a trunk repo cannot have it (no task branches). Additive: an `options.json` entry and a
   CHANGELOG line, no schema bump. Examples and docs use N=2. It supersedes the vision A9 wording
   `parallel: "worktree"`.
2. **Fixed slots `<project_dir>/worktrees/<root>-<k>/`** (k = 1..N, `<root>` = the git root's dir name). Outside
   every repo, inside project_dir; the paths are literal, so permission rules can be literal (decision 10).
   Rejected:
   - `tasks/<id>/wt`: the git guard blocks git under `tasks/`; `tasks/` may be a symlink into a hub repo (a nested
     checkout); cleanup and tmp handling would have to skip it.
   - `<repo>/.worktrees/<id>`: needs an ignore entry in the team's repo; lint, pytest and the code index see
     duplicate sources.
   - dirs named by task id: easier to trace, but no literal permission rule matches them, so every git command
     prompts.
3. **Uniform mode.** In an enabled root every task gets a worktree, including the only one in progress. The main
   checkout stays on the base branch: git refuses to check out one branch in two worktrees, so the base can never
   be checked out in a slot, and fresh-main keeps working on the main checkout unchanged.
4. **Lifecycle** through `tasks.py worktree add|remove <id>`:
   - `add` (called by the new-task step that today runs `checkout -b`) takes the first free slot and runs
     `git -C <root> worktree add <slot> -b <branch> <start>`; `<start>` is the base, or the W8 parent branch
     (decision 11). task.json records `worktree: {<root>: <slot>}`.
   - `remove` runs at close, after the push: `git worktree remove` without `--force`, so a dirty worktree is
     refused and close stops. The branch is kept (the PR needs it). A slot is free once its worktree is removed.
5. **One seam: `work_path(project_dir, cfg, meta, repo)`** in `angon/tasks/gate.py`: the task's slot plus the
   part's prefix inside the root, else the configured repo path. Every **working-tree reader** switches to it:
   - test runs and their tree hash (`angon/tasks/ops.py`), contract commands (`angon/contracts/check.py`
     `run_command`, the `generate`/`codegen` HEAD and no-diff checks);
   - the close gate's uncommitted rows (`angon/tasks/gate.py`);
   - the commit gate: the pre-commit hook passes `$PWD`; a worktree path resolves to its root through
     `git rev-parse --git-common-dir`, which closes today's limit "a commit in a linked worktree matches no repo
     and passes";
   - report headers (branch, head, dirty) and the branch fallback of the report target (`angon/tasks/reports.py`);
   - status and HUD branch state (`angon/status.py`, `angon/hud.py`).

   **Ref-only readers** stay as they are: the gate's changed paths and subtree rows, the contract freeze and
   source checks, the git hooks (installed in the common git dir, shared by every worktree) and the git guard
   (its state is keyed by `--absolute-git-dir`, unique per worktree).
6. **Scheduler rule** (supersedes ADR 0013 section 3 and ADR 0026 decision 4 for enabled roots only): a ready task
   is held on a worktree root only when N tasks are already in progress or picked on that root. Disjoint parts
   of a monorepo then run in parallel with no extra rule. Roots without the key keep "repo / git root busy".
   Contract conflicts (ADR 0013) are unchanged and still apply between tasks in different slots.
   **Amended 2026-12-01 by task #0246** (decided by: project owner, 2026-11-30, task #0246): on an enabled root
   with several parts (a monorepo), a part is also one busy unit: a ready task is held while a task in progress,
   picked, or blocked with a slot on that root lists the same part (`part <alias> busy (<id> in progress|blocked)`,
   `shares part <alias> with <id>`); the cap is checked first. Different parts still run in parallel up to N, and a
   plain repo (one repo on the root) still takes N tasks: there the planner splits parallel tasks by module/area
   (angon-plan-tasks). Was: "disjoint parts run in parallel with no extra rule", which let two agents edit one part.
7. **Guard scope.** A file-tool rule blocks Edit/Write into the main checkout of an enabled root (all work happens
   in slots); git itself refuses the base in a slot (decision 3). **Documented limits** (ADR 0004 L1: plausible
   mistakes only): a Bash write into the main checkout or into another task's slot, a write from one slot into a
   sibling slot, and `git worktree add --force` or `-b <base>` (guard variants B05, B52). Repos without the key may
   still sit on a task branch in the main checkout, as today.
8. **Report capture with two tasks on one repo.** The brief names the task dir (`tasks/<dir>`), which already
   routes the report (ADR 0018 amendment, task #0194); the coordinator always names it for worktree tasks. The
   branch fallback and the report header read the work path (decision 5), not the main checkout.
9. **Claude Code native worktrees (`isolation: "worktree"`, `.claude/worktrees/`) are not used:**
   (a) they work on the session's git repo, and project_dir is not one; (b) they live inside the team's repo;
   (c) their own branch names bypass `task.branch` and the commit-msg branch pattern; (d) unchanged worktrees are
   removed automatically, unseen by `tasks.py`; (e) the changed cwd breaks the relative `.claude/angon/bin/...`
   calls; and ADR 0018 already records that such agents break report capture and close. The specialist keeps
   cwd = project_dir and runs `git -C worktrees/<slot> ...`; its brief names the work path, the template's "write
   only inside" and "branch already checked out" lines point to that worktree, and the repo rule's path glob also
   covers `worktrees/<root>-*/<prefix>/**`.
10. **Permission rules per slot.** The render emits, for each slot of an enabled root, the same literal rules a
    repo gets today (read-only git, plus `git -C <slot> commit|add|push` at the repo's git level), N times. No
    prompt for git in a slot at the repo's level; repos without the key render exactly as before (golden renders
    unchanged).
11. **W8 stacked start point and PR target.** Close does not wait for the merge, so a dependency can be `done`
    with its PR still open. A dependent task starts from the dependency's branch when that branch is not an
    ancestor of the base (`git merge-base --is-ancestor`), else from the base; the start point is recorded in
    task.json. One parent only. This works without worktrees too.
    **Amended 2026-11-30 by task #0221** (decided by: project owner, 2026-11-30, task #0192): the child's PR
    targets its start point (the parent's branch), not the base, so its diff shows only the child's work; once the
    parent is merged, the child's PR is retargeted to the base by hand (the HUD and session status flag it
    `retarget`, ADR 0015 Y12-4). Was: "the child's PR targets the base".
    **Amended 2026-11-30 by task #0237:** `tasks.py pr-state` names the retarget target (`retarget to <base>`, also
    for a child with no PR yet whose parent's PR is merged), and task branches are created with `--no-track`.
    **Amended 2026-12-05 by task #0287** (Decided by: project owner, 2026-12-05, task #0287): stacking is opt-in.
    By default the start point is not recorded on its own: `tasks.py` reports the unmerged dependency
    (`unmerged_dependency`) and the new-task skill asks the user per task to wait for the merge or to stack the
    task once (`--stack`, which records the start point as above). `conventions.stacked_tasks: true` restores
    automatic stacking. A stacked task's PR still targets its start point (amendment of task #0221 unchanged).
    Was: "a dependent task starts from the dependency's branch" with no choice.

## Consequences
- Two tasks on one repo, or on two disjoint parts of one monorepo, run in parallel with no change for repos
  without the key; the default N=2 keeps same-file conflicts (vision A9) rare.
- A new top-level `worktrees/` dir in project_dir: `tasks.py cleanup` must never list it (it deletes with
  `shutil.rmtree`); fresh-main prunes stale worktree metadata only.
- Every working-tree reader goes through `work_path`; a new reader that uses the repo path directly is a bug.
- `.env.local` is not in a slot: envrun loads env from the configured repo path (verified in #0211 and the M10 review). Services (`make up`, ops) stay
  on the main checkout.
- Tests need real git worktree fixtures; the local matrix stays the gate.

## Limits
- Bash and cross-slot writes, `worktree add --force` / `-b <base>`: decision 7.
- Moving project_dir breaks the worktrees' gitdir links: `git worktree repair` (documented, not automated).
- Two agents of the same specialist type are ambiguous in hook events unless the brief names the task dir
  (decision 8).
- fetch/gc share the common git dir across slots (acceptable).
- Files at the root of a monorepo or shared by every module of a plain repo (lockfile, CI config) are not modeled:
  two tasks may both change them. The planner gives them to one task (task #0246).

## Deferred (post-1.0)
Native isolation and the WorktreeCreate/WorktreeRemove hooks (unverified whether they could call
`tasks.py worktree add`); Bash write enforcement (on the shared command splitting of task #0193); syncing or
rebasing sibling worktrees; per-worktree services and ports; a per-agent cross-worktree guard; stacked chains
deeper than one parent; worktrees for trunk and hub repos.

## Alternatives considered
- Keep one agent per git root and split work into smaller sequential tasks (vision A9 default): stays the default
  (no key); does not meet M10.
- Worktrees only for the second and later task (main checkout used by the first): two modes, and the main
  checkout could hold a task branch that blocks fresh-main. Rejected for the uniform mode (decision 3).
- Location and native worktrees: decisions 2 and 9.
