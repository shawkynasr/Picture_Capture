"""Recovery journal for promotion of verified scans, independent of export journals."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .export_proof import content_digest

JOURNAL = ".__preprocess_promotion__.json"
ORIGINAL_STAGE = ".__preprocess_before__.staging"
WORKING_STAGE = ".__preprocess_working__.staging"


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def promotion_pending(root: Path) -> bool:
    return any(_present(root / name) for name in (JOURNAL, ORIGINAL_STAGE, WORKING_STAGE))


def _child_name(value: str) -> str:
    if not isinstance(value, str) or not value or value in (".", "..") or any(
        char in value for char in ("/", "\\", ":", "\x00")
    ):
        raise ValueError("Invalid promotion journal path")
    return value


def promotion_backup(root: Path, name: str) -> Path:
    name = _child_name(name)
    if name.casefold() in {item.casefold() for item in (
        JOURNAL, ORIGINAL_STAGE, WORKING_STAGE, "_PictureCapture", "ImagePreprocess",
    )}:
        raise ValueError("Invalid promotion backup directory")
    path = root / name
    if path.is_symlink() or (_present(path) and not path.is_dir()):
        raise ValueError(f"Unsafe promotion backup directory: {path}")
    return path


def write_promotion_journal(root: Path, payload: dict) -> None:
    """Flush contents before publishing the marker; no original has moved yet."""
    temporary = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=root, prefix=".promotion-",
                                suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(root / JOURNAL)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _digest(path: Path) -> str | None:
    if not _present(path):
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Unsafe promotion recovery file: {path}")
    return content_digest(path)


def _valid_digest(value: str) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        char in "0123456789abcdef" for char in value
    )


def recover_promotion(root: Path) -> None:
    """Finish committed cleanup or roll back a pending promotion, without guessing.

    The caller owns the publication lock. First validate every page and every
    staging entry; only then move originals. Every move is individually
    idempotent if recovery itself is interrupted.
    """
    marker = root / JOURNAL
    if not promotion_pending(root):
        return
    if marker.is_symlink() or not marker.is_file():
        raise RuntimeError(f"发现未完成的预处理切换：{root}。缺少可信事务记录；请勿删除暂存目录。")
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
        if payload["version"] != 1 or payload["state"] not in ("pending", "committed"):
            raise ValueError("Unknown promotion journal version/state")
        if not isinstance(payload["backup_preexisted"], bool):
            raise ValueError("Invalid backup ownership")
        backup = promotion_backup(root, payload["backup"])
        original_stage, working_stage = root / ORIGINAL_STAGE, root / WORKING_STAGE
        pages = payload["pages"]
        if not isinstance(pages, list) or not pages:
            raise ValueError("Empty promotion journal")
        names = [_child_name(item["name"]) for item in pages]
        if len(set(names)) != len(names) or backup.name in names or any(
            name.casefold() in {JOURNAL.casefold(), ORIGINAL_STAGE.casefold(), WORKING_STAGE.casefold()}
            for name in names
        ):
            raise ValueError("Duplicate/reserved promotion page")
        for directory in (original_stage, working_stage):
            if directory.is_symlink() or (_present(directory) and not directory.is_dir()):
                raise ValueError(f"Unsafe staging directory: {directory}")
            if directory.is_dir() and any(path.name not in names for path in directory.iterdir()):
                raise ValueError(f"Unknown staging entry: {directory}")
        committed = payload["state"] == "committed"
        restore = []
        discard = []
        for item, name in zip(pages, names):
            original, processed = item["source"], item["output"]
            if not _valid_digest(original) or not _valid_digest(processed):
                raise ValueError("Invalid content fingerprint")
            page, stored, final, staged = (
                root / name, original_stage / name, backup / name, working_stage / name,
            )
            current, saved, archived, staged_hash = map(_digest, (page, stored, final, staged))
            if staged_hash is not None:
                if staged_hash != processed or committed:
                    raise ValueError(f"Unexpected staged output: {staged}")
                discard.append(staged)
            if committed:
                if current != processed or saved is not None or archived != original:
                    raise ValueError(f"Committed promotion contents changed: {page}")
                continue
            if saved is not None and archived is not None:
                raise ValueError(f"Ambiguous original copies: {stored}, {final}")
            if saved is not None or archived is not None:
                source = stored if saved is not None else final
                if (saved if saved is not None else archived) != original or current not in (None, processed):
                    raise ValueError(f"Original or working image changed: {source}, {page}")
                restore.append((source, page, processed))
            elif current != original:
                raise ValueError(f"Missing verified original: {page}")

        for source, page, processed in reversed(restore):
            if _digest(page) not in (None, processed):
                raise ValueError(f"Working image changed during recovery: {page}")
            try:
                source.replace(page)
            except OSError as exc:
                raise OSError(f"Cannot restore original: {source}") from exc
        for path in discard:
            path.unlink(missing_ok=True)
        for directory in (original_stage, working_stage):
            if directory.exists():
                directory.rmdir()
        if not committed and not payload["backup_preexisted"] and backup.is_dir():
            if not any(backup.iterdir()):
                backup.rmdir()
        marker.unlink()
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise RuntimeError(
            f"发现未完成的预处理切换，原图恢复未完成：{root}。"
            f"请勿删除暂存目录或原图备份。{exc}"
        ) from exc
