"""The beta feedback repo's issue form and README (task #0181) come from `angon/feedback.py`, so the form cannot drift
from the export: `scripts/make_beta_repo.py` writes them; TESTER.md and the README share one Network section."""
import re
import sys

from conftest import TOOLING, run
from make_beta_repo import form, form_yaml, readme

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
    text = form_yaml()
    labels = re.findall(r'^      label: "(.+)"$', text, re.M)
    assert labels == list(feedback.FORM_HEADINGS)
    assert f'        - label: "{feedback.PUBLIC_CHECK}"\n          required: true' in text
    assert "\t" not in text and text.startswith('name: "Beta feedback"\n')


def test_readme_lists_the_sections_and_the_privacy_facts():
    text = readme()
    for heading in feedback.FORM_HEADINGS:
        assert f"- {heading}" in text
    for fact in ("PUBLIC", "edit history", "please delete", "--body-file notes/angon_feedback_export.md",
                 "65,536"):
        assert fact in text


def test_script_writes_both_files(tmp_path):
    run([sys.executable, str(TOOLING / "scripts" / "make_beta_repo.py"), str(tmp_path)])
    assert (tmp_path / ".github/ISSUE_TEMPLATE/beta-feedback.yml").read_text() == form_yaml()
    assert (tmp_path / "README.md").read_text() == readme()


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
                 "angon_local/", "nickname"):
        assert item in text, item
