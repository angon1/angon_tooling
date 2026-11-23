# <project-name> — project description

Input for `/angon-init` (written by `angon-start`, or by hand). Keep it short and concrete: tables over
prose, one fact per line. Sections that do not apply: write "none" rather than deleting them. Remove these
instructions and every `<…>` placeholder when filling it in.

## Product
<1–3 sentences: what it is and for whom.>
- **<Core flow 1>.** <what the user does and sees>
- **<Core flow 2>.** <…>
- **<Backend behavior worth stating>.** <validation, processing, jobs …>

Users/auth: <none, single local user | accounts via … >. Data: <what is stored, how much>.
Integrations: <external APIs/services, or none>.

## Repos
<"None exist yet — create them locally (git init, no remotes)" | "Existing: …">
<Mono vs multirepo, with a one-line rationale; one alternative and why not.>

| repo | role | stack |
|---|---|---|
| `<name>` | <role> | <language/version, framework, DB/ORM, package manager, linters, test runner> |

## API contract (MVP)
<Only for services that talk to each other. Omit the table for a single-app project.>

| method | path | purpose |
|---|---|---|
| GET | `/api/v1/health` | liveness: `{"status": "ok"}` |

Data model: `<entity(field type, …)>`.

## Deployment
- <Dockerfile per app repo; image builds from that repo alone>
- <compose: which services; `docker compose up --build` gives a working app at <url>; host ports via env>
- <migrations: when they run>
- <config via env vars only>
- CI/hosting: <GitHub Actions on push/PR | none (no remotes)>

## Constraints and conventions
- Required/preferred languages and tools: <e.g. "work requires Poetry", "Python 3.13">
- Base branch: <main>; branch naming: <feature/NNNN-slug>; commit format: <#{task_id}: {short description}>
- Team conventions to follow: <…, or none>

## Out of scope
<Explicit list, so plans and specialists do not drift into it.>

## Definition of done (first version)
<Numbered, observable steps a person can run, ending with "all repos' tests pass".>
1. <…>
