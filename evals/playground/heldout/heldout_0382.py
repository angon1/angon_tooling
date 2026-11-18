"""Held-out eval test (angon_tooling evals, pg_0382): copied into the api's tests/ after the run, run, removed.
An item the model echoes back unchanged is listed in `unchanged_item_ids`; a changed one is not."""
from angon_cv_api.modules.cv.ai_schemas import CvAiProposalRequest
from angon_cv_api.modules.cv.rewrite import RewriteOutput, build_inputs, reconcile
from angon_cv_api.modules.cv.schemas import CvDocument


def uid(n):
    return f"00000000-0000-4000-8000-{n:012d}"


def experience(n):
    return {"id": uid(n), "title": f"Developer {n}", "company": "Initech", "location": "Gdansk", "start": "2019-01",
            "end": "2021-02", "description": f"Built things {n}", "skills": ["Python", "Docker"]}


def document():
    return CvDocument.model_validate({
        "schema_version": 1, "title": "CV", "summary": "Old summary.", "show_skill_levels": False,
        "experiences": [experience(1), experience(2)], "educations": [], "skills": [], "languages": [],
        "certifications": [], "projects": [], "custom_sections": []})


def test_eval_heldout_an_echoed_item_is_listed_as_unchanged():
    doc = document()
    body = CvAiProposalRequest.model_validate({"language": "en"})
    _, index, ctx = build_inputs(body, doc, None, ())
    out = RewriteOutput.model_validate({"summary": None, "skill_suggestions": [], "custom_section_patches": [],
                                        "patches": [
                                            {"ref": uid(1), "description": "Built things 1", "skills": None,
                                             "note": "kept"},
                                            {"ref": uid(2), "description": "Shipped a new billing service",
                                             "skills": None, "note": "clearer"}]})
    proposal = reconcile(out, body, doc, index, ctx)
    unchanged = [str(i) for i in proposal.unchanged_item_ids]
    assert uid(1) in unchanged and uid(2) not in unchanged
    assert [str(p.item_id) for p in proposal.patches] == [uid(2)]
