"""Contract registry (ADR 0013 section 1): the optional config key `contracts`, its validation, the derived
provides/consumes graph and the pairing rule of `next` (section 3). Pure: no files, no git, no angon.tasks."""
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
TYPES = ("openapi", "file")
KEYS = ("type", "provider", "source", "generate", "consumers")
CONSUMER_KEYS = ("repo", "copy", "codegen")


class ContractError(Exception):
    """Raised with all findings, one per line."""


@dataclass(frozen=True)
class Consumer:
    repo: str  # repo name (aliases resolved)
    copy: str | None = None
    codegen: str | None = None


@dataclass(frozen=True)
class Contract:
    id: str
    type: str
    provider: str  # repo name (aliases resolved)
    source: str | None = None
    generate: str | None = None
    consumers: tuple = ()  # Consumer, config order


def _names(cfg):
    """{name or alias: name} of the configured repos."""
    out = {}
    for r in cfg.get("repos", []):
        out[r["name"]] = r["name"]
        if r.get("alias"):
            out[r["alias"]] = r["name"]
    return out


def _path_findings(where, key, value):
    if value is None:
        return [f"{where}: {key} is required"]
    path = PurePosixPath(value) if isinstance(value, str) and value else None
    if path is None or path.is_absolute() or ".." in path.parts:
        return [f"{where}: {key} must be a relative path without '..'"]
    return []


def _command_findings(where, key, value):
    return [] if value is None or isinstance(value, str) else [f"{where}: {key} must be a command string"]


def validate(cfg: dict) -> list:
    """Every finding of cfg["contracts"] (empty list = valid, also when the key is absent)."""
    raw = cfg.get("contracts", {})
    if not isinstance(raw, dict):
        return ['contracts must be a map {"<id>": {...}}']
    names, out = _names(cfg), []
    for cid, entry in raw.items():
        if not ID_RE.match(cid):
            out.append(f"contract id {cid!r} must match {ID_RE.pattern[1:-1]}")
        if not isinstance(entry, dict):
            out.append(f"{cid}: must be an object")
            continue
        out += [f"{cid}: unknown key '{k}'" for k in entry if k not in KEYS]
        kind = entry.get("type")
        if kind == "narrative":
            out.append(f"{cid}: type 'narrative' was removed (ADR 0014): delete the entry (draft -> apply-config -> "
                       "render) and describe the boundary in docs/project-map.md")
            continue
        if kind not in TYPES:
            out.append(f"{cid}: type must be one of {', '.join(TYPES)}")
        provider = names.get(entry.get("provider"))
        if provider is None:
            out.append(f"{cid}: unknown repo {entry.get('provider')!r}")
        out += _path_findings(cid, "source", entry.get("source"))
        if kind == "openapi" and isinstance(entry.get("source"), str) and not entry["source"].endswith(".json"):
            out.append(f"{cid}: an openapi source must be a .json file")
        out += _command_findings(cid, "generate", entry.get("generate"))
        consumers = entry.get("consumers", [])
        if not isinstance(consumers, list) or not all(isinstance(c, dict) for c in consumers):
            out.append(f"{cid}: consumers must be a list of {{repo, copy, codegen}} objects")
            continue
        seen = set()
        for c in consumers:
            repo = names.get(c.get("repo"))
            where = f"{cid}: consumer '{repo or c.get('repo')}'"
            out += [f"{where}: unknown key '{k}'" for k in c if k not in CONSUMER_KEYS]
            if repo is None:
                out.append(f"{cid}: unknown repo {c.get('repo')!r}")
            elif repo == provider:
                out.append(f"{cid}: provider '{repo}' is listed as its own consumer")
            elif repo in seen:
                out.append(f"{cid}: consumer '{repo}' is listed twice")
            seen.add(repo)
            out += _path_findings(where, "copy", c.get("copy"))
            if kind == "openapi" and isinstance(c.get("copy"), str) and not c["copy"].endswith(".json"):
                out.append(f"{where}: an openapi copy must be a .json file")
            out += _command_findings(where, "codegen", c.get("codegen"))
    return out


def load(cfg: dict) -> dict:
    """{id: Contract} from cfg["contracts"], repo names and aliases stored as names; ContractError with all
    findings when invalid; {} without the key."""
    findings = validate(cfg)
    if findings:
        raise ContractError("\n".join(findings))
    names = _names(cfg)
    return {cid: Contract(cid, e["type"], names[e["provider"]], e.get("source"), e.get("generate"),
                          tuple(Consumer(names[c["repo"]], c.get("copy"), c.get("codegen"))
                                for c in e.get("consumers", [])))
            for cid, e in cfg.get("contracts", {}).items()}


def graph(contracts: dict) -> dict:
    """{repo: {"provides": [ids], "consumes": [ids]}} for every repo in the registry, ids sorted."""
    out = {}
    for c in sorted(contracts.values(), key=lambda c: c.id):
        out.setdefault(c.provider, {"provides": [], "consumes": []})["provides"].append(c.id)
        for con in c.consumers:
            out.setdefault(con.repo, {"provides": [], "consumes": []})["consumes"].append(c.id)
    return dict(sorted(out.items()))


def conflicts(cfg: dict, meta_a: dict, meta_b: dict, metas: dict) -> list:
    """Sorted ids of the contracts on which tasks A and B may not run together: one touches the
    provider, the other a consumer, and they do not share a `contract_ref` that is "base" or a done task whose
    `contract.<id>` holds a hash (metas: {task id: meta}). A missing ref counts as "base" (close verifies it),
    except for the contract task of that contract (ADR 0016)."""
    def ref(meta, cid):
        return (meta.get("contract_ref") or {}).get(cid, None if cid in (meta.get("contract") or {}) else "base")

    a, b = set(meta_a.get("repos", [])), set(meta_b.get("repos", []))
    out = []
    for cid, c in sorted(load(cfg).items()):
        consumers = {con.repo for con in c.consumers}
        if not ((c.provider in a and consumers & b) or (c.provider in b and consumers & a)):
            continue
        ref_a = ref(meta_a, cid)
        if ref_a is not None and ref_a == ref(meta_b, cid):
            frozen = metas.get(ref_a, {})
            if ref_a == "base" or (frozen.get("status") == "done" and (frozen.get("contract") or {}).get(cid)):
                continue
        out.append(cid)
    return out
