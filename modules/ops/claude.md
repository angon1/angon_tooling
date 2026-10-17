## Running the services
- `Makefile` in project_dir (project-owned; set up with `/angon-ops-setup`): `make help`, `make up`,
  `make down`, `make restart s=<service>`, `make status`, `make logs s=<service> n=<lines>`, `make test`,
  `make fresh-main`. Day to day: `/angon-ops`.
- Logs are bounded (`n=`); never follow them. Long or multi-service logs → **angon-log-reader** (summary,
  not a dump).
- Never delete data volumes or databases unless the user explicitly asks.
