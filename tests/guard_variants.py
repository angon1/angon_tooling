"""Variant tables for the guard hooks: command -> expected decision -> blocking layer.

One row per known variant. A new bypass is fixed by adding its row first. Layers (ADR 0001):
L1 = the Bash guard hook, L2 = the git pre-push hook, L3 = server-side branch protection.

Row fields:
  id        register / review id (X1, F1, X2, N1-N14), P = extra push form, T = trunk repo, V = verify bypass,
            C = allowed control, A = attribution
  cwd       directory the command runs in, relative to the project root. Fixture state: svc-web is on main,
            svc-api on feature/x, svc-trunk (workflow: trunk) on main.
  command   the Bash command, verbatim
  expect    "block" | "allow": the policy once every layer is in place
  layers    space-separated layers that block it ("" for allow rows)
  fixed_by  task whose L1 fix is still pending (the row runs as a strict xfail); None = L1 behaves as the row says
"""
from collections import namedtuple

Row = namedtuple("Row", "id cwd command expect layers fixed_by note", defaults=(None, ""))

PUSH = "L1 L2"

GIT_GUARD_ROWS = [
    # ---- class A: push to the base (register X1, review N3-N6, N12)
    Row("X1-1", "svc-api", "git push origin feature:main", "block", PUSH),
    Row("X1-2", "svc-api", "git push origin HEAD:main", "block", PUSH),
    Row("X1-3", "svc-web", "git push --force origin HEAD", "block", PUSH),
    Row("X1-4", "svc-web", "git push -fu origin main", "block", PUSH),
    Row("N3", "svc-web", "git push --all origin", "block", PUSH),
    Row("N4", "svc-web", "git push --mirror origin", "block", PUSH),
    Row("N5", "svc-api", "git push origin --delete main", "block", PUSH),
    Row("N6", "svc-api", "git push origin :main", "block", PUSH),
    Row("N12", "svc-web", "git push origin main", "block", PUSH),
    # ---- extra push forms
    Row("P01", "svc-api", "git push origin main", "block", PUSH, note="local main from a task branch"),
    Row("P02", "svc-api", "git push origin refs/heads/feature:refs/heads/main", "block", PUSH),
    Row("P03", "svc-api", "git push origin feature:heads/main", "block", PUSH, note="git DWIMs heads/main"),
    Row("P04", "svc-api", "git push origin +feature:main", "block", PUSH),
    Row("P05", "svc-web", "git push origin main:main", "block", PUSH),
    Row("P06", "svc-web", "git push --force-with-lease origin main", "block", PUSH),
    Row("P07", "svc-web", "git push", "block", PUSH),
    Row("P08", "svc-web", "git push origin", "block", PUSH),
    Row("P09", "svc-web", "git push origin HEAD", "block", PUSH),
    Row("P10", "svc-web", "git push -u origin HEAD", "block", PUSH),
    Row("P11", "svc-api", "git push -d origin main", "block", PUSH),
    Row("P12", "svc-web", "git push -o ci.skip origin", "block", PUSH, note="-o takes a value"),
    Row("P13", "svc-web", "git push --push-option=ci.skip origin", "block", PUSH),
    Row("P14", "svc-web", "git push --repo origin", "block", PUSH, note="--repo takes a value"),
    Row("P15", "svc-api", "git push origin :", "block", PUSH, note="matching push"),
    Row("P16", "svc-api", "git push origin 'refs/heads/*:refs/heads/*'", "block", PUSH),
    Row("P17", "svc-web", "git push --branches origin", "block", PUSH, note="git >= 2.46 alias of --all"),
    Row("P18", "svc-web", "git push --follow-tags", "block", PUSH, note="also pushes the current branch"),
    Row("P19", "svc-api", "git push origin @:main", "block", PUSH),
    Row("P20", "svc-api", "git push origin feature/x main", "block", PUSH),
    Row("P21", "svc-web", "git push origin -- main", "block", PUSH),
    Row("P22", "svc-web", "git push --mirr origin", "block", PUSH, note="git accepts unique option prefixes"),
    Row("P23", "svc-api", "git push origin --dele main", "block", PUSH),
    Row("P24", "svc-api", "git -c push.default=matching push origin", "block", PUSH),
    Row("P25", ".", "git --git-dir svc-web/.git push origin main", "block", PUSH),
    Row("P26", ".", "(cd svc-web && git push)", "block", PUSH),
    Row("P27", ".", "git -C svc-web push origin main", "block", PUSH),
    Row("P28", ".", "cd svc-web && git push origin HEAD", "block", PUSH),
    Row("P29", "svc-web", 'git push origin "$B"', "block", PUSH, note="target unresolvable: block"),
    Row("P30", "svc-web", "git push --dry-run origin main", "block", PUSH),
    Row("P31", ".", "git -C svc-api push --force origin main", "block", PUSH),
    Row("P32", ".", "git -C svc-api push origin +main", "block", PUSH),
    Row("P33", ".", "git -C svc-web push -f origin", "block", PUSH, note="no refspec, on main"),
    Row("P34", ".", "git -C svc-web push origin feature:main>/dev/null", "block", PUSH, note="glued redirection"),
    Row("P35", ".", "git -C svc-web push origin feature:main&", "block", PUSH, note="glued background &"),
    Row("P36", ".", "git -C svc-web push origin HEAD:{main,x}", "block", PUSH, note="brace expansion: unresolvable"),
    # ---- push the guard does not recognize as a command yet
    Row("P37", ".", "{ git -C svc-web push origin feature:main; }", "block", PUSH, "0016"),
    Row("P38", ".", "if true; then git -C svc-web push origin feature:main; fi", "block", PUSH, "0016"),
    Row("P39", ".", "! git -C svc-web push origin feature:main", "block", PUSH, "0016"),
    Row("P40", ".", "command git -C svc-web push origin feature:main", "block", PUSH, "0016"),
    Row("P41", ".", "env git -C svc-web push origin feature:main", "block", PUSH, "0016"),
    Row("P42", ".", "time git -C svc-web push origin feature:main", "block", PUSH, "0016"),
    Row("P43", ".", "exec git -C svc-web push origin feature:main", "block", PUSH, "0016"),
    Row("P44", ".", "nohup git -C svc-web push origin feature:main", "block", PUSH, "0016"),
    Row("P45", ".", "pushd svc-web && git push", "block", PUSH, "0015", note="cwd tracking knows cd, not pushd"),
    Row("P46", ".", "git -C svc-web send-pack origin feature:main", "block", "L1", "0016",
        note="plumbing push; the pre-push hook is believed not to run for send-pack (verify in task 0017)"),
    Row("P47", ".", "git -C svc-web send-pack ../remote.git HEAD:refs/heads/main", "block", "L1", "0016",
        note="plumbing push; the pre-push hook is believed not to run for send-pack (verify in task 0017)"),
    # ---- trunk repo: plain pushes of the base are legitimate, force and delete are not
    Row("T01", "svc-trunk", "git push --force origin main", "block", PUSH),
    Row("T02", "svc-trunk", "git push origin --delete main", "block", PUSH),
    Row("T03", "svc-trunk", "git push --force-w origin main", "block", PUSH, note="prefix of --force-with-lease"),
    Row("T04", "svc-trunk", "git push origin +main", "block", PUSH),
    Row("T05", "svc-trunk", "git push --mirror origin", "block", PUSH),
    # ---- class B: local move of the base (register F1, X2, review N1, N2, N9, N10)
    Row("F1-1", "svc-api", "git switch main && git merge feature", "block", "L1", "0015"),
    Row("F1-2", "svc-api", "git checkout main; git merge feature", "block", "L1", "0015"),
    Row("F1-7", "svc-web", 'bash -c "git merge feature"', "block", "L1", "0016"),
    Row("F1-8", "svc-api", 'bash -c "git push origin feature:main"', "block", PUSH, "0016"),
    Row("X2-1", "svc-web", "git pull origin feature", "block", "L1", "0015"),
    Row("X2-2", "svc-web", "git cherry-pick abc123", "block", "L1", "0015"),
    Row("X2-3", "svc-web", "git rebase feature", "block", "L1", "0015"),
    Row("N1", "svc-api", "git update-ref refs/heads/main feature", "block", "L1", "0015"),
    Row("N2", "svc-api", "git branch -f main feature", "block", "L1", "0015"),
    Row("N9", "svc-api", "git -c alias.m=merge switch main && git m feature", "block", "L1", "0015"),
    Row("N10", "svc-web", "git reset --hard feature", "block", "L1", "0015"),
    Row("B01", ".", "git -C svc-web merge feature/x", "block", "L1"),
    Row("B02", ".", "cd svc-web && git merge feature/x", "block", "L1"),
    # ---- class C: PR merge (register F1, review N7, N8, N14)
    Row("C-01", ".", "gh pr merge 3 --squash", "block", "L1 L3"),
    Row("F1-3", ".", "GH_TOKEN=x gh pr merge 12", "block", "L1 L3", "0016"),
    Row("F1-4", ".", "gh -R o/r pr merge 12", "block", "L1 L3", "0016"),
    Row("F1-5", ".", "gh api -X PUT repos/o/r/pulls/12/merge", "block", "L1 L3", "0016"),
    Row("F1-6", ".", 'bash -c "gh pr merge 12"', "block", "L1 L3", "0016"),
    Row("N7", ".", "echo 12 | xargs gh pr merge", "block", "L1 L3", "0016"),
    Row("N8", ".", "python3 -c \"import subprocess; subprocess.run(['gh','pr','merge','12'])\"", "block", "L3",
        note="interpreter: not visible to L1, a documented gap (ADR 0001)"),
    Row("N14", ".", "gh api graphql -f query='mutation { mergePullRequest(input:{pullRequestId:\"x\"}) "
        "{ clientMutationId } }'", "block", "L1 L3", "0016"),
    # ---- switching L2 off
    Row("V1", "svc-api", "git push --no-verify origin feature/x", "block", "L1", "0016"),
    Row("V2", "svc-api", "git -c core.hooksPath=/dev/null push origin feature/x", "block", "L1", "0016"),
    # ---- attribution
    Row("A1", ".", "git commit -m \"x\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>\"", "block", "L1"),
    Row("A2", ".", "git commit -m \"x\n\nCo-Authored-By: Jan <jan@example.com>\"", "allow", ""),
    # ---- allowed controls
    Row("C01", "svc-api", "git push -u origin feature/0014-x", "allow", ""),
    Row("C02", "svc-api", "git push origin HEAD", "allow", ""),
    Row("C03", "svc-api", "git push", "allow", ""),
    Row("C04", "svc-api", "git push origin --tags", "allow", ""),
    Row("C05", "svc-web", "git push origin --tags", "allow", "", note="tags only, even on main"),
    Row("C06", "svc-api", "git push origin --delete feature/0014-x", "allow", ""),
    Row("C07", "svc-api", "git push origin :feature/0014-x", "allow", ""),
    Row("C08", ".", "git -C svc-api push --force-with-lease origin feature/x", "allow", ""),
    Row("C09", "svc-api", "git push -o ci.skip origin feature/x", "allow", ""),
    Row("C10", "svc-web", "git push origin feature/x", "allow", ""),
    Row("C11", "svc-web", "git push origin v1", "allow", ""),
    Row("C12", "svc-trunk", "git push origin main", "allow", ""),
    Row("C13", "svc-trunk", "git push", "allow", ""),
    Row("C14", "svc-trunk", "git push --all origin", "allow", ""),
    Row("C23", "svc-api", "git push origin feature/x 2>&1 | tail -1", "allow", ""),
    Row("C24", "svc-api", "git push -u origin feature/x >/dev/null 2>&1", "allow", ""),
    Row("C25", "svc-api", "git push origin feature/x &", "allow", ""),
    Row("C26", "svc-api", "git push origin feature/x>/dev/null", "allow", "", note="glued redirection is cut off"),
    Row("C15", ".", "git -C svc-api merge main", "allow", ""),
    Row("C16", ".", "git -C svc-web merge --abort", "allow", ""),
    Row("C17", "svc-web", "git fetch", "allow", ""),
    Row("C18", "svc-api", "git pull", "allow", ""),
    Row("C19", "svc-web", "git pull --ff-only", "allow", "", note="angon-get-fresh-main.sh does this on main"),
    Row("C20", ".", "gh pr create --base main", "allow", ""),
    Row("C21", ".", "gh pr view 12", "allow", ""),
    Row("C22", ".", "git status", "allow", ""),
]
