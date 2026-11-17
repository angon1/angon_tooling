# Project helper Makefile — PROJECT-OWNED: seeded once by angon_tooling, never overwritten by a re-render.
# Fill it in (or refresh it after the stack changes) with /angon-ops-setup. Edit freely.
# Env values live only in each repo's gitignored .env (compose reads it via --project-directory <repo>);
# never write values into this file. envrun <repo> -- <cmd> is for commands that do not read .env themselves.
ENVRUN := .claude/angon/bin/envrun
s ?=
n ?= 200
repos ?=
milestone ?=
format ?=

.PHONY: help fresh-main roadmap up down restart logs logs-follow ps status test

help: ## list targets
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 16

fresh-main: ## repos on a fresh base branch (repos="api web" to limit)
	./angon-get-fresh-main.sh $(repos)

roadmap: ## roadmap view (milestone=M2|<id>|backlog|ideas, format=md|html; html writes tasks/ROADMAP.html)
	@python3 .claude/angon/bin/roadmap.py $(if $(milestone),--milestone $(milestone)) $(if $(format),--format $(format))

up down restart logs logs-follow ps status test: ## not configured yet
	@echo "make $@: not configured yet — run /angon-ops-setup in Claude" >&2; exit 1
