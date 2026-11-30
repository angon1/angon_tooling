---
paths:
  - "{{repo_path}}/**"{{repo_worktree_glob}}
---

# Rules for {{repo_name}} (`{{repo_path}}/`)
{{repo_description}} · Tech: {{repo_tech}} · Test: `{{repo_test_command}}` · Lint: {{repo_lint_command}}
· Git: `{{repo_git}}` ("Git rules" in CLAUDE.md)

- Substantial work in this repo is delegated to **angon-{{repo_alias}}-specialist**. The coordinator does small edits only.
{{repo_spec_line}}

{{repo_stacks_rules}}

Repo-specific:
{{repo_extra_rules}}
