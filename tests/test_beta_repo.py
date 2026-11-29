"""The beta feedback repo's issue form and README (task #0181) come from `angon/feedback.py`, so the form cannot drift
from the export: `scripts/make_beta_repo.py` writes them; TESTER.md and the README share one Network section."""
import re
import sys

from conftest import TOOLING, run
import json

from make_beta_repo import ISSUE_CHECK, LABELS, form, form_yaml, issue_form, readme

from angon import feedback

TESTER_MD = TOOLING / "TESTER.md"


def section(text, heading):
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def test_form_fields_are_the_export_headings_in_order(tmp_path):
    labels = [f["attributes"]["label"] for f in form()["body"] if f["type"] != "markdown"]
    assert labels == list(feedback.FORM_HEADINGS)
    export = feedback.build_export(tmp_path)  # an empty project gives every heading
    assert re.findall(r"^## (.+)$", export, re.M) == list(feedback.FORM_HEADINGS)


def test_the_public_checkbox_is_required_and_in_the_export(tmp_path):
    box = [f for f in form()["body"] if f["type"] == "checkboxes"]
    assert box[0]["attributes"]["options"] == [{"label": feedback.PUBLIC_CHECK, "required": True}]
    assert f"- [ ] {feedback.PUBLIC_CHECK}" in feedback.build_export(tmp_path)
    assert feedback.PUBLIC_CHECK == "I reviewed the export; this repo is PUBLIC"


def test_answers_field_lists_every_question_and_is_required():
    answers = next(f for f in form()["body"] if f.get("id") == "your-answers")
    assert answers["attributes"]["value"] == "\n".join(f"- {q}: " for q in feedback.QUESTIONS)
    assert answers["validations"]["required"] is True


def test_yaml_names_each_label_once_in_order():
    text = form_yaml(form())
    labels = re.findall(r'^      label: "(.+)"$', text, re.M)
    assert labels == list(feedback.FORM_HEADINGS)
    assert f'        - label: "{feedback.PUBLIC_CHECK}"\n          required: true' in text
    assert "\t" not in text and text.startswith('name: "Beta feedback"\n')
    assert '\nlabels: ["beta-export"]\n' in text


def test_readme_lists_the_sections_and_the_privacy_facts():
    text = readme()
    for heading in feedback.FORM_HEADINGS:
        assert f"- {heading}" in text
    for fact in ("PUBLIC", "edit history", "please delete", "--body-file notes/angon_feedback_export.md",
                 "65,536", "Beta: problem", "beta-issue", "beta-export"):
        assert fact in text


def test_issue_form_takes_category_and_severity_from_the_feedback_constants():
    data = issue_form()
    assert (data["name"], data["title"], data["labels"]) == ("Beta: problem", "[beta-issue] <short summary>",
                                                             ["beta-issue"])
    fields = {f.get("id"): f for f in data["body"]}
    assert fields["category"]["attributes"]["options"] == ["install", *feedback.CATEGORIES]
    assert fields["severity"]["attributes"]["options"] == list(feedback.SEVERITIES)
    assert [f["attributes"]["label"] for f in data["body"] if f["type"] in ("textarea", "input")] == [
        "What happened", "What you expected", "angon version", "Claude Code version", "OS"]
    assert fields["what-happened"]["validations"]["required"] is True
    assert fields["checklist"]["attributes"]["options"] == [{"label": ISSUE_CHECK, "required": True}]
    assert "PUBLIC" in ISSUE_CHECK
    assert "PUBLIC" in data["body"][0]["attributes"]["value"]


def test_issue_form_yaml_lists_dropdown_options_as_strings():
    text = form_yaml(issue_form())
    assert '\nlabels: ["beta-issue"]\n' in text
    severities = "".join(f'        - "{s}"\n' for s in feedback.SEVERITIES)
    assert f'      label: "Severity"\n      options:\n{severities}    validations:\n      required: true' in text


def test_labels_cover_the_form_labels_and_every_severity():
    names = [label["name"] for label in LABELS]
    assert names == ["beta-export", "beta-issue", *feedback.SEVERITIES]
    assert all(len(label["color"]) == 6 and label["description"] for label in LABELS)


def test_script_writes_every_file(tmp_path):
    out = run([sys.executable, str(TOOLING / "scripts" / "make_beta_repo.py"), str(tmp_path)]).stdout
    assert (tmp_path / ".github/ISSUE_TEMPLATE/beta-feedback.yml").read_text() == form_yaml(form())
    assert (tmp_path / ".github/ISSUE_TEMPLATE/beta-issue.yml").read_text() == form_yaml(issue_form())
    assert json.loads((tmp_path / "labels.json").read_text()) == LABELS
    assert (tmp_path / "README.md").read_text() == readme()
    assert f"wrote {tmp_path / 'labels.json'}" in out


def test_network_section_is_the_same_in_readme_and_tester_md():
    readme_net = section((TOOLING / "README.md").read_text(), "Network")
    assert readme_net == section(TESTER_MD.read_text(), "Network")
    for call in ("git push", "gh pr list", "gh pr view", "git clone", "gh release download", "TCP", "curl",
                 "Anthropic"):
        assert call in readme_net


def test_tester_md_is_one_page_with_the_send_steps():
    text = TESTER_MD.read_text()
    assert len(text.split()) <= 900
    for item in ("for evaluation only", "2-4 weeks", "/angon-feedback export", "edit history", "please delete",
                 "https://github.com/angon1/angon-beta-feedback",
                 "gh issue create --repo angon1/angon-beta-feedback",
                 "--body-file notes/angon_feedback_export.md", "pull request",
                 'grep -rnE "urllib|socket|requests|curl" angon_tooling/angon angon_tooling/components',
                 "angon_local/", "nickname", '"Beta: problem"'):
        assert item in text, item
