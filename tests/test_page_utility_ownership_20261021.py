"""Retired owner and Layout installer contracts with one source/test/script parse."""
from __future__ import annotations

import ast
import importlib
import importlib.util
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "src" / "picture_capture"
OWNERS = {
    "ocr_page_resume": "ocr.page_resume",
    "coordinate_space": "geometry.coordinate_space",
    "layout_transform": "geometry.layout_transform",
    "page_list_helpers": "project.page_list_helpers",
    "page_word_mapping": "proofreading.page_word_mapping",
    "pdic_restore": "proofreading.pdic_restore",
    "auxiliary_crop_partition": "crop.auxiliary_partition",
}

LAYOUT_NAMES = (
    "character_height", "parameter_evidence", "scale_experiment", "step_trace",
    "textbox_leading", "column_drift", "column_indent_recovery",
    "line_start_refinement", "local_indent_visualization", "oversized_ink_continuation",
    "illustration_mask", "mask_source_guard", "reliability", "role_visual_consistency",
    "verified_oversized_heads", "visualization_readability", "details_window",
    "role_provenance", "lane_summary_extension",
)
ORDINARY_NAMES = (
    "cjk_large_heads", "crossing_separator", "final_visual_consistency",
    "independent_indent_rescue", "lane_polarity", "layout_inspector", "marker_ocr_text",
    "oversized_head_guard", "postprocess", "secondary_recovery", "symbol_evidence",
    "unified_diagnostics", "unified_visualization", "vb_brightness", "quick_settings",
)
LAYOUT_OWNERS = {f"layout_{name}": f"layout/{name}.py" for name in LAYOUT_NAMES}
CROP_OVERLAY_OWNERS = {
    "crop_logging": "crop/logging.py",
    "crop_plan_formatting": "crop/plan_formatting.py",
    "crop_preview_display_settings": "crop/preview_display_settings.py",
    "crop_preview_labels": "crop/preview_labels.py",
    "overlay_layout_helpers": "ui/overlay_layout_helpers.py",
    "overlay_line_anchor": "ui/overlay_line_anchor.py",
    "overlay_opacity": "ui/overlay_opacity.py",
}
ORDINARY_OWNERS = {f"ordinary_{name}": f"ordinary/{name}.py" for name in ORDINARY_NAMES}


EVIDENCE_OWNERS = {
    "ordinary_bracket_pair": "ordinary/bracket_pair.py",
    "ordinary_cpu_pool": "ordinary/cpu_pool.py",
    "ordinary_evidence_fusion": "ordinary/evidence_fusion.py",
    "ordinary_gpu_pipeline": "ordinary/gpu_pipeline.py",
    "ordinary_indent_topology": "ordinary/indent_topology.py",
    "ordinary_large_head_evidence": "ordinary/large_head_evidence.py",
    "ordinary_large_head_role_guard": "ordinary/large_head_role_guard.py",
    "ordinary_parallel": "ordinary/parallel.py",
    "ordinary_visual": "ordinary/visual.py",
    "entry_ocr_crop": "ocr/entry_crop.py",
    "entry_ocr_visual_scale": "ocr/entry_visual_scale.py",
    "page_understanding": "layout/page_understanding.py",
    "page_understanding_fusion": "layout/page_understanding_fusion.py",
    "large_head_visual_diagnostics": "ordinary/large_head_visual_diagnostics.py",
    "layout_visualization_role_theme": "layout/visualization_role_theme.py",
}


def test_canonical_owners_exist_and_retired_roots_are_absent():
    owners = {
        **LAYOUT_OWNERS, **CROP_OVERLAY_OWNERS, **ORDINARY_OWNERS,
        **EVIDENCE_OWNERS,
    }
    for former, canonical in owners.items():
        assert (ROOT / canonical).is_file(), canonical
        assert not (ROOT / (former + ".py")).exists(), former


def _check_retired_domain_imports(path, tree, layout, relative_root, forbidden, dotted, violations):
    parent = path.parent.relative_to(ROOT).parts
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if len(parts) > 1 and parts[0] == "picture_capture" and parts[1] in forbidden:
                    violations.append((str(path), node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                keep = len(parent) + 1 - node.level
                resolved = (*parent[:max(0, keep)], *module.split("."))
            else:
                parts = module.split(".")
                resolved = tuple(parts[1:] if parts[0] == "picture_capture" else parts)
            if module.split(".")[-1] in layout or (resolved and resolved[0] in relative_root):
                violations.append((str(path), node.lineno, module))
            if module in {"", "picture_capture"}:
                for alias in node.names:
                    if alias.name in forbidden:
                        violations.append((str(path), node.lineno, alias.name))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in dotted:
                violations.append((str(path), node.lineno, node.value))


INSTALLERS = {"install_robust_line_starts", "install_physical_indent_inference"}



def _check_layout_install_calls(path, tree, violations):
    relative = path.relative_to(ROOT).as_posix()
    for top in tree.body:
        # The explicit compatibility shim is intentionally retained for
        # existing direct callers; nothing in product execution calls it.
        if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(top):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id not in INSTALLERS:
                continue
            if (relative, top.name) != ("processing/__init__.py", "_ensure_layout_runtime"):
                violations.append((relative, top.name, node.func.id))


def _retired_relative_root_import(path: Path, item: ast.ImportFrom, retired: str) -> bool:
    if item.level <= 0 or (item.module or "") != retired:
        return False
    try:
        relative_dir = path.parent.relative_to(ROOT)
    except ValueError:
        # Non-package tests/scripts are not authorized to import removed helpers.
        return True
    package_parts = ("picture_capture", *relative_dir.parts)
    if item.level > len(package_parts):
        return True
    target = package_parts[:len(package_parts) - (item.level - 1)] + (retired,)
    return target == ("picture_capture", retired)


@pytest.mark.parametrize("retired, target", sorted(OWNERS.items()))
def test_page_utilities_have_one_canonical_owner(retired: str, target: str) -> None:
    assert not (ROOT / f"{retired}.py").exists()
    assert (ROOT / (target.replace(".", "/") + ".py")).is_file()
    assert importlib.util.find_spec("picture_capture." + retired) is None
    assert importlib.util.find_spec("picture_capture." + target) is not None


def test_no_retired_python_imports_in_source_tests_or_scripts() -> None:
    """Parse once; keep each historical rule and its original scan scope."""
    layout = set(LAYOUT_OWNERS)
    relative_root = set(CROP_OVERLAY_OWNERS) | set(ORDINARY_OWNERS) | set(EVIDENCE_OWNERS)
    forbidden = layout | relative_root
    dotted = {"picture_capture." + old for old in forbidden}
    violations = []
    installer_violations = []
    lexical_absolute = {"picture_capture." + old for old in LEXICON_OWNERS}
    for parent in (BASE / "src", BASE / "tests", BASE / "scripts"):
        for path in parent.rglob("*.py"):
            # Lexicon previously scanned only src/picture_capture, tests, scripts.
            lexical_scope = parent != BASE / "src" or ROOT in path.parents
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            if parent == BASE / "src" and ROOT in path.parents:
                _check_retired_domain_imports(
                    path, tree, layout, relative_root, forbidden, dotted, violations,
                )
                _check_layout_install_calls(path, tree, installer_violations)
            for item in ast.walk(tree):
                if isinstance(item, ast.Import):
                    assert not any(n.name == "picture_capture." + retired or
                                   n.name.startswith("picture_capture." + retired + ".")
                                   for n in item.names for retired in OWNERS), (path, item.lineno)
                    if lexical_scope:
                        for imported in item.names:
                            assert imported.name not in lexical_absolute, (path, item.lineno, imported.name)
                elif isinstance(item, ast.ImportFrom):
                    mod = item.module or ""
                    assert not any(mod == "picture_capture." + retired or
                                   mod.startswith("picture_capture." + retired + ".") or
                                   _retired_relative_root_import(path, item, retired)
                                   for retired in OWNERS), (path, item.lineno)
                    if mod in ("", "picture_capture"):
                        assert not any(n.name in OWNERS for n in item.names), (path, item.lineno)
                        if lexical_scope:
                            for imported in item.names:
                                assert imported.name not in LEXICON_OWNERS, (path, item.lineno, imported.name)
                    if lexical_scope:
                        if mod in LEXICON_OWNERS:
                            # Same-package relative imports remain canonical.
                            assert (path.parent == ROOT / "lexicon" and item.level == 1
                                    and mod in {"reference_index", "cc_cedict"}), (path, item.lineno, mod)
                        assert mod not in lexical_absolute, (path, item.lineno, mod)

    assert not violations, violations[:30]
    assert installer_violations == []


def test_preserve_high_risk_root_entrypoints() -> None:
    assert (ROOT / "app.py").is_file()
    assert not (ROOT / "processing_core.py").exists()
    assert (ROOT / "processing_core" / "__init__.py").is_file()
    assert importlib.util.find_spec("picture_capture.processing_core") is not None


def test_layout_rows_cache_is_physically_owned_by_layout_package() -> None:
    assert not (ROOT / "layout_rows_cache.py").exists()
    assert (ROOT / "layout" / "rows_cache.py").is_file()
    assert importlib.util.find_spec("picture_capture.layout_rows_cache") is None
    assert importlib.util.find_spec("picture_capture.layout.rows_cache") is not None


def test_storage_root_entrypoints_have_physical_persistence_owners() -> None:
    for name in ("project_storage", "page_sections"):
        assert not (ROOT / (name + ".py")).exists()
        assert (ROOT / "persistence" / (name + ".py")).is_file()
        assert importlib.util.find_spec("picture_capture." + name) is None
        assert importlib.util.find_spec("picture_capture.persistence." + name) is not None


LEXICON_OWNERS = {
    "cc_cedict": "lexicon/cc_cedict.py",
    "chinese_simplify": "lexicon/chinese_simplify.py",
    "collation": "lexicon/collation.py",
    "network_lookup": "lexicon/network_lookup.py",
    "latin_glued_pos_headwords": "lexicon/latin_glued_pos_headwords.py",
    "reference_index": "lexicon/reference_index.py",
    "text_encoding": "text/encoding.py"
}


@pytest.mark.parametrize("former, current", sorted(LEXICON_OWNERS.items()))
def test_no_root_shim_and_canonical_owner(former: str, current: str) -> None:
    assert not (ROOT / (former + ".py")).exists()
    assert (ROOT / current).is_file()
    assert importlib.util.find_spec("picture_capture." + former) is None
    module = "picture_capture." + current.removesuffix(".py").replace("/", ".")
    assert importlib.util.find_spec(module) is not None


def test_package_initializers_do_not_start_network_or_ocr() -> None:
    for package in ("lexicon", "text"):
        init = (ROOT / package / "__init__.py").read_text(encoding="utf-8")
        assert "from . import" not in init
        assert "urlopen(" not in init
        assert "PaddleOCR(" not in init


def test_lexical_public_helpers_resolve_without_legacy_root_imports() -> None:
    reference = importlib.import_module("picture_capture.lexicon.reference_index")
    collation = importlib.import_module("picture_capture.lexicon.collation")
    text = importlib.import_module("picture_capture.text.encoding")
    assert callable(reference.contains_cjk)
    assert callable(collation.collation_key)
    assert callable(text.decode_text_bytes)
