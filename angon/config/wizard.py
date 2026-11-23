"""The install wizard (ADR 0023): `angon.py wizard` asks the few choices and writes the config draft
notes/angon.config.draft.json. It never writes .claude/angon.config.json: apply-config (run by /angon-init) does.

The question loop takes injected `ask` (one answer line) and `say` (one output line): the TTY check lives only in
cmd_wizard, so tests drive run_wizard directly."""
import json
import sys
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

WIZARD_KEYS = ("language", "packages", "conventions.git", "env.access")  # options.json `ask: wizard`, in order
HOW = {"question": "How do you want to configure angon?",
       "choices": [{"value": "here", "label": "3 quick questions"},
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
        draft = run_wizard(project_dir, lambda: input("> "), print, args.preset, args.reconfigure)
    except (EOFError, KeyboardInterrupt):  # Ctrl-D / Ctrl-C at a prompt: the draft is written only at the end
        print(flush=True)  # end the prompt line
        print("angon: aborted, nothing written", file=sys.stderr)
        sys.exit(1)
    if draft is None:
        sys.exit(1)


def run_wizard(project_dir, ask, say, preset=None, reconfigure=False):
    """Ask the questions (or take `preset`), write the draft and return it; None when the user declines."""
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
        repos = [repo_copy(r) for r in found]
        if repos:
            say(f"Found {len(repos)} repo{'s' * (len(repos) > 1)}: " + ", ".join(
                f"{r['name']} ({', '.join(r['tech'])})" if r["tech"] else r["name"] for r in repos))
        else:
            say("No repos yet (greenfield): /angon-init will start with the project interview.")
    old = base or {}
    old_git = (old.get("conventions") or {}).get("git") or common_git(old.get("repos", [])) or \
        options.entry(opts, "conventions.git")["default"]
    answers = {"language": old.get("language", options.entry(opts, "language")["default"]),
               "conventions.git": old_git,
               "env.access": (old.get("env") or {}).get("access", options.entry(opts, "env.access")["default"])}
    if preset is not None:
        answers["packages"] = parse_preset(data, needs, preset)
        on = components_on(data, answers["packages"], old)
        say(" · ".join([f"packages {', '.join(answers['packages'])}", f"git {answers['conventions.git']}"]
                       + ([f"env {answers['env.access']}"] if "env" in on else [])
                       + [f"language {answers['language']}"]))
    else:
        answers["language"] = ask_text(ask, say, options.entry(opts, "language"), answers["language"])
        if not reconfigure and ask_choice(ask, say, HOW, "here") == "claude":
            return finish(path, existed, skeleton(project_dir, repos, answers["language"]), say)
        if reconfigure:
            selected = package_names(data, old.get("packages") or options.entry(opts, "packages")["default"])
            marks = {}
        else:
            selected = package_names(data, options.entry(opts, "packages")["default"])
            marks = {p: "detected: " + ", ".join(where) for p, where in detected(found).items()}
            selected |= set(marks)
        entry = options.entry(opts, "packages")
        say("")
        say(entry["question"])
        say(f"  {entry['why']}")
        chosen = ask_packages(ask, say, data, needs, selected, marks)
        answers["packages"] = packages_value(data, chosen)
        git_option = options.entry(opts, "conventions.git")
        if not enforced(components_on(data, answers["packages"], old)):
            git_option = {**git_option, "why": NOT_ENFORCED_WHY}
        answers["conventions.git"] = ask_choice(ask, say, git_option, answers["conventions.git"])
        if "env" in components_on(data, answers["packages"], old):
            answers["env.access"] = ask_choice(ask, say, options.entry(opts, "env.access"), answers["env.access"])
            if answers["env.access"] == "local":
                for line in env_local_warnings(repos):
                    say(line)
    on = components_on(data, answers["packages"], old)
    if reconfigure:
        draft = base
        draft["language"] = answers["language"]
        draft["packages"] = answers["packages"]
        draft.setdefault("conventions", {})["git"] = answers["conventions.git"]
        if "env" in on:
            draft.setdefault("env", {})["access"] = answers["env.access"]
        for r in draft["repos"]:
            if r.get("git") == old_git:
                del r["git"]
    else:
        draft = {"schema_version": SCHEMA_VERSION, "project_name": project_dir.name,
                 "language": answers["language"], "packages": answers["packages"], "components": [],
                 "conventions": {"git": answers["conventions.git"]}}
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
    """The facts of a discover entry the draft keeps: name, path, tech, stacks, spec (the framework name)."""
    out = {"name": entry["name"], "path": entry["path"], "tech": entry["tech"], "stacks": entry["suggested_stacks"]}
    if entry.get("spec"):
        out["spec"] = entry["spec"]["framework"]
    return out


def ask_text(ask, say, option, default):
    say("")
    say(f"{option['question']} [{default}]")
    say(f"  {option['why']}")
    return ask().strip() or default


def ask_choice(ask, say, option, default):
    """A number or a value; Enter = default; anything else asks again."""
    values = options.values(option)
    say("")
    say(option["question"])
    if option.get("why"):
        say(f"  {option['why']}")
    width = max(len(v) for v in values)
    for i, c in enumerate(option["choices"], 1):
        say(f"  {i}) {c['value']:<{width}}  {c['label']}" + ("   (default)" if c["value"] == default else ""))
    while True:
        answer = ask().strip()
        if not answer:
            return default
        if answer in values:
            return answer
        if answer.isdigit() and 1 <= int(answer) <= len(values):
            return values[int(answer) - 1]
        say(f"answer 1-{len(values)} or one of {', '.join(values)}; Enter keeps {default}")


def ask_packages(ask, say, data, needs, selected, marks):
    """The `+name -name` loop over the package list; returns the selected packages in packages.json order.
    Removing a package another selected one needs, or adding one without what it needs, is refused."""
    selected = set(selected)
    width = max(len(n) for n in data["packages"])
    while True:
        say("")
        say("Packages ([x] on; + / - to change, e.g. \"+statusline -services\"; Enter keeps):")
        for name, spec in data["packages"].items():
            mark = f"   ({marks[name]})" if name in marks else ""
            say(f"  [{'x' if name in selected else ' '}] {name:<{width}}  {spec['description']}{mark}")
        line = ask().split()
        if not line:
            return [p for p in data["packages"] if p in selected]
        bad = [t for t in line if t[:1] not in "+-" or t[1:] not in data["packages"]]
        if bad:
            say(f"unknown: {' '.join(bad)} (write +name or -name; packages: {', '.join(data['packages'])})")
            continue
        adds = {t[1:] for t in line if t[0] == "+"}
        removes = {t[1:] for t in line if t[0] == "-"}
        new = (selected | adds) - removes
        for name in sorted(removes, key=list(data["packages"]).index):
            users = packages.dependents(data, needs, new, name)
            if users:
                say(f"{name} is still needed by: {', '.join(users)} (their components require it). "
                    f"Remove those too, or keep {name}.")
                new.add(name)
        for name, lack in packages.missing(data, needs, new).items():
            if name in adds:
                say(f"{name} needs {', '.join(lack)}: add it too.")
                new.discard(name)
        selected = new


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
