"""`.claude/angon/tips.mk` (task #0180): a standalone make file with friendly help on the enabled components.

`make -f .claude/angon/tips.mk` prints one line per component; `m=<component>` prints its skills with their
triggers, its hooks and what they do, and (ops) the project Makefile's targets. The project Makefile includes it
(`-include`), so `make tips` works there too.
"""
import ast
import re
import textwrap

TIPS_MK = ".claude/angon/tips.mk"
INDEX_WIDTH = 72  # characters of a component's description on its index line
WRAP = 100


def hook_summary(source):
    """First docstring line of a hook script, without its `(logic: ...)` / `(task #...)` pointer."""
    line = (ast.get_docstring(ast.parse(source)) or "").splitlines()[0]
    return re.sub(r"\s*\((?:logic:|task #)[^)]*\)", "", line)


def _echo(line):
    """A recipe line printing `line` verbatim: shell single quotes, make's `$` doubled."""
    return "\t@printf '%s\\n' '" + line.replace("'", "'\\''").replace("$", "$$") + "'"


def _detail(name, meta, hooks):
    # hooks say what the component does; the full description only without them (it names other components)
    text = meta["description"] if not hooks else textwrap.shorten(meta["description"], INDEX_WIDTH, placeholder=" …")
    lines = textwrap.wrap(f"{name}: {text}", WRAP, break_on_hyphens=False)
    if meta.get("skills"):
        lines.append("skills (use it when):")
        for skill, when in meta["skills"].items():
            lines += textwrap.wrap(f"/{skill} — {when}", WRAP, initial_indent="  ", subsequent_indent="    ",
                                   break_on_hyphens=False)
    if hooks:
        lines.append("hooks:")
        lines += [f"  {hook}" for hook in hooks]
    out = [_echo(line) for line in lines]
    if any(spec["dest"] == "Makefile" for spec in meta.get("templates", {}).values()):  # project-owned, changes after render: read at run time
        out += [_echo("make targets (project Makefile, make <target>):"),
                "\t@grep -E '^[a-zA-Z0-9_-]+:.*## ' Makefile 2>/dev/null | sed -E 's/:.*## /\\t/' | expand -t 16"
                " | sed 's/^/  /' || true"]
    return out


def tips_mk(components, header):
    """The tips.mk text for [(name, component.json meta, [hook summary, ...])] in render order."""
    lines = [header, "m ?=", "", ".PHONY: tips", "",
             "tips: ## angon tips: one line per component (m=<component> for one)", "ifeq ($(m),)",
             _echo(f"angon tips — one component: make -f {TIPS_MK} m=<component>")]
    lines += [_echo(f"  {name:<15} {textwrap.shorten(meta['description'], INDEX_WIDTH, placeholder=' …')}")
              for name, meta, _ in components]
    for name, meta, hooks in components:
        lines += [f"else ifeq ($(m),{name})", *_detail(name, meta, hooks)]
    lines += ["else", f"\t@echo 'no enabled component $(m): make -f {TIPS_MK} lists them' >&2; exit 1", "endif"]
    return "\n".join(lines) + "\n"
