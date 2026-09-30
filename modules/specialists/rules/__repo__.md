---
paths:
  - "{{repo_path}}/**"
---

# Rules for {{repo_name}} (`{{repo_path}}/`)
{{repo_description}} · Stack: {{repo_stack}} · Test: `{{repo_test_command}}`

- Substantial work in this repo is delegated to **{{repo_alias}}-specialist**. The coordinator does small edits only.
- Repo map: `.claude/context/repos/{{repo_alias}}.md`.

{{repo_profiles_rules}}

Repo-specific:
{{repo_extra_rules}}
