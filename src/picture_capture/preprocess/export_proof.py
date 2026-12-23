"""Content identity for an atomically published preprocessing image/report pair."""
from __future__ import annotations

import json
from pathlib import Path

from ..runtime.source_file_stamp import source_file_digest


def content_digest(path: Path) -> str:
    return source_file_digest(path)[1].hex()


def record_export_proof(report: Path, page: Path, staged_image: Path, source_digest: str) -> None:
    """Add proof only to the private diagnostic that will be published with the image."""
    payload = json.loads(report.read_text(encoding="utf-8"))
    export = payload["export"]
    if payload.get("page") != page.name or export.get("output_filename") != page.name:
        raise OSError(f"预处理导出诊断与页面不匹配：{page.name}")
    export["source_sha256"] = source_digest
    export["output_sha256"] = content_digest(staged_image)
    report.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def verify_export_proof(meta_root: Path, page: Path, staged_image: Path) -> str:
    """Accept only a diagnostic that identifies this page and both current byte streams."""
    source_digest = content_digest(page)
    output_digest = content_digest(staged_image)
    for report in (
        meta_root / "by-source" / f"{page.name}.preprocess.json",
        meta_root / f"{page.stem}.preprocess.json",
    ):
        try:
            payload = json.loads(report.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                continue
            export = payload.get("export")
            if (
                payload.get("page") == page.name
                and isinstance(export, dict)
                and export.get("output_filename") == page.name
                and export.get("source_sha256") == source_digest
                and export.get("output_sha256") == output_digest
            ):
                return source_digest
        except (OSError, ValueError):
            continue
    raise RuntimeError(
        f"无法验证预处理导出与当前源图的内容对应关系：{page.name}。"
        "源图或处理图可能已变化，或导出缺少内容指纹；请重新执行【导出预处理图片】。"
    )


def require_source_digest(page: Path, expected: str) -> None:
    if content_digest(page) != expected:
        raise OSError(f"预处理期间源图已变化，请重新导出：{page.name}")
