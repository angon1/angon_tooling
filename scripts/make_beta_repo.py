#!/usr/bin/env python3
"""Write the beta feedback repo's files from the export's headings (angon/feedback.py), so the form cannot drift.

    python3 scripts/make_beta_repo.py OUT_DIR

Writes OUT_DIR/.github/ISSUE_TEMPLATE/beta-feedback.yml (the issue form: one field per export section, a required
PUBLIC checkbox) and OUT_DIR/README.md. The owner copies them into the beta repo by hand.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parent.parent
sys.path.insert(0, str(ROOT))

from angon.feedback import CAP, EXPORT_REL, FORM_HEADINGS, PUBLIC_CHECK, QUESTIONS  # noqa: E402

BETA_REPO = "angon1/angon-beta-feedback"
SEND = (f'gh issue create --repo {BETA_REPO} --title "[beta] <nickname>" --body-file {EXPORT_REL}')
HINTS = {
    "Feedback entries": "REVIEW FIRST: the agent wrote these about your project; they can name paths, clients and code.",
    "Your answers": "Answer each question in a line or two.",
}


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
    body.append({"type": "checkboxes", "id": "checklist", "attributes": {
        "label": FORM_HEADINGS[-1], "options": [{"label": PUBLIC_CHECK, "required": True}]}})
    return {"name": "Beta feedback", "description": "angon_tooling beta: your reviewed feedback export",
            "title": "[beta] <nickname>", "body": body}


def form_yaml():
    """form() as block YAML; every string is a JSON string, which YAML reads as a double-quoted scalar."""
    q = json.dumps
    data = form()
    lines = [f"name: {q(data['name'])}", f"description: {q(data['description'])}", f"title: {q(data['title'])}",
             "body:"]
    for field in data["body"]:
        lines.append(f"  - type: {field['type']}")
        if "id" in field:
            lines.append(f"    id: {field['id']}")
        lines.append("    attributes:")
        for key, value in field["attributes"].items():
            if key == "options":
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

## Sections (the export's and the form's)
{sections}

"Your answers" asks:
{questions}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="the dir to write into")
    out = Path(ap.parse_args().out)
    path = out / ".github/ISSUE_TEMPLATE/beta-feedback.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(form_yaml())
    (out / "README.md").write_text(readme())
    print(f"wrote {path} and {out / 'README.md'}")


if __name__ == "__main__":
    main()
