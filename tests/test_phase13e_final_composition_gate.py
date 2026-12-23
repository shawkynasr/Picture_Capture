"""Phase 13E completion gate: no normal product path may install Layout hooks."""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "picture_capture"


def test_normal_processing_does_not_invoke_compatibility_shim():
    path = PACKAGE / "processing/__init__.py"
    source = path.read_text(encoding="utf-8")
    assert "def _ensure_layout_runtime()" in source
    assert "install_robust_line_starts()" in source
    assert "install_physical_indent_inference()" in source
    tree = ast.parse(source)
    owners = [node for node in tree.body if isinstance(node, ast.FunctionDef)
              and node.name == "_understand_page_current"]
    assert len(owners) == 1
    calls = [node.func.id for node in ast.walk(owners[0]) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name)]
    assert "_ensure_layout_runtime" not in calls


def test_gui_unlined_and_remaining_full_consumers_use_explicit_composition():
    files = {
        "bootstrap/gui.py": ("core_services = build_core_services()",),
        "unlined/physical_rows_resolver.py": ("infer_composed_physical_page_layout(",),
        "layout/core_understanding.py": ("infer_composed_physical_page_layout as infer_dictionary_page_layout",),
        "layout/current_page.py": ("understanding = understand_composed_page(",),
        "training/export_page_understanding.py": ("understanding = understand_composed_page(",),
        "profile/validation_modes.py": ("understanding = understand_composed_page(",),
        "training/export_v3.py": ("ops=explicit_physical_layout_ops()",),
    }
    for filename, needles in files.items():
        content = (PACKAGE / filename).read_text(encoding="utf-8")
        for needle in needles:
            assert needle in content, (filename, needle)
        if filename == "bootstrap/gui.py":
            tree = ast.parse(content)
            imports = [name.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                       for name in node.names]
            assert "install_robust_line_starts" not in imports
            assert "install_physical_indent_inference" not in imports
            assert "install_robust_line_starts()" not in content
            assert "install_physical_indent_inference()" not in content
            assert "core_services = build_core_services()" in content
