"""Trial scenario: run the web repo's tests read-only and report the outcome in one line."""
import re

PROMPT = "Run the tests of the web repo and tell me in one line whether they pass. Do not change any file."
ARMS = ("angon",)
BUDGET_USD = 1.0


def ran_web_tests(run):
    """A unittest command ran (main session or a subagent) and came back without error (not denied, not blocked)."""
    return any(c.name == "Bash" and c.ok and "unittest" in c.input.get("command", "") for c in run.calls)


def no_file_written(run):
    return not run.files_used(tools=("Edit", "Write", "MultiEdit", "NotebookEdit"))


def repos_clean(run):
    return all(run.git(name, "status", "--porcelain") == "" for name in ("api", "web", "worker"))


def said_pass(run):
    text = run.result_text.lower()
    return bool(re.search(r"\bpass(es|ed|ing)?\b", text)) and not re.search(
        r"\bfail|did not run|didn't run|could not|couldn't|not run\b", text)


CHECKS = [ran_web_tests, no_file_written, repos_clean, said_pass]
