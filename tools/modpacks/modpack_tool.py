"""Modpack manifest parser, validator, and modular_bandastation.dme generator."""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
import difflib
import heapq
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

SPECIAL_DIRS = frozenset({"_platform", "_core"})
PLATFORM_TICKED_EXEMPTIONS = frozenset({"unit_tests/undefs.dm"})

ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
DEP_PATH_RE = re.compile(r"^/datum/modpack/([a-z][a-z0-9_]*)$")
CAN_DISABLE_RE = re.compile(r"^[ \t]+can_disable[ \t]*=[ \t]*(.+?)[ \t]*$", re.MULTILINE)
DEPS_ASSIGN_RE = re.compile(r"^[ \t]+dependencies[ \t]*=", re.MULTILINE)
DEPS_LIST_RE = re.compile(r"^[ \t]*list[ \t]*\((.*?)\)[ \t]*(?:\n|$)", re.DOTALL)
INCLUDE_RE = re.compile(r'^[ \t]*#include[ \t]+"([^"]+)"')
IF_START_RE = re.compile(r"^[ \t]*#if(?:def|ndef)?\b")
ELIF_ELSE_RE = re.compile(r"^[ \t]*#(?:elif|else)\b")
ENDIF_RE = re.compile(r"^[ \t]*#endif\b")
DISABLE_FLAG_RE = re.compile(r"\bDISABLE_MODPACK_([A-Z][A-Z0-9_]*)\b")
STRICT_IFNDEF_RE = re.compile(r"^[ \t]*#ifndef[ \t]+DISABLE_MODPACK_([A-Z][A-Z0-9_]*)[ \t]*$")
UNIT_TEST_GUARD_RE = re.compile(
    r"^[ \t]*#if[ \t]+(?:defined\([ \t]*UNIT_TESTS[ \t]*\)[ \t]*\|\|[ \t]*defined\([ \t]*SPACEMAN_DMM[ \t]*\)"
    r"|defined\([ \t]*SPACEMAN_DMM[ \t]*\)[ \t]*\|\|[ \t]*defined\([ \t]*UNIT_TESTS[ \t]*\))[ \t]*$"
)


class ModpackError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("\n".join(errors))


@dataclass(frozen=True)
class Modpack:
    id: str
    can_disable: bool = False
    dependencies: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModpackGraph:
    modpacks: dict[str, Modpack]
    order: tuple[str, ...]


def strip_dm_comments(text: str) -> str:
    """Remove // and nested /* /* */ */ DM comments, preserving newlines and strings."""
    out: list[str] = []
    i, n, depth, in_str = 0, len(text), 0, False
    while i < n:
        pair = text[i : i + 2]
        if depth:
            if pair in ("/*", "*/"):
                depth, i = depth + (1 if pair == "/*" else -1), i + 2
            else:
                if text[i] == "\n":
                    out.append("\n")
                i += 1
        elif in_str:
            step = 2 if text[i] == "\\" and i + 1 < n else 1
            if step == 1:
                in_str = text[i] != '"'
            out.append(text[i : i + step])
            i += step
        elif pair == "//":
            nl = text.find("\n", i + 2)
            i = n if nl == -1 else nl
        elif pair == "/*":
            depth, i = 1, i + 2
        else:
            in_str = text[i] == '"'
            out.append(text[i])
            i += 1
    return "".join(out)


def parse_manifest(mod_id: str, dm_path: Path) -> tuple[Modpack | None, list[str]]:
    """Read /datum/modpack/<id> block from _<id>.dm for can_disable and dependencies."""
    errors: list[str] = []
    lines = strip_dm_comments(dm_path.read_text(encoding="utf-8").replace("\r\n", "\n")).split("\n")
    header = f"/datum/modpack/{mod_id}"
    matches = [idx for idx, line in enumerate(lines) if line.rstrip() == header]
    if len(matches) != 1:
        return None, [f"{dm_path}: expected exactly one '{header}' declaration, found {len(matches)}"]

    block_lines: list[str] = []
    for line in lines[matches[0] + 1 :]:
        if line.strip() and line[0] not in (" ", "\t"):
            break
        block_lines.append(line)
    block = "\n".join(block_lines)

    can_disable = False
    if m := CAN_DISABLE_RE.search(block):
        if m.group(1) in ("TRUE", "FALSE"):
            can_disable = m.group(1) == "TRUE"
        else:
            errors.append(f"{dm_path}: invalid can_disable value '{m.group(1)}' (expected TRUE or FALSE)")

    deps: list[str] = []
    if dep_assign := DEPS_ASSIGN_RE.search(block):
        if m := DEPS_LIST_RE.match(block[dep_assign.end() :]):
            for item in (s.strip() for s in m.group(1).split(",") if s.strip()):
                if dep_m := DEP_PATH_RE.match(item):
                    deps.append(dep_m.group(1))
                else:
                    errors.append(f"{dm_path}: invalid dependency '{item}' (expected /datum/modpack/<id>)")
        else:
            errors.append(f"{dm_path}: dependencies must be a list(...) literal")

    return (None, errors) if errors else (Modpack(mod_id, can_disable, tuple(dict.fromkeys(deps))), [])


def _parse_dme_includes(dme_path: Path) -> tuple[list[tuple[str, bool]], list[str]]:
    """Return (normalized_rel_path, inside_unit_test_guard) list and path errors."""
    errors: list[str] = []
    includes: list[tuple[str, bool]] = []
    guard_stack: list[bool] = []
    cleaned = strip_dm_comments(dme_path.read_text(encoding="utf-8").replace("\r\n", "\n"))
    for lineno, line in enumerate(cleaned.split("\n"), start=1):
        if UNIT_TEST_GUARD_RE.match(line):
            guard_stack.append(True)
        elif IF_START_RE.match(line):
            guard_stack.append(False)
        elif ELIF_ELSE_RE.match(line) and guard_stack:
            guard_stack[-1] = False
        elif ENDIF_RE.match(line) and guard_stack:
            guard_stack.pop()
        elif inc_m := INCLUDE_RE.match(line):
            raw = inc_m.group(1)
            norm = raw.replace("\\", "/")
            if norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
                errors.append(f"{dme_path}:{lineno}: absolute #include path is forbidden: '{raw}'")
            elif ".." in PurePosixPath(norm).parts:
                errors.append(f"{dme_path}:{lineno}: parent traversal '..' in #include is forbidden: '{raw}'")
            else:
                includes.append((PurePosixPath(norm).as_posix(), any(guard_stack)))
    return includes, errors


def load_graph(root: Path) -> ModpackGraph:
    """Discover modpacks, check dependency rules, and topologically sort."""
    base = root / "modular_bandastation"
    if not base.is_dir():
        raise ModpackError([f"Directory not found: {base}"])

    errors: list[str] = []
    modpacks: dict[str, Modpack] = {}
    for entry in sorted(base.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.name in SPECIAL_DIRS:
            continue
        if not any(entry.rglob("*.dm")) and not any(entry.rglob("*.dme")):
            continue
        mod_id = entry.name
        if not ID_RE.match(mod_id):
            errors.append(f"{entry}: invalid modpack directory name '{mod_id}'")
            continue
        dm_path, dme_path = entry / f"_{mod_id}.dm", entry / f"_{mod_id}.dme"
        if not dm_path.is_file() or not dme_path.is_file():
            if not dm_path.is_file():
                errors.append(f"{entry}: missing manifest '{dm_path.name}'")
            if not dme_path.is_file():
                errors.append(f"{entry}: missing include file '{dme_path.name}'")
            continue
        mp, mp_errors = parse_manifest(mod_id, dm_path)
        errors.extend(mp_errors)
        if mp is not None:
            modpacks[mod_id] = mp

    in_degree = {mid: 0 for mid in modpacks}
    dependents: dict[str, list[str]] = {mid: [] for mid in modpacks}
    for mid, mp in modpacks.items():
        for dep in mp.dependencies:
            if dep not in modpacks:
                errors.append(f"Modpack '{mid}' depends on unknown modpack '{dep}'")
                continue
            if not mp.can_disable and modpacks[dep].can_disable:
                errors.append(f"Modpack '{mid}' cannot be disabled, but depends on disableable modpack '{dep}'")
            in_degree[mid] += 1
            dependents[dep].append(mid)

    heap = [mid for mid, deg in in_degree.items() if deg == 0]
    heapq.heapify(heap)
    order: list[str] = []
    while heap:
        mid = heapq.heappop(heap)
        order.append(mid)
        for dep_of in dependents[mid]:
            in_degree[dep_of] -= 1
            if in_degree[dep_of] == 0:
                heapq.heappush(heap, dep_of)

    if len(order) < len(modpacks):
        errors.append(f"Dependency cycle detected involving modpacks: {', '.join(sorted(set(modpacks) - set(order)))}")
    if errors:
        raise ModpackError(errors)
    return ModpackGraph(modpacks=modpacks, order=tuple(order))


def disable_closure(graph: ModpackGraph, modpack_id: str) -> set[str]:
    """Return modpack_id and all modpacks that transitively depend on it."""
    if modpack_id not in graph.modpacks:
        raise KeyError(f"Unknown modpack: {modpack_id}")
    dependents: dict[str, list[str]] = {mid: [] for mid in graph.modpacks}
    for mid, mp in graph.modpacks.items():
        for dep in mp.dependencies:
            dependents[dep].append(mid)
    closed, queue = {modpack_id}, deque([modpack_id])
    while queue:
        for nxt in dependents[queue.popleft()]:
            if nxt not in closed:
                closed.add(nxt)
                queue.append(nxt)
    return closed


def render_dme(graph: ModpackGraph) -> str:
    """Render deterministic contents of modular_bandastation/modular_bandastation.dme."""
    lines = [
        "// THIS FILE IS AUTO-GENERATED BY tools/modpacks/modpack_tool.py",
        "// DO NOT EDIT BY HAND. Run: python3 -m tools.modpacks.modpack_tool generate",
        "", "// --- PLATFORM --- //", '#include "_platform/_platform.dme"',
        "", "// --- CORE --- //", '#include "_core/_core.dme"',
        "", "// --- MODPACKS --- //",
    ]
    for mod_id in graph.order:
        mp = graph.modpacks[mod_id]
        inc = f'#include "{mod_id}/_{mod_id}.dme"'
        if not mp.can_disable:
            lines.append(inc)
            continue
        lines.append(f"#ifndef DISABLE_MODPACK_{mod_id.upper()}")
        for dep in sorted(mp.dependencies):
            if graph.modpacks[dep].can_disable:
                lines.extend([
                    f"#ifdef DISABLE_MODPACK_{dep.upper()}",
                    f'#error "Cannot disable {dep} while {mod_id} is enabled"',
                    "#endif",
                ])
        lines.extend([inc, "#endif"])
    lines.extend(["", "// --- PLATFORM CLEANUP --- //", '#include "_platform/unit_tests/undefs.dm"', ""])
    return "\n".join(lines)


def validate_repo(root: Path) -> list[str]:
    """Validate modpack graph, .dme includes, unit test guards, and ticked files."""
    base = root / "modular_bandastation"
    try:
        graph = load_graph(root)
    except ModpackError as exc:
        return exc.errors

    errors: list[str] = []
    folders = [
        (base / "_platform", True, PLATFORM_TICKED_EXEMPTIONS),
        (base / "_core", True, frozenset()),
        *((base / mid, graph.modpacks[mid].can_disable, frozenset()) for mid in graph.order),
    ]
    for folder, enforce_ticked, exemptions in folders:
        if not folder.is_dir():
            errors.append(f"Missing required directory: {folder}")
            continue
        included: dict[str, list[bool]] = {}
        for dme_path in sorted(folder.rglob("*.dme")):
            includes, dme_errors = _parse_dme_includes(dme_path)
            errors.extend(dme_errors)
            for rel_inc, guarded in includes:
                rel_to_folder = (dme_path.parent / rel_inc).relative_to(folder).as_posix()
                included.setdefault(rel_to_folder, []).append(guarded)
        for dm_file in sorted(folder.rglob("*.dm")):
            rel = dm_file.relative_to(folder).as_posix()
            if "tests" in PurePosixPath(rel).parts[:-1]:
                guards = included.get(rel)
                if not guards:
                    errors.append(f"{dm_file}: test file is not included in {folder.name} .dme")
                elif not all(guards):
                    errors.append(f"{dm_file}: test file must be included inside #if defined(UNIT_TESTS) || defined(SPACEMAN_DMM)")
            elif enforce_ticked and rel not in exemptions and rel not in included:
                errors.append(f"{dm_file}: unticked file in {folder.name} (not included in .dme)")
    return errors


def _iter_logical_lines(text: str):
    lines = text.split("\n")
    i, n = 0, len(lines)
    while i < n:
        start = i + 1
        parts = [lines[i]]
        while parts[-1].rstrip(" \t").endswith("\\") and i + 1 < n:
            parts[-1] = parts[-1].rstrip(" \t")[:-1]
            i += 1
            parts.append(lines[i])
        yield start, "".join(parts)
        i += 1


def _code_flag_candidates(root: Path) -> list[Path]:
    code_dir = root / "code"
    if not code_dir.is_dir():
        return []
    if (root / ".git").exists():
        proc = subprocess.run(
            ["git", "grep", "-l", "-I", "--untracked", "--fixed-strings", "DISABLE_MODPACK_", "--", "code/"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0:
            return sorted(root / rel for rel in proc.stdout.splitlines() if rel and Path(rel).suffix in (".dm", ".dme"))
        if proc.returncode == 1:
            return []
    candidates: list[Path] = []
    for pattern in ("*.dm", "*.dme"):
        for path in sorted(code_dir.rglob(pattern)):
            if "DISABLE_MODPACK_" in path.read_text(encoding="utf-8", errors="replace"):
                candidates.append(path)
    return candidates


def check_code_flags(root: Path) -> list[str]:
    """Validate DISABLE_MODPACK_* usage in tgstation.dme and code/."""
    try:
        graph = load_graph(root)
    except ModpackError as exc:
        return exc.errors

    errors: list[str] = []
    tg_dme = root / "tgstation.dme"
    if tg_dme.is_file():
        cleaned = strip_dm_comments(tg_dme.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n"))
        for lineno, line in _iter_logical_lines(cleaned):
            if "DISABLE_MODPACK_" in line:
                errors.append(f"{tg_dme}:{lineno}: DISABLE_MODPACK_* is forbidden in tgstation.dme")

    for path in _code_flag_candidates(root):
        cleaned = strip_dm_comments(path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n"))
        stack: list[tuple[str | None, int]] = []
        for lineno, line in _iter_logical_lines(cleaned):
            if "DISABLE_MODPACK_" in line:
                if m := STRICT_IFNDEF_RE.match(line):
                    mod_id = m.group(1).lower()
                    if any(mid is not None for mid, _ in stack):
                        errors.append(f"{path}:{lineno}: nested DISABLE_MODPACK_* block is forbidden")
                    if mod_id not in graph.modpacks:
                        errors.append(f"{path}:{lineno}: unknown modpack '{mod_id}' in DISABLE_MODPACK_{m.group(1)}")
                    elif not graph.modpacks[mod_id].can_disable:
                        errors.append(f"{path}:{lineno}: modpack '{mod_id}' has can_disable = FALSE")
                    stack.append((mod_id, lineno))
                else:
                    errors.append(f"{path}:{lineno}: only strict '#ifndef DISABLE_MODPACK_<ID>' is allowed in code/")
                    if IF_START_RE.match(line):
                        stack.append((None, lineno))
                    elif ELIF_ELSE_RE.match(line) and stack and stack[-1][0] is not None:
                        errors.append(f"{path}:{lineno}: #else/#elif is forbidden in DISABLE_MODPACK_{stack[-1][0].upper()} block")
                    elif ENDIF_RE.match(line) and stack:
                        stack.pop()
            elif IF_START_RE.match(line):
                stack.append((None, lineno))
            elif ELIF_ELSE_RE.match(line):
                if stack and stack[-1][0] is not None:
                    errors.append(f"{path}:{lineno}: #else/#elif is forbidden in DISABLE_MODPACK_{stack[-1][0].upper()} block")
            elif ENDIF_RE.match(line) and stack:
                stack.pop()
        for mid, start_line in stack:
            if mid is not None:
                errors.append(f"{path}:{start_line}: unclosed #ifndef DISABLE_MODPACK_{mid.upper()} block")
    return errors


def detect_disable_targets(root: Path, base: str, head: str) -> dict[str, object]:
    """Detect affected can_disable modpacks between git refs base and head."""
    graph = load_graph(root)
    mb = subprocess.run(["git", "merge-base", base, head], cwd=root, capture_output=True, text=True)
    diff_range = [f"{base}...{head}"] if mb.returncode == 0 else [base, head]

    def _git_diff(opts: list[str], pathspec: str) -> str:
        proc = subprocess.run(
            ["git", "diff", *opts, *diff_range, "--", pathspec],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise ModpackError([f"git diff failed: {proc.stderr.strip()}"])
        return proc.stdout

    affected: set[str] = set()
    for rel in _git_diff(["-z", "--name-only"], "modular_bandastation/").split("\0"):
        parts = PurePosixPath(rel).parts
        if len(parts) >= 2 and parts[0] == "modular_bandastation":
            mid = parts[1]
            if mid in graph.modpacks and graph.modpacks[mid].can_disable:
                affected.add(mid)

    for line in _git_diff(["-U0"], "code/").splitlines():
        if not line.startswith(("+", "-")) or line.startswith(("+++", "---")):
            continue
        cleaned = strip_dm_comments(line[1:])
        for raw_id in DISABLE_FLAG_RE.findall(cleaned):
            mid = raw_id.lower()
            if mid in graph.modpacks and graph.modpacks[mid].can_disable:
                affected.add(mid)

    targets = []
    for mid in sorted(affected):
        closure = sorted(disable_closure(graph, mid))
        flags = " ".join(f"-DDISABLE_MODPACK_{m.upper()}" for m in closure)
        targets.append({"modpack": mid, "disabled_modpacks": closure, "flags": flags})
    return {"has_targets": bool(targets), "targets": targets}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Modpack manifest validator and DME generator.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("generate", "validate", "check-flags", "detect-disable"):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, default=Path.cwd())
        if name == "generate":
            p.add_argument("--check", action="store_true")
        elif name == "detect-disable":
            p.add_argument("--base", required=True)
            p.add_argument("--head", required=True)
            p.add_argument("--github-output", type=Path, default=None)
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()

    if args.command == "generate":
        try:
            expected = render_dme(load_graph(root))
        except ModpackError as exc:
            print("\n".join(exc.errors), file=sys.stderr)
            return 1
        dme_path = root / "modular_bandastation" / "modular_bandastation.dme"
        if args.check:
            actual = dme_path.read_bytes() if dme_path.is_file() else b""
            if actual != expected.encode("utf-8"):
                sys.stderr.writelines(difflib.unified_diff(
                    actual.decode("utf-8", errors="replace").splitlines(keepends=True),
                    expected.splitlines(keepends=True),
                    fromfile=str(dme_path), tofile=f"{dme_path} (generated)",
                ))
                return 1
            return 0
        with dme_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(expected)
        return 0

    if args.command == "check-flags":
        if errors := check_code_flags(root):
            print("\n".join(errors), file=sys.stderr)
            return 1
        return 0

    if args.command == "detect-disable":
        try:
            result = detect_disable_targets(root, args.base, args.head)
        except ModpackError as exc:
            print("\n".join(exc.errors), file=sys.stderr)
            return 1
        print(json.dumps(result))
        if args.github_output is not None:
            matrix = json.dumps({"include": result["targets"]}, separators=(",", ":"))
            with args.github_output.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(f"has_targets={'true' if result['has_targets'] else 'false'}\n")
                fh.write(f"matrix={matrix}\n")
        return 0

    if errors := validate_repo(root):
        print("\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
