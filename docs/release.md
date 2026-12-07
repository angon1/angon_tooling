# Release runbook

The owner's steps for a release `vX.Y.Z` (dev-only: this file is not in the archives). Run them in the repo root,
on `main` with the milestone merged and `VERSION` + `CHANGELOG.md` set.

## 1. Gate
```bash
python3 scripts/test_matrix.py            # every supported Python; writes dist/test-matrix-vX.Y.Z.json
```

## 2. Build and smoke
```bash
python3 scripts/smoke_release.py          # builds HEAD (dist/), smokes both archives in fresh project dirs
python3 scripts/smoke_release.py dist/angon_tooling-X.Y.Z.tar.gz dist/angon_tooling-X.Y.Z-tester.tar.gz \
    --docker                              # the same in python:3.12/3.13/3.14-slim + git, as your user
```
Per archive: sha256, a project with one git repo, unpack, `install.sh --preset recommended`, apply-config, render,
doctor clean, CLAUDE.md/settings/init skills, git hooks, `tasks.py new`, `feedback export`, package `feedback` on
(tester) or off (dev), update (replace `angon_tooling/`, render, doctor), uninstall plan (changes nothing) and
`--yes` (only README "Uninstall" paths left, repo clean, hooks gone), reinstall without questions. Output: one
`PASS|FAIL <archive> <step> <seconds>` line per step; the full log is `dist/smoke/<archive>/smoke.log` (`--work`).
Exit 1 names the failed step. No model is used.

## 3. Tag in dev, publish the snapshot (owner)
Two remotes: `origin` = the private dev repo (all development, tags only, no GitHub releases), `public` =
`angon1/angon_tooling` (one `Release vX.Y.Z` commit per release, tags, GitHub releases with assets). `gh` picks the repo from the remote, so name it: PRs with `gh pr create -R <owner/name of origin>`,
releases with `-R angon1/angon_tooling`. Push over SSH (the remotes' `git@github.com:` URLs): HTTPS with the `gh`
token is refused for `.github/workflows/` without the `workflow` scope.
```bash
git tag vX.Y.Z && git push origin vX.Y.Z                      # dev: the tag only, no release
rm -rf dist/public.git && git init --bare dist/public.git     # always a fresh bare repo
python3 scripts/publish_snapshots.py --source . --target dist/public.git --all-tags --branch release/0.14.x=v0.14.2
python3 scripts/verify_public.py dist/public.git --source .   # must print OK
git -C dist/public.git push git@github.com:angon1/angon_tooling.git main release/0.14.x vX.Y.Z
```
The snapshots are rebuilt from all tags every time: same input, same SHAs, so the push only fast-forwards `main`
by the new `Release vX.Y.Z` commit and adds its tag. A push that is not a fast-forward means the old snapshots
changed (a rules or tag change): stop, nothing is forced. Keep the `--branch` list of every published release
branch. Rules and refusals: [features/publish.md](features/publish.md).
The snapshots form one line in semver order: each published tag must be an ancestor of the next one. A patch on an
older line after a newer release (v0.14.4 after v0.15.0) is refused (exit 2) until the tool chains each snapshot on
its nearest published ancestor; patches on the newest line (v0.14.3 after v0.14.2) are fine. Only released tags go
public: unreleased work on dev `main` never does.

**Tree check** (the public commit holds exactly the scrubbed tree of the dev tag): `verify_public.py` compares each
tag's tree with the snapshot it computes from the dev tag. After the push, the public tag must be that commit:
```bash
test "$(git ls-remote git@github.com:angon1/angon_tooling.git refs/tags/vX.Y.Z | cut -f1)" = \
     "$(git -C dist/public.git rev-parse vX.Y.Z)" && echo same
```

Assets are built from the public snapshot, not the dev tag (the archives embed the commit id), and released only in
the public repo:
```bash
rm -rf dist/snapshot && git clone -q dist/public.git dist/snapshot && git -C dist/snapshot checkout -q vX.Y.Z
python3 dist/snapshot/scripts/build_release.py --ref vX.Y.Z  # writes dist/snapshot/dist/ (archives + angon_install.sh)
python3 scripts/recreate_releases.py --notes vX.Y.Z --changelog dist/snapshot/CHANGELOG.md > dist/notes-vX.Y.Z.md
gh release create vX.Y.Z -R angon1/angon_tooling --title vX.Y.Z --notes-file dist/notes-vX.Y.Z.md \
    dist/snapshot/dist/angon_tooling-X.Y.Z.tar.gz* dist/snapshot/dist/angon_tooling-X.Y.Z-tester.tar.gz* \
    dist/snapshot/dist/angon_install.sh
python3 scripts/smoke_release.py --release vX.Y.Z   # downloads the assets from angon1/angon_tooling, checks sha256, smokes them
```
Every release carries `angon_install.sh` (the one-command installer, its version set by the build; no `.sha256` of
its own: it checks the archive's). The README one-liner fetches it from `releases/latest/download/`, which serves the
release marked Latest; prereleases and drafts never are. A release on an older line (a patch after a newer release)
takes `--latest=false`, else it becomes Latest and the one-liner installs the older line. After a Latest release,
run the README one-liner itself in a scratch dir:
```bash
mkdir -p dist/oneliner && cd dist/oneliner && \
curl -fsSLO https://github.com/angon1/angon_tooling/releases/latest/download/angon_install.sh && \
bash angon_install.sh proj --yes -- --preset recommended    # ends with `Next: cd <abs>/proj && claude`
```
The notes are the CHANGELOG section of the scrubbed snapshot, with `#NNNN` task refs as plain numbers (no autolink to
issues of the public repo). `dist/test-matrix-vX.Y.Z.json` stays local (it holds local paths). The new release becomes Latest unless it is a
prerelease (`--prerelease`).

Open point: `-exp` tags (`vX.Y.Z-exp.N`) are refused by `publish_snapshots.py`; whether they go public as orphan
tags or on a public `experimental` branch is decided at the first `-exp` release.

## 4. Beta feedback repo
```bash
python3 scripts/make_beta_repo.py OUT     # issue forms, labels.json, README from angon/feedback.py
# copy OUT/.github and OUT/README.md into a clone of angon1/angon-beta-feedback, commit, push
# (labels: gh api works on every gh version; old gh versions have no `gh label`)
python3 -c 'import json,sys; [print(l["name"], l["color"], l["description"], sep="\t") for l in json.load(open(sys.argv[1]))]' \
    OUT/labels.json | while IFS=$'\t' read -r name color desc; do
  gh api -X POST repos/angon1/angon-beta-feedback/labels -f name="$name" -f color="$color" -f description="$desc"
done
gh repo edit angon1/angon-beta-feedback --add-topic claude-code --add-topic beta-testing --add-topic feedback \
  --add-topic developer-tools --enable-wiki=false --enable-projects=false \
  --description "Public feedback channel for the angon_tooling beta (Claude Code project tooling): reviewed exports and single problem reports"
```
Testers take the tester archive from the public release: `gh release download vX.Y.Z -R angon1/angon_tooling -p '*-tester.tar.gz*'`.
