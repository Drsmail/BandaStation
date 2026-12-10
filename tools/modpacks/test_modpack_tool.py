"""Unit tests for tools.modpacks.modpack_tool."""

from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.modpacks import modpack_tool as mt

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def _init_base(root: Path) -> None:
    base = root / "modular_bandastation"
    _write(base / "_platform" / "_platform.dme", '#include "mod.dm"\n')
    _write(base / "_platform" / "mod.dm", "")
    _write(base / "_platform" / "unit_tests" / "undefs.dm", "")
    _write(base / "_core" / "_core.dme", "")


def _add_modpack(
    root: Path,
    mod_id: str,
    *,
    dm: str | None = None,
    dme: str | None = None,
    extra_files: dict[str, str] | None = None,
) -> None:
    folder = root / "modular_bandastation" / mod_id
    _write(folder / f"_{mod_id}.dm", dm if dm is not None else f"/datum/modpack/{mod_id}\n")
    _write(folder / f"_{mod_id}.dme", dme if dme is not None else f'#include "_{mod_id}.dm"\n')
    for rel, body in (extra_files or {}).items():
        _write(folder / rel, body)


class ModpackToolTests(unittest.TestCase):
    def test_diamond_toposort_render_check_and_disable_closure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "base", dm="/datum/modpack/base\n\tcan_disable = TRUE\n")
            _add_modpack(
                root,
                "left",
                dm="/datum/modpack/left\n\tcan_disable = TRUE\n\tdependencies = list(/datum/modpack/base)\n",
            )
            _add_modpack(
                root,
                "right",
                dm="/datum/modpack/right\n\tcan_disable = TRUE\n\tdependencies = list(/datum/modpack/base)\n",
            )
            _add_modpack(
                root,
                "top",
                dm=(
                    "/datum/modpack/top\n"
                    "\tcan_disable = TRUE\n"
                    "\tdependencies = list(\n"
                    "\t\t/datum/modpack/right,\n"
                    "\t\t/datum/modpack/left,\n"
                    "\t)\n"
                ),
            )

            graph = mt.load_graph(root)
            self.assertEqual(graph.order, ("base", "left", "right", "top"))
            self.assertEqual(mt.disable_closure(graph, "base"), {"base", "left", "right", "top"})
            self.assertEqual(mt.disable_closure(graph, "left"), {"left", "top"})

            rendered = mt.render_dme(graph)
            self.assertIn("#ifndef DISABLE_MODPACK_TOP", rendered)
            self.assertIn("#ifdef DISABLE_MODPACK_LEFT", rendered)
            self.assertIn('#error "Cannot disable left while top is enabled"', rendered)

            self.assertEqual(mt.main(["generate", "--root", str(root)]), 0)
            self.assertEqual(mt.main(["generate", "--check", "--root", str(root)]), 0)

            dme = root / "modular_bandastation" / "modular_bandastation.dme"
            _write(dme, rendered + "// stale\n")
            self.assertEqual(mt.main(["generate", "--check", "--root", str(root)]), 1)

    def test_cycle_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "alpha", dm="/datum/modpack/alpha\n\tdependencies = list(/datum/modpack/beta)\n")
            _add_modpack(root, "beta", dm="/datum/modpack/beta\n\tdependencies = list(/datum/modpack/alpha)\n")
            with self.assertRaises(mt.ModpackError) as ctx:
                mt.load_graph(root)
            self.assertIn("alpha, beta", str(ctx.exception))

    def test_missing_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "alpha", dm="/datum/modpack/alpha\n\tdependencies = list(/datum/modpack/ghost)\n")
            with self.assertRaises(mt.ModpackError) as ctx:
                mt.load_graph(root)
            self.assertIn("unknown modpack 'ghost'", str(ctx.exception))

    def test_non_disableable_depending_on_disableable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "opt", dm="/datum/modpack/opt\n\tcan_disable = TRUE\n")
            _add_modpack(root, "req", dm="/datum/modpack/req\n\tdependencies = list(/datum/modpack/opt)\n")
            with self.assertRaises(mt.ModpackError) as ctx:
                mt.load_graph(root)
            self.assertIn("cannot be disabled", str(ctx.exception))

    def test_typepath_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "alpha", dm="/datum/modpack/wrong_name\n")
            with self.assertRaises(mt.ModpackError) as ctx:
                mt.load_graph(root)
            self.assertIn("/datum/modpack/alpha", str(ctx.exception))

    def test_nested_block_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            dm = (
                "/* outer /* inner /datum/modpack/alpha */ still comment */\n"
                "/datum/modpack/alpha // inline comment\n"
                '\tdesc = "https://example.com /* not a comment */"\n'
                "\t/* nested /* block */ */ can_disable = TRUE\n"
            )
            _add_modpack(root, "alpha", dm=dm)
            graph = mt.load_graph(root)
            self.assertTrue(graph.modpacks["alpha"].can_disable)

    def test_validate_unguarded_test_unticked_and_parent_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(
                root,
                "alpha",
                dm="/datum/modpack/alpha\n\tcan_disable = TRUE\n",
                dme='#include "_alpha.dm"\n#include "tests/t.dm"\n#include "../_core/_core.dme"\n',
                extra_files={"tests/t.dm": "", "forgotten.dm": ""},
            )
            errors = "\n".join(mt.validate_repo(root))
            self.assertIn("UNIT_TESTS", errors)
            self.assertIn("unticked file", errors)
            self.assertIn("parent traversal", errors)

    def test_check_flags_valid_and_nested_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "alpha", dm="/datum/modpack/alpha\n\tcan_disable = TRUE\n")
            _write(root / "tgstation.dme", "/* DISABLE_MODPACK_ALPHA */\n#include \"code/a.dm\"\n")
            _write(
                root / "code" / "a.dm",
                (
                    "/* outer /* DISABLE_MODPACK_BAD */ still comment */\n"
                    "#ifndef DISABLE_MODPACK_ALPHA\n"
                    "#ifdef UNIT_TESTS\n"
                    "var/x = 1\n"
                    "#else\n"
                    "var/x = 2\n"
                    "#endif\n"
                    "#endif\n"
                ),
            )
            self.assertEqual(mt.check_code_flags(root), [])

    def test_check_flags_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "alpha", dm="/datum/modpack/alpha\n\tcan_disable = TRUE\n")
            _add_modpack(root, "beta", dm="/datum/modpack/beta\n\tcan_disable = TRUE\n")
            _add_modpack(root, "req", dm="/datum/modpack/req\n\tcan_disable = FALSE\n")
            _write(root / "tgstation.dme", "#define DISABLE_MODPACK_ALPHA\n")
            _write(
                root / "code" / "bad.dm",
                (
                    "#ifdef DISABLE_MODPACK_ALPHA\n#endif\n"
                    "#if !defined(DISABLE_MODPACK_ALPHA) \\\n\t&& defined(FOO)\n#endif\n"
                    "#define DISABLE_MODPACK_ALPHA\n"
                    "#undef DISABLE_MODPACK_ALPHA\n"
                    "#ifndef DISABLE_MODPACK_REQ\n#endif\n"
                    "#ifndef DISABLE_MODPACK_GHOST\n#endif\n"
                    "#ifndef DISABLE_MODPACK_ALPHA\n#else\n#endif\n"
                    "#ifndef DISABLE_MODPACK_ALPHA\n#elif defined(FOO)\n#endif\n"
                    "#ifndef DISABLE_MODPACK_ALPHA\n#ifndef DISABLE_MODPACK_BETA\n#endif\n#endif\n"
                    "#ifndef DISABLE_MODPACK_ALPHA\n"
                ),
            )
            errors = "\n".join(mt.check_code_flags(root))
            for expected in (
                "forbidden in tgstation.dme",
                "only strict '#ifndef DISABLE_MODPACK_<ID>'",
                "can_disable = FALSE",
                "unknown modpack 'ghost'",
                "#else/#elif is forbidden",
                "nested DISABLE_MODPACK_* block",
                "unclosed #ifndef DISABLE_MODPACK_ALPHA",
            ):
                self.assertIn(expected, errors)

    def test_detect_disable_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_base(root)
            _add_modpack(root, "base", dm="/datum/modpack/base\n\tcan_disable = TRUE\n")
            _add_modpack(
                root,
                "child",
                dm="/datum/modpack/child\n\tcan_disable = TRUE\n\tdependencies = list(/datum/modpack/base)\n",
            )
            _add_modpack(root, "solo", dm="/datum/modpack/solo\n\tcan_disable = TRUE\n")
            _add_modpack(root, "ignored", dm="/datum/modpack/ignored\n\tcan_disable = TRUE\n")
            _write(root / "code" / "hook.dm", "proc/test()\n\treturn\n")

            def _git(*args: str) -> None:
                subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)

            _git("init", "-q")
            _git("config", "user.email", "test@example.com")
            _git("config", "user.name", "Test")
            _git("add", ".")
            _git("commit", "-qm", "base")
            base_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()

            _write(root / "modular_bandastation" / "base" / "extra.dm", "// touched\n")
            _write(
                root / "code" / "hook.dm",
                (
                    "proc/test()\n"
                    "\t// see DISABLE_MODPACK_IGNORED\n"
                    "#ifndef DISABLE_MODPACK_SOLO\n"
                    "\treturn 1\n"
                    "#endif\n"
                ),
            )
            _git("add", ".")
            _git("commit", "-qm", "head")

            gh_out = root / "gh_output.txt"
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                rc = mt.main([
                    "detect-disable",
                    "--base",
                    base_sha,
                    "--head",
                    "HEAD",
                    "--root",
                    str(root),
                    "--github-output",
                    str(gh_out),
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["has_targets"])
            by_id = {t["modpack"]: t for t in payload["targets"]}
            self.assertEqual(set(by_id), {"base", "solo"})
            self.assertEqual(by_id["base"]["disabled_modpacks"], ["base", "child"])
            self.assertEqual(by_id["base"]["flags"], "-DDISABLE_MODPACK_BASE -DDISABLE_MODPACK_CHILD")
            self.assertEqual(by_id["solo"]["flags"], "-DDISABLE_MODPACK_SOLO")

            out_lines = gh_out.read_text(encoding="utf-8").splitlines()
            self.assertIn("has_targets=true", out_lines)
            matrix_line = next(l for l in out_lines if l.startswith("matrix="))
            self.assertEqual(json.loads(matrix_line.removeprefix("matrix=")), {"include": payload["targets"]})

    def test_real_repository(self) -> None:
        graph = mt.load_graph(REPO_ROOT)
        self.assertIn("example", graph.modpacks)
        self.assertTrue(graph.modpacks["example"].can_disable)
        self.assertIn("prime_only", graph.modpacks)
        self.assertTrue(graph.modpacks["prime_only"].can_disable)
        self.assertEqual(graph.modpacks["prime_only"].dependencies, ("tts",))
        self.assertEqual(mt.validate_repo(REPO_ROOT), [])
        self.assertEqual(mt.check_code_flags(REPO_ROOT), [])
        self.assertEqual(mt.main(["generate", "--check", "--root", str(REPO_ROOT)]), 0)


if __name__ == "__main__":
    unittest.main()
