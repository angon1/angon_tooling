# How we work

- **Planning:** roadmap → milestones → tasks. The status page is generated from the task files; never edit it.
- **Branches and commits:** one task branch per task and repo (`{type}/{NNNN}-slug`); commit messages
  `[NNNN] short description`; PRs are merged by a person.
- **Tests first:** data contract → declarations → unit tests → implementation.
- **Decisions:** project-wide ADRs here, area ADRs in the repo's `docs/decisions/`.
- **Env:** local values in each repo's gitignored `.env` (from `.env.example`); remote credentials only in
  your own environment, never in files or chat.
