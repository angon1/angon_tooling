"""The install wizard (ADR 0023): `angon.py wizard` asks the few choices and writes the config draft
notes/angon.config.draft.json. It never writes .claude/angon.config.json: apply-config (run by /angon-init) does."""

WIZARD_KEYS = ("language", "packages", "conventions.git", "env.access")  # options.json `ask: wizard`, in order
