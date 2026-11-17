# {{project_name}} — Change recipes (cross-repo)

> Read before one of the changes below. Maintained by `/angon-update-project-map`; each `/angon-update-repo-map`
> re-verifies its repo's steps. Updated: {{rendered_at}} (seed — no recipes yet).

Each step: repo + file + symbol, in the order the repos must change. A contract change starts at the
provider's source (a contract task when it is registered). 3–6 recipes for the changes that recur (a new field end to end, a new
endpoint, a new env var, a migration, a new integration).

<!--
## <Recipe name>
**Order:** <repo> (<artifact the next one waits for, e.g. commit openapi.json>) → <repo> → <repo>
**<repo alias>**
1. `<file>` `<symbol>`: what to add or change.
2. Tests `<file>`. Check: `<test command>`, `<lint command>`.
**<next repo alias>** (after <the step it waits for>)
1. ...
-->
