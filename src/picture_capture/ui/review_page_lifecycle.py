"""Physical ReviewWindow page workflow owner.

No import of the heavyweight app module; original Tk callback signatures remain.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from tkinter import TclError
from typing import TYPE_CHECKING

from ..runtime.source_file_stamp import source_file_digest, source_file_stamp

if TYPE_CHECKING:
    import tkinter as tk
    from pathlib import Path
    from ..models import Entry as WordEntry
    from PIL import Image


@dataclass(frozen=True)
class ReviewPageDeps:
    """Original module bindings captured fresh on dispatch."""
    tk: object
    replace: object
    Image: object
    json: object
    threading: object
    Path: object
    ocr_cache_root: object
    ppp_read_path_for_image: object
    pdic_path: object
    read_pdic: object
    normalize_page_rgb: object
    effective_page_settings: object
    page_template_analysis_image: object
    derive_geometry: object
    read_page_sections: object
    sort_entries_reading_order: object
    read_ppp: object
    _review_crop_context: object
    _review_line_box: object
    settings_path: object

def _finish_close_review(self, deps: ReviewPageDeps) -> None:
    tk = deps.tk
    if self.parent.review_window is self:
        self.parent.review_window = None
    self._prefetch_closed = True
    self.parent._invalidate_ui_worker(self._review_render_worker_key)
    self.parent._invalidate_ui_worker(f"focused-filter-scan-{id(self)}")
    self.parent._invalidate_ui_worker(f"focused-filter-scan-rest-{id(self)}")
    self.parent._invalidate_ui_worker(f"focused-filter-render-{id(self)}")
    self.parent._invalidate_ui_worker(f"focused-filter-prefetch-{id(self)}")
    self._filter_batch_render_cache.clear()
    self._filter_prefetch_key = None
    if self._filter_save_job is not None:
        try:
            self.after_cancel(self._filter_save_job)
        except tk.TclError:
            pass
        self._filter_save_job = None
    if self._review_auto_zoom_job is not None:
        try:
            self.after_cancel(self._review_auto_zoom_job)
        except tk.TclError:
            pass
        self._review_auto_zoom_job = None
    self._network_lookup_serial += 1
    if self._network_lookup_job is not None:
        try:
            self.after_cancel(self._network_lookup_job)
        except tk.TclError:
            pass
        self._network_lookup_job = None
    if self._network_poll_job is not None:
        try:
            self.after_cancel(self._network_poll_job)
        except tk.TclError:
            pass
        self._network_poll_job = None
    self._network_pending_serials.clear()
    with self._prefetch_lock:
        self._prefetched_pages.clear()
    self.parent.clear_review_entry_highlight()
    self.destroy()
    self.parent.redraw()


def _has_unreported_simplified_input(self) -> bool:
    """Detect live text edits even when Tk emits no KeyRelease/Paste callback.

    This is a read-only gate; the existing guarded commit performs the actual
    source binding, PDIC/manual and simplified-sidecar verification.
    A stale/destroyed row must never be rebound by a numeric index.
    """
    from .review_simplified_workflow import _owned_rendered_simplified_rows

    rows = _owned_rendered_simplified_rows(self)
    if rows is None:
        return False
    for index, _entry in enumerate(rows):
        actual = self.simplified_actual_values[index]
        manual = bool(self.simplified_manual_flags[index])
        original = self.vars[index].get().strip()
        expected = self._simplified_display_from_value(original, actual, manual)
        if self.simplified_vars[index].get().strip() != expected:
            return True
    return False


def _owns_rendered_original_rows(self, rows) -> bool:
    live_entries = getattr(self.parent, "entries", None)
    rendered_stem = getattr(self, "_rendered_page_stem", None)
    if len(rows) != len(self.vars) or (
        rendered_stem is not None
        and rendered_stem != getattr(self.parent.current_page, "stem", None)
    ):
        return False
    if live_entries is None:
        return True
    row_ids = {id(row) for row in rows}
    return len(rows) == len(live_entries) == len(row_ids) and row_ids == {
        id(row) for row in live_entries
    }


def _owns_rendered_simplified_rows(self, rows) -> bool:
    variables = getattr(self, "simplified_vars", None)
    if variables is None or (not rows and not variables):
        return True
    from .review_simplified_workflow import _owned_rendered_simplified_rows
    return _owned_rendered_simplified_rows(self) is not None


def _refuse_uncertain_review_save(self) -> bool:
    if not getattr(self.parent, "_deferred_save_uncertain", False):
        return False
    self._r3_autosave_unconfirmed = True
    self.parent.status_var.set(
        "先前校对保存结果未确认；输入仍保留，请核对磁盘与校对窗口后重试。"
    )
    return True


def _finish_committed_review_save(self, transaction_before, evidence_before, bundle_notice: bool) -> None:
    """Confirm canonical files first; optional presentation/history cannot veto them."""
    from ..proofreading.review_bundle import _report_committed_status
    from .review_transaction_actions import record_review_after

    self._r3_autosave_unconfirmed = False
    zoom_failed = False
    try:
        self.parent.settings.review_zoom_percent = self._stored_review_zoom_percent()
    except Exception:
        # Only a post-commit UI preference is involved here.
        zoom_failed = True
    evidence_failed = False
    try:
        evidence_failed = bool(self._review_evidence_after_save(evidence_before))
    except Exception:
        # An optional diagnostic failure must not change the durable result.
        evidence_failed = True
    try:
        history_unavailable = record_review_after(self, transaction_before)
    except Exception:
        # A failed recorder might have changed part of the old history.
        # Discard that session object instead of enabling unproved replay.
        self.__dict__.pop("_r3_saved_edit_history", None)
        history_unavailable = True
    if not bundle_notice:
        if evidence_failed:
            _report_committed_status(self.parent, "校对内容已保存，但本地校对操作日志写入失败，请检查磁盘权限。")
        elif history_unavailable:
            _report_committed_status(self.parent, "校对内容已保存，但本次撤销历史无法确认。")
        elif zoom_failed:
            _report_committed_status(self.parent, "校对内容已保存，但窗口缩放设置未更新。")


def autosave_commit(self, deps: ReviewPageDeps) -> bool:
    """Commit review edits for the shared main-window autosave timer."""
    if getattr(self, "_filter_rows_active", False):
        # This periodic timer cannot authorize replay of a write whose
        # launch or disk outcome must be checked before an explicit retry.
        if not (
            getattr(self, "_filter_save_uncertain_pages", None)
            or getattr(self, "_filter_save_launch_failed", False)
        ):
            self._flush_focused_changes_now()
        # A clean filtered-review view has no PDIC write to acknowledge.
        # Return False so the shared main autosave timer can persist any
        # independently edited main-canvas text. Previously this always
        # returned True and silently consumed every main autosave tick.
        unsettled = bool(
            getattr(self, "_filter_save_running", False)
            or getattr(self, "_filter_pending_changes", None)
            or getattr(self, "_filter_save_uncertain_pages", None)
            or getattr(self, "_filter_save_launch_failed", False)
        )
        if unsettled:
            # Never fall back to an ordinary main-canvas write while a
            # focused transaction may still publish to that PDIC. That
            # risks overwriting the human focused edit instead.
            self.parent.status_var.set(
                "筛选校对尚有未保存或未确认修改，本次自动保存尚未完成；"
                "文字仍保留，请核对筛选写入后再次保存。"
            )
            return True
        return False
    if not self.parent.project or not self.parent.current_page:
        return False
    if _refuse_uncertain_review_save(self):
        # A post-write error can leave both the model and editor showing the
        # new text. Equality cannot clear an unresolved PDIC write outcome.
        return True
    state = self.parent._foreground_batch_state(self.parent.current_index)
    if state == "processing":
        # Processing owns this page: do not publish review text or let a
        # separate PPP save acknowledge its uncommitted human input.
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "后台正在处理当前页；校对文字未保存或未确认，输入仍保留，请处理结束后重试。"
        )
        return True
    # A partial async repaint, an obsolete page or reloaded Entry objects
    # cannot acknowledge a ReviewWindow autosave. A True refusal blocks the
    # shared main timer from writing stale buffers over the same PDIC.
    row_entries = self._bound_row_entries()
    if not _owns_rendered_original_rows(self, row_entries):
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "校对行绑定已变化，本次自动保存未确认；人工输入仍保留，请核对页面后重试。"
        )
        return True
    # A live simplified editor may be mid-rebind even if original rows are
    # already complete. Missing simplified provenance is NOT a clean no-op:
    # otherwise PPP success can mask human text that was never committed.
    # Real ReviewWindow has simplified_vars; legacy original-only test doubles
    # without that column retain their existing mock ABI.
    if not _owns_rendered_simplified_rows(self, row_entries):
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "简体校对行尚未完整绑定，本次自动保存未确认；"
            "文字仍保留，请页面刷新后重试。"
        )
        return True
    # A failure at ANY later stage must keep the review text unconfirmed.
    # Clear this only after an unchanged no-op or a verified R3 bundle.
    self._r3_autosave_unconfirmed = True
    from ..proofreading.main_editor_sync import bridge_main_canvas_text_into_review
    bridge_main_canvas_text_into_review(self)
    word_dirty = any(
        self.vars[i].get().strip() != row_entries[i].word
        for i in range(len(self.vars))
    )
    current_stem = self.parent.current_page.stem
    simplified_dirty = (
        current_stem in self._simplified_dirty_pages
        or _has_unreported_simplified_input(self)
    )
    dirty = word_dirty or simplified_dirty
    if state == "pending" and dirty and not self.parent._claim_page_for_manual_edit():
        # The caller consumes True to prevent a competing main-canvas write.
        # PPP may then save independently: its success is NOT proof that these
        # review words were committed. Keep the warning across both paths.
        self._r3_autosave_unconfirmed = True
        self.parent.status_var.set(
            "后台待处理页面未能取得人工编辑权限；当前输入未保存且仍保留，请停止处理后重试。"
        )
        return True
    if not dirty:
        # The main-canvas buffers have already been reconciled above.
        # If either view really changed, bridge_main_canvas_text_into_review
        # staged the new text and dirty is True. A genuinely unchanged review
        # may now safely consume this no-op without a redundant PDIC write.
        self._r3_autosave_unconfirmed = False
        return True
    from .review_transaction_actions import capture_review_before
    transaction_before = capture_review_before(self)
    evidence_before = self._review_evidence_before_save()
    from ..proofreading.save_safety import protect_review_pdic_commit
    from ..proofreading.review_bundle import commit_review_bundle
    self.__dict__["_r3_detached_original_save_source"] = transaction_before
    try:
        with protect_review_pdic_commit(self):
            self._commit_edits()
            bundle_notice = commit_review_bundle(self, transaction_before)
    finally:
        self.__dict__.pop("_r3_detached_original_save_source", None)
    _finish_committed_review_save(self, transaction_before, evidence_before, bundle_notice)
    return True


def _review_evidence_before_save(self, deps: ReviewPageDeps) -> list[WordEntry] | None:
    """Read the pre-edit on-disk PDIC only for explicit project-local opt-in."""
    pdic_path = deps.pdic_path
    read_pdic = deps.read_pdic
    if not bool(getattr(
        getattr(self.parent, "settings", None), "proofreading_event_capture", False
    )):
        return None
    page = getattr(self.parent, "current_page", None)
    if page is None or getattr(self.parent, "project", None) is None:
        return None
    self.__dict__["_review_evidence_source_fingerprints"] = None
    self.__dict__["_review_evidence_prior_pdic_sha256"] = None
    self.__dict__["_review_evidence_source_page"] = page
    try:
        from ..proofreading.events import sha256_file
        saved = pdic_path(page)
        prior_sha = sha256_file(saved)
        previous = read_pdic(saved)
        if prior_sha is None or sha256_file(saved) != prior_sha:
            return None
        self.__dict__["_review_evidence_prior_pdic_sha256"] = prior_sha
        from ..proofreading.capture import verified_ocr_preedit_fingerprints
        cache_fn = getattr(self.parent, "_paddle_cache_path", None)
        cache = cache_fn() if callable(cache_fn) else None
        self.__dict__["_review_evidence_source_fingerprints"] = (
            verified_ocr_preedit_fingerprints(cache, pdic_path(page))
        )
        return previous
    except (OSError, ValueError, TypeError):
        return None


def _review_evidence_after_save(self, deps: ReviewPageDeps, previous: list[WordEntry] | None) -> bool:
    """Return whether optional evidence failed, without replacing save notices."""
    if previous is None:
        return False
    page = getattr(self.parent, "current_page", None)
    project = getattr(self.parent, "project", None)
    owned_page = self.__dict__.pop("_review_evidence_source_page", None)
    if page is None or project is None or page != owned_page:
        return False
    try:
        from ..proofreading.capture import capture_saved_review_rename
        source = self.__dict__.pop("_review_evidence_source_fingerprints", None)
        prior_sha = self.__dict__.pop("_review_evidence_prior_pdic_sha256", None)
        capture_saved_review_rename(
            project_root=project.root, page=page, prior_pdic_entries=previous,
            source_fingerprints=source, prior_pdic_sha256=prior_sha,
        )
    except (OSError, ValueError, TypeError):
        return True
    return False


def _safe_review_save_failure(error: Exception) -> str:
    """Privacy-safe, ACTIONABLE error code; never interpolate user paths/text."""
    if isinstance(error, TclError):
        return "校对编辑框暂不可读取，请核对当前行后重试"
    if isinstance(error, OSError):
        return "R3-IO：文件写入或磁盘权限失败，请检查目标目录与磁盘空间"
    message = str(error)
    if "恢复标记" in message or "recovery" in message or "inflight" in message:
        return "R3-RECOVERY：检测到未完成写入的恢复标记，需先核对来源"
    if "无可信" in message or "快照" in message or "snapshot" in message:
        return "R3-SNAPSHOT：当前页 PDIC 与窗口行未建立可信保存快照，请核对来源"
    if ("来源" in message or "归属" in message or "人工" in message
            or "source" in message):
        return "R3-SOURCE：原词与历史简体来源不一致，需核对或明确确认"
    if "简体" in message or "未确认" in message or "输入" in message:
        return "R3-PENDING：存在未确认的简体或原词输入，不允许丢弃"
    return "R3-UNKNOWN：本次写入未得到确认，请检查原词、恢复标记及磁盘权限"


def _r3_current_edit_rejoins_manual_source(self, source) -> bool:
    """Detect ONLY a frozen XY-owned old manual source matched by new Tk text.

    This probe does not grant authority. The bundle still checks exact file
    fingerprints, manual source bytes, row ownership and a separate consent
    lease for any rejoin. Never mutate or inspect private words in diagnostics.
    """
    pinned_bytes = getattr(source, "simplified_bytes", None)
    pinned_page = getattr(source, "page", None)
    # Older or incomplete synthetic snapshots must not raise out of the
    # toolbar Save callback. Returning False leaves the normal guarded
    # transaction responsible for validating the source and refusing unsafe
    # writes, rather than inventing an operator rejoin decision.
    if (not pinned_bytes or pinned_page is None
            or pinned_page != getattr(self.parent, "current_page", None)
            or getattr(self, "_rendered_page_stem", "") != pinned_page.stem):

        return False
    import json
    try:
        rows = tuple(self._bound_row_entries())
        vars = tuple(self.vars)
        if len(rows) != len(vars):
            return False
        old = {
            id(entry): (str(word), int(x), int(y))
            for entry, word, x, y in source.entries
        }
        if len(old) != len(source.entries) or {id(row) for row in rows} != set(old):
            return False
        pending = {
            (old[id(row)][1], old[id(row)][2]):
            (old[id(row)][0], str(var.get()).strip())
            for row, var in zip(rows, vars)
        }
        if len(pending) != len(rows):
            return False
        document = json.loads(source.simplified_bytes.decode("utf-8"))
        records = document.get("entries")
        if not isinstance(records, list):
            return False
        return any(
            isinstance(record, dict)
            and record.get("manual") is True
            and (
                int(record["x"]), int(record["y"])
            ) in pending
            and str(record.get("source_word")) != pending[
                (int(record["x"]), int(record["y"]))
            ][0]
            and str(record.get("source_word")) == pending[
                (int(record["x"]), int(record["y"]))
            ][1]
            for record in records
        )
    except (AttributeError, TypeError, ValueError, KeyError, UnicodeError):
        return False


def save(self, deps: ReviewPageDeps, *, redraw_main: bool = True) -> bool:
    if getattr(self, "_filter_rows_active", False):
        self._flush_focused_changes_now()
        unresolved = bool(
            getattr(self, "_filter_save_running", False)
            or getattr(self, "_filter_pending_changes", None)
            or getattr(self, "_filter_save_uncertain_pages", None)
            or getattr(self, "_filter_save_launch_failed", False)
        )
        if unresolved:
            self.parent.status_var.set(
                "筛选校对仍有未确认的写入结果或未保存的人工修改；"
                "禁止离开当前页面，请核对 PDIC 后显式重试。"
            )
        return not unresolved
    if _refuse_uncertain_review_save(self):
        return False
    settings_path = deps.settings_path
    self._r3_autosave_unconfirmed = True
    state = self.parent._foreground_batch_state(self.parent.current_index)
    if state == "processing":
        self.parent.status_var.set("当前页正在后台处理，校对窗口保持只读，未写入 PDIC。")
        return False
    row_entries = self._bound_row_entries()
    if not _owns_rendered_original_rows(self, row_entries):
        self.parent.status_var.set(
            "原词校对行尚未完整绑定，显式保存未确认；"
            "人工输入仍保留，请核对页面后重试。"
        )
        return False
    if not _owns_rendered_simplified_rows(self, row_entries):
        self.parent.status_var.set(
            "简体校对行尚未完整绑定，显式保存未确认；"
            "人工输入仍保留，请核对页面后重试。"
        )
        return False
    from ..proofreading.main_editor_sync import bridge_main_canvas_text_into_review
    try:
        bridge_main_canvas_text_into_review(self)
        if state == "pending":
            word_dirty = any(
                variable.get().strip() != entry.word
                for entry, variable in zip(row_entries, self.vars)
            )
            simplified_dirty = bool(
                self.parent.current_page and (
                    self.parent.current_page.stem in self._simplified_dirty_pages
                    or _has_unreported_simplified_input(self)
                )
            )
    except TclError as error:
        self.parent.status_var.set(f"校对保存未完成：{_safe_review_save_failure(error)}。")
        return False
    except (OSError, RuntimeError, ValueError):
        self.parent.status_var.set(
            "主界面与校对窗口的文本或来源存在冲突，未保存；"
            "两边的输入仍保留，请核对词条后重试。"
        )
        return False
    if state == "pending":
        if not (word_dirty or simplified_dirty):
            # Browsing a pending page must not accidentally reserve it.
            self.parent.settings.review_zoom_percent = self._stored_review_zoom_percent()
            self._r3_autosave_unconfirmed = False
            return True
        if not self.parent._claim_page_for_manual_edit():
            return False
    from .review_transaction_actions import capture_review_before
    from ..proofreading.save_safety import protect_review_pdic_commit
    from ..proofreading.review_bundle import commit_review_bundle
    try:
        transaction_before = capture_review_before(self)
        evidence_before = self._review_evidence_before_save()
        self.__dict__["_r3_detached_original_save_source"] = transaction_before
        try:
            if _r3_current_edit_rejoins_manual_source(self, transaction_before):
                # Never re-associate historical human text during autosave,
                # background scans or an implicit callback. Only a toolbar
                # Save or a user-initiated Next-page may ask for consent.
                interactive = bool(redraw_main or self.__dict__.get(
                    "_r3_navigation_explicit_save", False,
                ))
                if interactive:
                    from tkinter import messagebox
                    confirmed = bool(messagebox.askyesno(
                        "确认历史简体来源",
                        "当前原词的修改将与已有的人工简体记录重新对应。"
                        "旧人工简体文字和文件字节不会改变。"
                        "是否明确确认重新关联并保存原词？",
                        parent=self,
                    ))
                    if not confirmed:
                        self.parent.status_var.set(
                            "已取消历史简体重新关联；原词未保存，当前输入仍保留。"
                        )
                        return False
                    self.__dict__["_r3_explicit_detached_source_rejoin"] = (
                        transaction_before
                    )
            with protect_review_pdic_commit(self):
                self._commit_edits()
                bundle_notice = commit_review_bundle(self, transaction_before)
        finally:
            self.__dict__.pop("_r3_detached_original_save_source", None)
            self.__dict__.pop("_r3_explicit_detached_source_rejoin", None)
    except (OSError, RuntimeError, ValueError, UnicodeError, TclError) as error:
        # Only fixed diagnostic classes go to the UI. Do not print exception
        # arguments, filenames, user words or machine paths.
        reason = _safe_review_save_failure(error)
        self.parent.status_var.set(
            f"校对保存未完成：{reason}；原词输入仍保留，请核对后重试。"
        )
        if redraw_main:
            from tkinter import messagebox
            messagebox.showerror(
                "校对保存未完成",
                f"{reason}\n本次输入未被清空；请核对后重试。",
                parent=self,
            )
        return False
    _finish_committed_review_save(self, transaction_before, evidence_before, bundle_notice)
    if self.parent.project:
        try:
            self.parent.settings.to_json(settings_path(self.parent.project.root))
        except OSError:
            pass
    if redraw_main:
        self.parent.redraw()
    return True


def _reset_rows_scroll_top(self, deps: ReviewPageDeps) -> None:
    """Return the proofreading crop/text viewport to its first row."""
    tk = deps.tk
    try:
        self.canvas.yview_moveto(0.0)
    except tk.TclError:
        return
    # render_rows() rebuilds row widgets and their final scrollregion is
    # established on idle; repeat once then so a previous page's scroll
    # position cannot be restored by the pending geometry update.
    def reset_after_layout() -> None:
        try:
            if self.canvas.winfo_exists():
                self.canvas.yview_moveto(0.0)
        except tk.TclError:
            pass
    self.after_idle(reset_after_layout)


def _prefetch_path_signature(deps: ReviewPageDeps, path: Path) -> tuple[bool, int, int]:
    try:
        stat = path.stat()
        return True, int(stat.st_size), int(stat.st_mtime_ns)
    except OSError:
        return False, 0, 0


def _prefetch_image_signature(page: Path) -> tuple[tuple[int, ...], bytes] | object:
    try:
        return source_file_digest(page, stamp=source_file_stamp)
    except OSError:
        # Each failed observation invalidates any cached or in-flight image.
        return object()


def _prefetch_section_content_digest(path: Path) -> bytes | None | object:
    """Pin SECTION content even when an external copy preserves size/mtime.

    A missing SECTION is a legitimate empty reading-order source. A present
    but unreadable one must not produce a stable cache-validation witness.
    Stream bytes in bounded chunks instead of loading an arbitrary sidecar
    into memory; this is a signature, not an atomic file transaction.
    """
    try:
        digest = sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                digest.update(chunk)
        return digest.digest()
    except FileNotFoundError:
        return None
    except OSError:
        return object()


def _page_prefetch_signature_for(cls, deps: ReviewPageDeps, project_root: Path, page: Path) -> tuple:
    json = deps.json
    ocr_cache_root = deps.ocr_cache_root
    ppp_read_path_for_image = deps.ppp_read_path_for_image
    pdic_path = deps.pdic_path
    from ..persistence.project_storage import page_sections_read_path_for_image

    cache = ocr_cache_root(project_root) / f"{page.stem}.json"
    ppp = ppp_read_path_for_image(page)
    section_path = page_sections_read_path_for_image(page)
    return (
        (str(page), _prefetch_image_signature(page)),
        cls._prefetch_path_signature(pdic_path(page)),
        cls._prefetch_path_signature(ppp),
        cls._prefetch_path_signature(cache),
        # SECTION controls the cached Entry reading order. Its resolved path
        # also changes when a canonical sidecar supersedes a migrated copy.
        (str(section_path), cls._prefetch_path_signature(section_path),
         _prefetch_section_content_digest(section_path)),
    )


def _page_prefetch_signature(self, deps: ReviewPageDeps, page: Path) -> tuple:
    project = self.parent.project
    if project is None:
        return ()
    return self._page_prefetch_signature_for(project.root, page)


def _review_prefetch_key(self, deps: ReviewPageDeps) -> tuple:
    # repr(AppSettings) intentionally includes every persisted geometry and
    # review option.  Invalidation is conservative: an unrelated setting
    # change may discard a prefetched crop, but a stale crop is never used.
    viewer_width = max(1, int(self.parent.canvas.winfo_width()))
    return (
        repr(self.parent.settings),
        round(float(self.review_zoom), 6),
        round(float(self.parent.view_scale), 6),
        viewer_width,
    )


def _take_prefetched_page(self, deps: ReviewPageDeps, index: int) -> dict | None:
    if not self.parent.project or not (0 <= index < len(self.parent.project.images)):
        return None
    with self._prefetch_lock:
        payload = self._prefetched_pages.pop(index, None)
    if payload is None:
        return None
    page = self.parent.project.images[index]
    if payload.get("project_root") != str(self.parent.project.root):
        return None
    if payload.get("signature") != self._page_prefetch_signature(page):
        return None
    if payload.get("review_key") != self._review_prefetch_key():
        return None
    return payload


def _schedule_adjacent_preload(self, deps: ReviewPageDeps) -> None:
    replace = deps.replace
    Image = deps.Image
    json = deps.json
    threading = deps.threading
    Path = deps.Path
    ocr_cache_root = deps.ocr_cache_root
    ppp_read_path_for_image = deps.ppp_read_path_for_image
    pdic_path = deps.pdic_path
    read_pdic = deps.read_pdic
    normalize_page_rgb = deps.normalize_page_rgb
    effective_page_settings = deps.effective_page_settings
    page_template_analysis_image = deps.page_template_analysis_image
    derive_geometry = deps.derive_geometry
    read_page_sections = deps.read_page_sections
    sort_entries_reading_order = deps.sort_entries_reading_order
    read_ppp = deps.read_ppp
    _review_crop_context = deps._review_crop_context
    _review_line_box = deps._review_line_box
    project = self.parent.project
    if project is None or self.parent.current_index < 0 or self.parent.image is None:
        return
    # Capture every Tk-derived value on the UI thread. The worker below
    # touches only filesystem/PIL/pure-Python geometry functions.
    settings_snapshot = replace(self.parent.settings)
    review_zoom = max(0.01, float(self.review_zoom))
    view_scale = float(self.parent.view_scale)
    viewer_width = max(1, int(self.parent.canvas.winfo_width()))
    review_key = self._review_prefetch_key()
    project_root = str(project.root)
    anchor_index = int(self.parent.current_index)
    targets = [
        i for i in (anchor_index - 1, anchor_index + 1)
        if 0 <= i < len(project.images)
    ]
    for index in targets:
        page = project.images[index]
        signature = self._page_prefetch_signature(page)
        with self._prefetch_lock:
            cached = self._prefetched_pages.get(index)
            if cached is not None and cached.get("signature") == signature and cached.get("review_key") == review_key:
                continue
            if index in self._prefetch_inflight:
                continue
            self._prefetch_inflight.add(index)

        def worker(
            page_index=index, page_path=page, expected_signature=signature,
            local_settings=settings_snapshot, local_review_zoom=review_zoom,
            local_view_scale=view_scale, local_viewer_width=viewer_width,
            local_review_key=review_key, local_project_root=project_root,
            local_ppp_path=ppp_read_path_for_image(page),
            local_anchor_index=anchor_index,
        ) -> None:
            payload = None
            try:
                with Image.open(page_path) as opened:
                    image = normalize_page_rgb(opened)
                entries = read_pdic(pdic_path(page_path))
                effective_settings = effective_page_settings(
                    local_settings, image.size, page_index,
                )
                analysis_image = page_template_analysis_image(
                    image, effective_settings, page_index,
                )
                geometry = derive_geometry(analysis_image, effective_settings)
                sections = read_page_sections(page_path)
                entries = sort_entries_reading_order(entries, geometry, sections)
                polygons = read_ppp(local_ppp_path)
                cache_path = ocr_cache_root(Path(local_project_root)) / f"{page_path.stem}.json"
                ocr_payload: dict = {}
                if cache_path.exists():
                    try:
                        loaded = json.loads(cache_path.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            ocr_payload = loaded
                    except Exception:
                        ocr_payload = {}

                review_settings, review_geometry = _review_crop_context(
                    image, local_settings, local_viewer_width, page_index
                )
                review_crops: list[Image.Image] = []
                for row, entry in enumerate(entries):
                    next_entry = entries[row + 1] if row + 1 < len(entries) else None
                    box = _review_line_box(entry, review_geometry, image, review_settings, next_entry)
                    crop = image.crop(box).convert("RGB")
                    crop = crop.resize(
                        (
                            max(1, round(crop.width * local_review_zoom)),
                            max(1, round(crop.height * local_review_zoom)),
                        ),
                        Image.Resampling.LANCZOS,
                    )
                    review_crops.append(crop)

                display_size = (
                    max(1, round(image.width * local_view_scale)),
                    max(1, round(image.height * local_view_scale)),
                )
                display_image = image.resize(display_size, Image.Resampling.LANCZOS)
                # A file rewritten while it was being prefetched is rejected
                # rather than exposing a mixed old/new page snapshot.
                if expected_signature == self._page_prefetch_signature_for(
                    Path(local_project_root), page_path,
                ):
                    payload = {
                        "project_root": local_project_root,
                        "index": page_index,
                        "signature": expected_signature,
                        "review_key": local_review_key,
                        "image": image,
                        "entries": entries,
                        "polygons": polygons,
                        "ocr_payload": ocr_payload,
                        "review_crops": review_crops,
                        "display_size": display_size,
                        "display_image": display_image,
                        "view_scale": local_view_scale,
                    }
            except Exception:
                payload = None
            finally:
                with self._prefetch_lock:
                    self._prefetch_inflight.discard(page_index)
                    if payload is not None and not self._prefetch_closed:
                        self._prefetched_pages[page_index] = payload
                        # Keep memory bounded to nearby pages even if the
                        # user navigates rapidly back and forth.
                        while len(self._prefetched_pages) > 4:
                            stale = max(
                                self._prefetched_pages,
                                key=lambda i: abs(i - local_anchor_index),
                            )
                            self._prefetched_pages.pop(stale, None)

        # Optional prefetch must not disrupt the active ReviewWindow if the
        # OS cannot start another background thread. No worker ran, so its
        # finally cleanup cannot release this index; permit the next request
        # to retry and continue launching other adjacent pages.
        try:
            threading.Thread(
                target=worker, name=f"ReviewPrefetch-{page.stem}", daemon=True
            ).start()
        except (RuntimeError, OSError):
            with self._prefetch_lock:
                self._prefetch_inflight.discard(index)


def change_page(self, deps: ReviewPageDeps, delta: int) -> None:
    if getattr(self, "_filter_rows_active", False):
        self.change_filter_batch(delta)
        return
    target = self.parent.current_index + delta
    # Commit review edits without repainting the page we are about to leave.
    # The parent is told that the current PDIC has already been saved, which
    # also prevents stale main-canvas Entry widgets from overwriting the
    # newer proofreading text during navigation.
    # A Next-page click is an explicit operator action; unlike background
    # autosave it may request informed consent to rejoin an old manual record.
    self.__dict__["_r3_navigation_explicit_save"] = True
    try:
        saved = self.save(redraw_main=False)
    finally:
        self.__dict__.pop("_r3_navigation_explicit_save", None)
    if saved is False:
        return
    preloaded = self._take_prefetched_page(target)
    self.parent.change_page(
        delta, preloaded=preloaded, current_already_saved=True, async_allowed=False
    )

