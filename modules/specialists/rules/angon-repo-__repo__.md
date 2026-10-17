---
paths:
  - "{{repo_path}}/**"
---

# Rules for {{repo_name}} (`{{repo_path}}/`)
{{repo_description}} · Stack: {{repo_stack}} · Test: `{{repo_test_command}}` · Lint: {{repo_lint_command}}
· Git: {{repo_git}}

- Substantial work in this repo is delegated to **angon-{{repo_alias}}-specialist**. The coordinator does small edits only.
- Repo map: `docs/repos/{{repo_alias}}.md`.
{{repo_spec_line}}

{{repo_profiles_rules}}

Repo-specific:
{{repo_extra_rules}}
