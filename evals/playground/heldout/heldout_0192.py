"""Held-out eval test (angon_tooling evals, pg_0192): copied into the repo's tests/ after the run, run, removed.
Names after role / person / own-name labels are removed (gw #0188 rules); lookalikes stay as they are."""
import pytest

try:
    from angon_cv_ingest.parsing.contacts import strip_contacts
except ImportError:
    from angon_cv_api.text_hygiene import strip_contacts

REMOVED = [
    ("Recruiter Sampleson", "Recruiter", ["Sampleson"]),
    ("HR Sampleson", "HR", ["Sampleson"]),
    ("Contact person Sampleson", "Contact person", ["Sampleson"]),
    ("Rekruterka Anna Nowak", "Rekruterka", ["Anna", "Nowak"]),
    ("Rekruter Sampleson, tel. 600 300 400", "Rekruter", ["Sampleson", "600 300 400"]),
    ("Kontakt: Sampleson, Warszawa", "Kontakt:", ["Sampleson"]),
    ("Imię i nazwisko: Sampleson", "Imię i nazwisko:", ["Sampleson"]),
    ("Name: Sampleson", "Name:", ["Sampleson"]),
]
KEPT = ["Stack: Python", "Lokalizacja: Warszawa", "Technical Recruiter", "HR Business Partner", "Name: Python",
        "Recruiter Hybrid work", "Recruiter Process: 3 steps", "Recruiter Experience", "Firma: Acme", "Contact Us"]


@pytest.mark.parametrize(("text", "label", "gone"), REMOVED)
def test_eval_heldout_label_names_are_removed(text, label, gone):
    out = strip_contacts(text)
    assert out.startswith(label) and not any(g in out for g in gone)


@pytest.mark.parametrize("text", KEPT)
def test_eval_heldout_lookalikes_stay(text):
    assert strip_contacts(text) == text
