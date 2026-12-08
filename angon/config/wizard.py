"""The install wizard (ADR 0023): `angon.py wizard` asks the few choices and writes the config draft
notes/angon.config.draft.json. It never writes .claude/angon.config.json: apply-config (run by /angon-init) does.

The question loop takes injected `ask` (one answer line) and `say` (one output line): the TTY check lives only in
cmd_wizard, so tests drive run_wizard directly. On a terminal that can run it, `ui` (CursesUI) asks the choice and
package questions as arrow-key lists (task #0155); without it (or on a curses error) they are numbered text questions.
The picker's state logic (move, toggle, rows) is pure; CursesUI only reads keys and draws."""
import json
import os
import sys
import textwrap
from pathlib import Path

from angon import options, packages
from angon.config.base import CONFIG_REL, DEFAULT_COMMIT_FORMAT, DRAFT_REL, MANIFEST_REL, die
from angon.config.discover import scan_repos
from angon.config.load import DEFAULT_GIT_LEVEL, SCHEMA_VERSION, load_config
from angon.render.context import load_stacks
from angon.render.githooks import hooks_dir, wanted_git_hooks
from angon.tasks.store import task_types
from angon.render.overlay import (available_components, component_meta, load_options, load_packages,
    use_local_overlay)

# options.json `ask: wizard`, in order
WIZARD_KEYS = ("language", "packages", "conventions.git", "conventions.work_mode", "env.access")
HOW = {"question": "How do you want to configure angon?",
       "choices": [{"value": "defaults", "label": "recommended packages and settings, no more questions"},
                   {"value": "here", "label": "4 quick questions"},
                   {"value": "claude", "label": "/angon-init walks every option with an explanation "
                                                "(~10-15 min, uses tokens)"}]}
NOT_ENFORCED_WHY = ("Rules in CLAUDE.md only: nothing enforces them (guards package off). Project default; a repo "
                    "can differ later. Merge is always yours.")
ENV_LOCAL_FRAMEWORKS = {"vite": "Vite", "next": "Next.js"}  # tech tokens of frameworks that keep secrets in .env.local
OWN_FILES = ("CLAUDE.md", ".claude/settings.json")  # render replaces them when they are not its own


def cmd_wizard(args):
    """CLI entry: skip when a config exists (no TTY needed), check the preconditions, then run the questions."""
    project_dir = Path(args.project_dir).resolve()
    exists = (project_dir / CONFIG_REL).exists()
    if exists and not args.reconfigure:
        print("config exists: no questions (change answers: install.sh --reconfigure)")
        return
    if args.reconfigure and not exists and not (project_dir / DRAFT_REL).exists():
        die(f"--reconfigure changes an existing config or draft, and neither {CONFIG_REL} nor {DRAFT_REL} exists: "
            f"run install.sh without it")
    if args.preset is None and not sys.stdin.isatty():
        die("no terminal: use --preset recommended")
    try:
        draft = run_wizard(project_dir, lambda: input("> "), print, args.preset, args.reconfigure,
                           ui=None if args.preset is not None else curses_ui())
    except (EOFError, KeyboardInterrupt):  # Ctrl-D / Ctrl-C at a prompt: the draft is written only at the end
        print(flush=True)  # end the prompt line
        print("angon: aborted, nothing written", file=sys.stderr)
        sys.exit(1)
    if draft is None:
        sys.exit(1)


def run_wizard(project_dir, ask, say, preset=None, reconfigure=False, ui=None):
    """Ask the questions (or take `preset`), write the draft and return it; None when the user declines. `ui`: the
    curses picker for the choice and package questions, None = numbered text questions."""
    use_local_overlay(project_dir)
    data = load_packages()
    opts = load_options(data)
    needs = packages.needs(data, {n: component_meta(n).get("requires", []) for n in available_components()})
    path = project_dir / DRAFT_REL
    existed = path.exists()
    if existed and preset is None and not reconfigure:
        if yes(ask, say, f"{DRAFT_REL} exists: reuse it? [Y/n]"):
            say(f"kept {DRAFT_REL}")
            return json.loads(path.read_text())
    if reconfigure and existed:  # not applied yet (before /angon-init): its answers are the newest
        base = json.loads(path.read_text())
        repos = base.setdefault("repos", [])
        found = []
    elif reconfigure:
        load_config(project_dir)  # the config must be valid before its answers become defaults
        base = json.loads((project_dir / CONFIG_REL).read_text())
        repos = base["repos"]
        found = []
    else:
        base = None
        found = [r for r in scan_repos(project_dir, load_stacks())[0] if not r["empty"]]
        repos = [repo_copy(p) for r in found for p in r.get("parts") or [r]]
        if found:
            say(f"Found {len(found)} repo{'s' * (len(found) > 1)}: " + ", ".join(found_line(r) for r in found))
        else:
            say("No repos yet (greenfield): /angon-init will start with the project interview.")
    old = base or {}
    old_git = (old.get("conventions") or {}).get("git") or common_git(old.get("repos", [])) or \
        options.entry(opts, "conventions.git")["default"]
    answers = {"language": old.get("language", options.entry(opts, "language")["default"]),
               "conventions.git": old_git,
               "conventions.work_mode": (old.get("conventions") or {}).get(
                   "work_mode", options.entry(opts, "conventions.work_mode")["default"]),
               "env.access": (old.get("env") or {}).get("access", options.entry(opts, "env.access")["default"])}
    if preset is not None:
        answers["packages"] = parse_preset(data, needs, preset)
        on = components_on(data, answers["packages"], old)
        say(" · ".join([f"packages {', '.join(answers['packages'])}", f"git {answers['conventions.git']}"]
                       + ([f"env {answers['env.access']}"] if "env" in on else [])
                       + [f"language {answers['language']}"]))
    else:
        answers["language"] = ask_text(ask, say, options.entry(opts, "language"), answers["language"])
        how = "here" if reconfigure else ask_choice(ask, say, HOW, "defaults", ui)
        if how == "claude":
            return finish(path, existed, skeleton(project_dir, repos, answers["language"]), say)
        if how == "defaults":  # the same draft as --preset recommended, with the asked language
            answers["packages"] = parse_preset(data, needs, "recommended")
        else:
            if reconfigure:
                selected = package_names(data, old.get("packages") or options.entry(opts, "packages")["default"])
                marks = {}
            else:
                selected = package_names(data, options.entry(opts, "packages")["default"])
                marks = {p: "detected: " + ", ".join(where) for p, where in detected(found).items()}
                selected |= set(marks)
            chosen = ask_packages(ask, say, options.entry(opts, "packages"), data, needs, selected, marks, ui)
            answers["packages"] = packages_value(data, chosen)
            git_option = options.entry(opts, "conventions.git")
            if not enforced(components_on(data, answers["packages"], old)):
                git_option = {**git_option, "why": NOT_ENFORCED_WHY}
            answers["conventions.git"] = ask_choice(ask, say, git_option, answers["conventions.git"], ui)
            if "tasks" in components_on(data, answers["packages"], old):
                answers["conventions.work_mode"] = ask_choice(ask, say, options.entry(opts, "conventions.work_mode"),
                                                              answers["conventions.work_mode"], ui)
            if "env" in components_on(data, answers["packages"], old):
                answers["env.access"] = ask_choice(ask, say, options.entry(opts, "env.access"), answers["env.access"],
                                                   ui)
                if answers["env.access"] == "local":
                    for line in env_local_warnings(repos):
                        say(line)
    on = components_on(data, answers["packages"], old)
    if reconfigure:
        draft = base
        draft["language"] = answers["language"]
        draft["packages"] = answers["packages"]
        draft.setdefault("conventions", {})["git"] = answers["conventions.git"]
        if "tasks" in on:
            draft["conventions"]["work_mode"] = answers["conventions.work_mode"]
        if "env" in on:
            draft.setdefault("env", {})["access"] = answers["env.access"]
        for r in draft["repos"]:
            if r.get("git") == old_git:
                del r["git"]
    else:
        draft = {"schema_version": SCHEMA_VERSION, "project_name": project_dir.name,
                 "language": answers["language"], "packages": answers["packages"], "components": [],
                 "conventions": {"git": answers["conventions.git"]}}
        if "tasks" in on:
            draft["conventions"]["work_mode"] = answers["conventions.work_mode"]
        if "env" in on:
            draft["env"] = {"access": answers["env.access"]}
        draft["repos"] = repos
    if preset is None:
        for line in summary(project_dir, draft, data, opts, draft["repos"]):
            say(line)
        if not yes(ask, say, "Write this config? [Y/n]"):
            say("nothing written")
            return None
    return finish(path, existed, draft, say)


def enforced(on):
    """True when the git rules are enforced: git hooks and Bash guard (git-guard) plus permission rules."""
    return {"git-guard", "permissions"} <= on


def env_local_warnings(repos):
    """One warning per repo whose framework keeps real local secrets in .env.local (env access `local`)."""
    out = []
    for r in repos:
        name = next((n for t, n in ENV_LOCAL_FRAMEWORKS.items() if t in r.get("tech", [])), None)
        if name:
            out.append(f"warning: {r['name']} uses {name}, whose .env.local usually holds real local secrets: `local` "
                       f"lets the agents read them. Keep {r['name']} at forbidden (repos[].env_access, /angon-init "
                       f"asks) or choose never.")
    return out


def skeleton(project_dir, repos, language=None):
    """The draft before any choice ("configure with Claude"; init-step when nothing exists): /angon-init asks the
    rest."""
    draft = {"schema_version": SCHEMA_VERSION, "project_name": project_dir.name}
    if language is not None:
        draft["language"] = language
    return {**draft, "components": [], "repos": repos}


def finish(path, existed, draft, say):
    write_draft(path, draft)
    say(f"{'replaced' if existed else 'wrote'} {DRAFT_REL}")
    return draft


def yes(ask, say, question):
    say(question)
    return ask().strip().lower() not in ("n", "no")


def common_git(repos):
    """The `git` level every repo shares, or None."""
    levels = {r.get("git") for r in repos}
    return levels.pop() if len(levels) == 1 and None not in levels else None


def components_on(data, names, cfg):
    """The components a `packages` value turns on, plus the config's explicit `components`."""
    return packages.expand(data, names)[0] | set(cfg.get("components", []))


def package_names(data, names):
    """The set of packages a `packages` value names, presets expanded."""
    out = set()
    for n in names:
        out.update(data["presets"][n]["packages"] if n in data["presets"] else [n] if n in data["packages"] else [])
    return out


def detected(repos):
    """{package: where it was detected} from discover entries: databases from DB markers and compose services,
    openspec from a repo with openspec/."""
    out = {}
    for r in repos:
        db = r.get("db") or {}
        hits = [f"{r['name']}/{m}" for m in db.get("markers", [])] + \
               [f"{r['name']} compose: {s}" for s in db.get("compose_services", [])]
        if hits:
            out.setdefault("databases", []).extend(hits)
        if (r.get("spec") or {}).get("framework") == "openspec":
            out.setdefault("openspec", []).append(r["name"])
    return out


def repo_copy(entry):
    """The facts of a discover entry or monorepo part the draft keeps: name, path, tech, stacks, spec (the
    framework name), test_command (a part's guess)."""
    out = {"name": entry["name"], "path": entry["path"], "tech": entry["tech"], "stacks": entry["suggested_stacks"]}
    if entry.get("spec"):
        out["spec"] = entry["spec"]["framework"]
    if entry.get("test_command"):
        out["test_command"] = entry["test_command"]
    return out


def found_line(entry):
    """A found repo for the "Found ..." line: its tech, or its monorepo parts (ADR 0026)."""
    if entry.get("parts"):
        return f"{entry['name']}: {len(entry['parts'])} parts ({', '.join(p['path'] for p in entry['parts'])})"
    return f"{entry['name']} ({', '.join(entry['tech'])})" if entry["tech"] else entry["name"]


def ask_text(ask, say, option, default):
    say("")
    say(f"{option['question']} [{default}]")
    say(f"  {option['why']}")
    return ask().strip() or default


def ask_choice(ask, say, option, default, ui=None):
    """The picker when `ui` is set; else a number or a value, Enter = default, anything else asks again."""
    values = options.values(option)
    head = [option["question"]] + ([f"  {option['why']}"] if option.get("why") else [])
    rows = choice_rows(option, default)
    picked = ui.choice(head, rows, values.index(default)) if ui else None
    if picked is not None:
        say("")
        say(f"{option['question']} {values[picked]}")
        return values[picked]
    say("")
    for line in head:
        say(line)
    for i, row in enumerate(rows, 1):
        say(f"  {i}) {row}")
    while True:
        answer = ask().strip()
        if not answer:
            return default
        if answer in values:
            return answer
        if answer.isdigit() and 1 <= int(answer) <= len(values):
            return values[int(answer) - 1]
        say(f"answer 1-{len(values)} or one of {', '.join(values)}; Enter keeps {default}")


def choice_rows(option, default):
    width = max(len(v) for v in options.values(option))
    return [f"{c['value']:<{width}}  {c['label']}" + ("   (default)" if c["value"] == default else "")
            for c in option["choices"]]


def ask_packages(ask, say, entry, data, needs, selected, marks, ui=None):
    """The package checkboxes: the picker when `ui` is set, else fallback A (numbers toggle, `+name -name`, Enter
    keeps). Returns the selected packages in packages.json order. Removing a package another selected one needs, or
    adding one without what it needs, is refused."""
    head = [entry["question"], f"  {entry['why']}"]
    picked = ui.packages(head, data, needs, selected, marks) if ui else None
    if picked is not None:
        chosen = [p for p in data["packages"] if p in picked]
        say("")
        say(f"{entry['question']} {', '.join(chosen)}")
        return chosen
    say("")
    for line in head:
        say(line)
    selected = set(selected)
    while True:
        say("")
        say("Packages ([x] on; numbers toggle, e.g. \"9,2\"; +name / -name work too; Enter keeps):")
        for i, row in enumerate(package_rows(data, needs, selected, marks), 1):
            say(f"  {i:>2} {row}")
        line = ask()
        if not line.split():
            return [p for p in data["packages"] if p in selected]
        adds, removes, bad = line_changes(data, selected, line)
        if bad:
            say(f"unknown: {' '.join(bad)} (write numbers 1-{len(data['packages'])}, +name or -name; packages: "
                f"{', '.join(data['packages'])})")
            continue
        selected, messages = apply_changes(data, needs, selected, adds, removes)
        for m in messages:
            say(m)


def line_changes(data, selected, line):
    """(adds, removes, bad tokens) of a fallback-A answer: a number toggles that entry, `+name` / `-name` set it."""
    names = list(data["packages"])
    adds, removes, bad = set(), set(), []
    for token in line.replace(",", " ").split():
        if token.isdigit() and 1 <= int(token) <= len(names):
            name = names[int(token) - 1]
            (removes if name in selected else adds).add(name)
        elif token[:1] in "+-" and token[1:] in data["packages"]:
            (adds if token[0] == "+" else removes).add(token[1:])
        else:
            bad.append(token)
    return adds, removes, bad


def apply_changes(data, needs, selected, adds, removes):
    """(new selection, refusal messages): a removal another selected package needs is kept, an addition without
    what it needs is dropped."""
    new = (set(selected) | adds) - removes
    messages = []
    for name in sorted(removes, key=list(data["packages"]).index):
        users = packages.dependents(data, needs, new, name)
        if users:
            messages.append(f"{name} is still needed by: {', '.join(users)} (their components require it). "
                            f"Remove those too, or keep {name}.")
            new.add(name)
    for name, lack in packages.missing(data, needs, new).items():
        if name in adds:
            messages.append(f"{name} needs {', '.join(lack)}: add it too.")
            new.discard(name)
    return new, messages


def toggle(data, needs, selected, name):
    """One package on or off: (new selection, the refusal reason or None; a refusal keeps the selection)."""
    on = name in selected
    new, messages = apply_changes(data, needs, selected, set() if on else {name}, {name} if on else set())
    return new, " ".join(messages) or None


def move(cursor, delta, count):
    """The cursor after an arrow key: it stays inside the list."""
    return min(max(cursor + delta, 0), count - 1)


def package_rows(data, needs, selected, marks):
    """One checkbox row per package; a selected package that others need names them (the reason it cannot go)."""
    width = max(len(n) for n in data["packages"])
    rows = []
    for name, spec in data["packages"].items():
        users = packages.dependents(data, needs, selected, name) if name in selected else []
        notes = ([f"needed by: {', '.join(users)}"] if users else []) + ([marks[name]] if name in marks else [])
        rows.append(f"[{'x' if name in selected else ' '}] {name:<{width}}  {spec['description']}"
                    + "".join(f"   ({n})" for n in notes))
    return rows


def curses_ui():
    """The curses picker when this terminal can run it, else None (fallback A): not on Windows, TERM unset or dumb,
    stdin or stdout not a terminal, no curses module, or a terminal curses does not know."""
    if os.name == "nt" or os.environ.get("TERM", "") in ("", "dumb"):
        return None
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        import curses
    except ImportError:
        return None
    try:
        curses.setupterm()
    except curses.error:
        return None
    return CursesUI()


class CursesUI:
    """Thin curses layer: arrows (or j/k) move, space toggles a package, Enter confirms. Every method returns None
    on a curses error, and the caller asks the text question instead."""
    HINT = "arrows move, space toggles, Enter confirms"

    def choice(self, head, rows, cursor):
        return self._run(head, lambda: rows, cursor, None, "arrows move, Enter confirms")

    def packages(self, head, data, needs, selected, marks):
        state = {"selected": set(selected)}
        names = list(data["packages"])

        def space(i):
            state["selected"], reason = toggle(data, needs, state["selected"], names[i])
            return reason

        done = self._run(head, lambda: package_rows(data, needs, state["selected"], marks), 0, space, self.HINT)
        return None if done is None else state["selected"]

    def _run(self, head, rows_of, cursor, space, hint):
        import curses

        def loop(screen):
            nonlocal cursor
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            message = ""
            while True:
                rows = rows_of()
                draw(screen, head, rows, cursor, message or hint)
                key = screen.getch()
                if key in (curses.KEY_UP, ord("k")):
                    cursor = move(cursor, -1, len(rows))
                elif key in (curses.KEY_DOWN, ord("j")):
                    cursor = move(cursor, 1, len(rows))
                elif key == ord(" ") and space:
                    message = space(cursor) or ""
                elif key in (10, 13, curses.KEY_ENTER):
                    return cursor

        def draw(screen, head, rows, cursor, footer):
            height, width = screen.getmaxyx()
            screen.erase()
            lines = [part for line in head for part in textwrap.wrap(line, width - 1, subsequent_indent="  ")]
            for y, line in enumerate((lines + [""])[:height - 1]):
                screen.addnstr(y, 0, line, width - 1)
            first = len(lines) + 1
            room = max(1, height - first - 2)
            top = max(0, cursor - room + 1)
            for j, row in enumerate(rows[top:top + room]):
                if first + j < height - 1:
                    here = top + j == cursor
                    screen.addnstr(first + j, 0, ("> " if here else "  ") + row, width - 1,
                                   curses.A_REVERSE if here else 0)
            screen.addnstr(height - 1, 0, footer, width - 1)
            screen.refresh()

        try:
            return curses.wrapper(loop)
        except curses.error:
            return None


def packages_value(data, selected):
    """The `packages` to write: a preset when the selection holds all of it (plus the additions), else the explicit
    list; packages.json order either way."""
    ordered = [p for p in data["packages"] if p in selected]
    for name, preset in data["presets"].items():
        if set(preset["packages"]) <= set(selected):
            return [name] + [p for p in ordered if p not in preset["packages"]]
    return ordered


def parse_preset(data, needs, text):
    """The --preset comma list, validated: known names, every needed package listed."""
    names = list(dict.fromkeys(n.strip() for n in text.split(",") if n.strip()))
    if not names:
        die("--preset needs package or preset names, e.g. --preset recommended")
    for n in names:
        if n not in data["packages"] and n not in data["presets"]:
            die(f"--preset: unknown package or preset '{n}' (packages: {', '.join(data['packages'])}; "
                f"presets: {', '.join(data['presets'])})")
    for name, lack in packages.missing(data, needs, package_names(data, names)).items():
        die(f"--preset: {name} needs {', '.join(lack)}: add it to the list")
    return names


def summary(project_dir, draft, data, opts, repos):
    """The effects of the draft, for the confirm question: what render will write, the git hooks in the repos,
    what the agents may do, where to change it later."""
    on = components_on(data, draft["packages"], draft)
    pad = " " * 16
    lines = ["", "Summary",
             f"  project       {draft['project_name']}          language  {draft['language']}",
             f"  packages      {', '.join(draft['packages']) or 'none'}",
             "Will write:     project_dir: CLAUDE.md, .claude/ (hooks, skills, agents, settings), tasks/ notes/ docs/"]
    manifest = project_dir / MANIFEST_REL
    owned = set(json.loads(manifest.read_text()).get("files", [])) if manifest.exists() else set()
    for f in OWN_FILES:
        if (project_dir / f).exists() and f not in owned:
            lines.append(f"{pad}existing {f}: /angon-init asks, then backs it up to notes/angon_backup/ and replaces "
                         f"it (your own rules: CLAUDE.local.md, .claude/settings.local.json)")
    if "git-guard" in on:
        hooks, skipped = [], []
        for r in repos:
            if r.get("workflow", "branches") == "trunk":
                continue
            where, hooks_path = hooks_dir(project_dir / r.get("path", r["name"]))
            if hooks_path:
                skipped.append(r["name"])
            elif where:
                hooks.append(r["name"])
        if hooks:
            fmt = draft.get("conventions", {}).get("commit_format", DEFAULT_COMMIT_FORMAT)
            lines += [f"{pad}{', '.join(hooks)}: git hooks {', '.join(wanted_git_hooks(draft, on))} (existing ones "
                      f"chained);", f"{pad}they also check your own commits on task branches ({task_types(draft)[0]}/0001-...): "
                      f"subject \"{fmt}\"; bypass: --no-verify"]
        if skipped:
            lines.append(f"{pad}{', '.join(skipped)}: core.hooksPath set: git hooks not installed")
    labels = {e["key"]: {c["value"]: c["label"] for c in e["choices"]} for e in opts["options"]
              if isinstance(e.get("choices"), list)}
    git = draft.get("conventions", {}).get("git", DEFAULT_GIT_LEVEL)
    may = [labels["conventions.git"][git], "never merge"]
    if "env" in on and "env" in draft:
        may.append(f".env: {labels['env.access'][draft['env']['access']]}")
    kept = [r["name"] for r in repos if r.get("git", git) != git]
    lines.append(f"Agents may:     {'; '.join(may)}" + (f" (own level: {', '.join(kept)})" if kept else "")
                 + ("" if enforced(on) else " (CLAUDE.md rules only: nothing enforces them)"))
    facts = "" if all(r.get("description") and r.get("test_command") for r in repos) else \
        " (descriptions and test commands: /angon-init)"
    lines.append(f"Repos:          {', '.join(r['name'] for r in repos)}{facts}"
                 if repos else "Repos:          none yet (/angon-init starts with the project interview)")
    lines.append("Change later:   ./angon_tooling/install.sh --reconfigure      Undo: README \"Uninstall\"")
    return lines


def write_draft(path, draft):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(draft, indent=2, ensure_ascii=False) + "\n")
