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

## 3. Tag and publish (owner)
```bash
git tag vX.Y.Z && git push origin vX.Y.Z
python3 scripts/build_release.py --ref vX.Y.Z
gh release create vX.Y.Z --title vX.Y.Z --notes-file <the CHANGELOG section> \
    dist/angon_tooling-X.Y.Z.tar.gz* dist/angon_tooling-X.Y.Z-tester.tar.gz* dist/test-matrix-vX.Y.Z.json
python3 scripts/smoke_release.py --release vX.Y.Z   # downloads the assets with gh, checks sha256, smokes them
```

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
Testers get the tester archive from the owner (the tooling repo is private).
