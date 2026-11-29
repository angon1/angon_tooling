#!/usr/bin/env python3
"""Write the beta feedback repo's files from the export's headings (angon/feedback.py), so the form cannot drift.

    python3 scripts/make_beta_repo.py OUT_DIR

Writes into OUT_DIR: .github/ISSUE_TEMPLATE/beta-feedback.yml (the export form: one field per export section, a
required PUBLIC checkbox), .github/ISSUE_TEMPLATE/beta-issue.yml (one problem mid-beta), labels.json (the labels the
forms set and one per severity, for `gh label create`) and README.md. The owner copies them into the beta repo.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parent.parent
sys.path.insert(0, str(ROOT))

from angon.feedback import (CAP, CATEGORIES, EXPORT_REL, FORM_HEADINGS, PUBLIC_CHECK, QUESTIONS,  # noqa: E402
                            SEVERITIES)

BETA_REPO = "angon1/angon-beta-feedback"
SEND = (f'gh issue create --repo {BETA_REPO} --title "[beta] <nickname>" --body-file {EXPORT_REL}')
HINTS = {
    "Feedback entries": "REVIEW FIRST: the agent wrote these about your project; they can name paths, clients and code.",
    "Your answers": "Answer each question in a line or two.",
}
# "install" is a beta problem the feedback rule's categories (parts of the instance) have no word for
ISSUE_CATEGORIES = ("install", *CATEGORIES)
ISSUE_CHECK = "I redacted this issue; this repo is PUBLIC"  # PUBLIC_CHECK names the export, which this form is not
LABELS = [{"name": "beta-export", "color": "1d76db", "description": "A reviewed feedback export"},
          {"name": "beta-issue", "color": "d93f0b", "description": "One problem reported mid-beta"},
          {"name": "blocker", "color": "b60205", "description": "Severity: stopped the work"},
          {"name": "annoying", "color": "fbca04", "description": "Severity: slowed the work down"},
          {"name": "minor", "color": "c5def5", "description": "Severity: small"},
          {"name": "positive", "color": "0e8a16", "description": "Worked notably well"}]


def form():
    """The issue form as data: a markdown intro, one textarea per export section, the checklist as checkboxes."""
    body = [{"type": "markdown", "attributes": {"value": (
        f"Paste each section of your reviewed `{EXPORT_REL}` into its field (or send the whole file with "
        f"`gh issue create`, see the README). This repo is PUBLIC, and an edited issue keeps its first version.")}}]
    for heading in FORM_HEADINGS[:-1]:
        attrs = {"label": heading, "description": HINTS.get(heading, "Paste this section of the export.")}
        if heading == "Your answers":
            attrs["value"] = "\n".join(f"- {q}: " for q in QUESTIONS)
        body.append({"type": "textarea", "id": heading.lower().replace(" ", "-"), "attributes": attrs,
                     "validations": {"required": heading == "Your answers"}})
    body.append(public_check(FORM_HEADINGS[-1]))
    return {"name": "Beta feedback", "description": "angon_tooling beta: your reviewed feedback export",
            "title": "[beta] <nickname>", "labels": ["beta-export"], "body": body}


def public_check(label, text=PUBLIC_CHECK):
    return {"type": "checkboxes", "id": "checklist", "attributes": {
        "label": label, "options": [{"label": text, "required": True}]}}


def issue_form():
    """The single-problem form: what happened, category and severity from angon/feedback.py, versions, OS."""
    def field(kind, id_, label, required=False, **attrs):
        return {"type": kind, "id": id_, "attributes": {"label": label, **attrs},
                "validations": {"required": required}}
    body = [{"type": "markdown", "attributes": {"value": (
        "One problem during the beta (a blocker, or anything you do not want to keep for the export). This repo is "
        "PUBLIC, and an edited issue keeps its first version: redact paths, names and code first.")}},
            field("textarea", "what-happened", "What happened", True,
                  description="The step, the command or prompt, and what you saw."),
            field("textarea", "expected", "What you expected"),
            field("dropdown", "category", "Category", True, options=list(ISSUE_CATEGORIES)),
            field("dropdown", "severity", "Severity", True, options=list(SEVERITIES)),
            field("input", "angon-version", "angon version", description="`cat angon_tooling/VERSION`"),
            field("input", "claude-version", "Claude Code version", description="`claude --version`"),
            field("input", "os", "OS"),
            public_check("Checklist", ISSUE_CHECK)]
    return {"name": "Beta: problem", "description": "angon_tooling beta: one problem, without waiting for the export",
            "title": "[beta-issue] <short summary>", "labels": ["beta-issue"], "body": body}


def form_yaml(data):
    """An issue form as block YAML; every string is a JSON string, which YAML reads as a double-quoted scalar
    (a list, as JSON, is a YAML flow sequence)."""
    q = json.dumps
    lines = [f"name: {q(data['name'])}", f"description: {q(data['description'])}", f"title: {q(data['title'])}",
             f"labels: {q(data['labels'])}", "body:"]
    for field in data["body"]:
        lines.append(f"  - type: {field['type']}")
        if "id" in field:
            lines.append(f"    id: {field['id']}")
        lines.append("    attributes:")
        for key, value in field["attributes"].items():
            if key == "options" and field["type"] == "dropdown":
                lines.append("      options:")
                lines += [f"        - {q(opt)}" for opt in value]
            elif key == "options":
                lines.append("      options:")
                for opt in value:
                    lines += [f"        - label: {q(opt['label'])}", f"          required: {q(opt['required'])}"]
            else:
                lines.append(f"      {key}: {q(value)}")
        if "validations" in field:
            lines += ["    validations:", f"      required: {q(field['validations']['required'])}"]
    return "\n".join(lines) + "\n"


def readme():
    sections = "\n".join(f"- {h}" for h in FORM_HEADINGS)
    questions = "\n".join(f"- {q}" for q in QUESTIONS)
    return f"""# angon-beta-feedback

Feedback channel for the angon_tooling beta. No code and no releases here: the owner gives you the archive.

## This repo is PUBLIC
- Everything posted here is public and indexed by search engines.
- Editing an issue keeps the original body in its edit history, which anyone can read: redact **before** you post.
- Only the owner can delete an issue. If something leaked, comment "please delete" without repeating the data, and
  the owner deletes the issue.

## Send feedback
1. In your project_dir run `/angon-feedback export` (or `python3 angon_tooling/scripts/angon.py feedback export`). It
   writes `{EXPORT_REL}` and sends nothing.
2. Review every section, "Feedback entries" first; fill in "Your answers" and tick the checklist.
3. Send it, one of:
   - **New issue → Beta feedback**: paste each section into its field.
   - From your terminal (you run it, angon never does):
     ```bash
     {SEND}
     ```
   - A pull request that adds the file as `exports/<nickname>-<YYYY-MM-DD>.md`, for example when it is over
     GitHub's issue limit of 65,536 characters (the export stays under {CAP:,}).

## One problem mid-beta
A blocker, or a problem you want fixed before your export: **New issue → Beta: problem** (what happened, category,
severity, versions, OS). The same PUBLIC rules apply.

## Labels
The forms set `beta-export` and `beta-issue`; the owner adds a severity label (blocker, annoying, minor, positive) when
triaging.

## Sections (the export's and the form's)
{sections}

"Your answers" asks:
{questions}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="the dir to write into")
    out = Path(ap.parse_args().out)
    forms = out / ".github/ISSUE_TEMPLATE"
    forms.mkdir(parents=True, exist_ok=True)
    (forms / "beta-feedback.yml").write_text(form_yaml(form()))
    (forms / "beta-issue.yml").write_text(form_yaml(issue_form()))
    (out / "labels.json").write_text(json.dumps(LABELS, indent=2) + "\n")
    (out / "README.md").write_text(readme())
    for rel in (".github/ISSUE_TEMPLATE/beta-feedback.yml", ".github/ISSUE_TEMPLATE/beta-issue.yml", "labels.json",
                "README.md"):
        print(f"wrote {out / rel}")


if __name__ == "__main__":
    main()
