"""Unit tests for tools.modpacks.modpack_tool."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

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

    def test_real_repository(self) -> None:
        graph = mt.load_graph(REPO_ROOT)
        self.assertIn("example", graph.modpacks)
        self.assertTrue(graph.modpacks["example"].can_disable)
        self.assertIn("prime_only", graph.modpacks)
        self.assertTrue(graph.modpacks["prime_only"].can_disable)
        self.assertEqual(graph.modpacks["prime_only"].dependencies, ("tts",))
        self.assertEqual(mt.validate_repo(REPO_ROOT), [])
        self.assertEqual(mt.main(["generate", "--check", "--root", str(REPO_ROOT)]), 0)


if __name__ == "__main__":
    unittest.main()
