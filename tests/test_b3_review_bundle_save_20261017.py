"""R3 paired-save failure injection with synthetic data, never private scans."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from picture_capture.io.formats import pdic_path, write_pdic
from picture_capture.models import Entry
from picture_capture.persistence.project_storage import simplified_review_path_for_image
from picture_capture.proofreading.transactions import snapshot_review, _recovery_path
from picture_capture.proofreading.save_safety import protect_review_pdic_commit
from picture_capture.proofreading.review_bundle import commit_review_bundle
from picture_capture.proofreading import review_bundle as bundle


def case(tmp_path):
    page = tmp_path / "synthetic.png"
    page.write_bytes(b"synthetic-only-not-private-pixels")
    entry = Entry("old", 10, 20)
    write_pdic(pdic_path(page), [entry], 100, ("synthetic", "@", "@"))
    app = SimpleNamespace(
        current_page=page, project=SimpleNamespace(root=tmp_path, images=[page]),
        entries=[entry], image=SimpleNamespace(width=100), current_index=0,
        settings=SimpleNamespace(proofreading_event_capture=False),
        _batch_active=False, _pending_manual_override_payload=None,
        ocr_review_candidates=[], entry_editor_bindings=[],
        _manual_selection_path=lambda: tmp_path / "manual_selection.json",
        _paddle_cache_path=lambda: tmp_path / "ocr.json",
        _sort_entries_reading_order=lambda: None,
        pages_tuple=lambda: ("synthetic", "@", "@"),
        _flush_pending_manual_override=lambda: None,
        _flush_proofreading_candidate_evidence=lambda: None,
        _flush_proofreading_add_evidence=lambda: None,
        _refresh_word_fill_check_from_line_count=lambda *args, **kwargs: None,
        _update_page_row=lambda *args: None,
        status_var=SimpleNamespace(set=lambda *args: None),
    )
    vars = [SimpleNamespace(get=lambda: "new")]
    records = {"10,20": {"x": 10, "y": 20, "source_word": "old", "text": "manual", "manual": True}}
    review = SimpleNamespace(
        parent=app, _rendered_page_stem=page.stem, vars=vars,
        _filter_rows_active=False, _bound_row_entries=lambda: app.entries,
        _simplified_page_cache={page.stem: records},
        _simplified_dirty_pages={page.stem},
        _r3_simplified_source_bytes={page.stem: (
            simplified_review_path_for_image(page).resolve(), None,
        )},
        simplified_manual_flags=[True], simplified_actual_values=["manual"],
        _simplified_page_records=lambda stem: review._simplified_page_cache[stem],
    )
    def change():
        entry.word = "new"
        records["10,20"]["source_word"] = "new"
    review._commit_edits = change
    return page, entry, review


@pytest.mark.parametrize("role", ["pdic", "simplified"])
def test_failed_post_replace_rolls_back_exact_pair_and_ui(tmp_path, monkeypatch, role):
    page, entry, review = case(tmp_path)
    before = snapshot_review(review)
    assert before is not None
    original = pdic_path(page).read_bytes()
    original_publish = bundle._publish
    failed = [False]
    target = pdic_path(page) if role == "pdic" else simplified_review_path_for_image(page)
    def injected(path, data):
        original_publish(path, data)
        if path == target and not failed[0]:
            failed[0] = True
            raise OSError("injected failure after file replace")
    monkeypatch.setattr(bundle, "_publish", injected)
    with pytest.raises(OSError, match="injected failure"):
        with protect_review_pdic_commit(review):
            review._commit_edits()
            commit_review_bundle(review, before)
    assert pdic_path(page).read_bytes() == original
    assert not simplified_review_path_for_image(page).exists()
    assert entry.word == "old"
    assert review.vars[0].get() == "new"
    assert not _recovery_path(page).exists()


def test_review_bundle_success_commits_both_files(tmp_path):
    page, entry, review = case(tmp_path)
    source = snapshot_review(review)
    with protect_review_pdic_commit(review):
        review._commit_edits()
        commit_review_bundle(review, source)
    assert entry.word == "new"
    # The paired writer must still publish exactly the native bytes of
    # both ordinary writers (including Windows CRLF and UTF-8).
    from picture_capture.proofreading.simplified_review import write_records
    reference_pdic = tmp_path / "reference.pdic"
    reference_sidecar = tmp_path / "reference.json"
    write_pdic(reference_pdic, review.parent.entries, 100, review.parent.pages_tuple())
    write_records(reference_sidecar, page.stem, review._simplified_page_cache[page.stem])
    assert b"new#" in pdic_path(page).read_bytes()
    assert pdic_path(page).read_bytes() == reference_pdic.read_bytes()
    assert simplified_review_path_for_image(page).read_bytes() == reference_sidecar.read_bytes()
    assert not _recovery_path(page).exists()


def test_external_pdic_modification_blocks_and_preserves_human_bytes(tmp_path):
    page, entry, review = case(tmp_path)
    source = snapshot_review(review)
    pdic_path(page).write_bytes(b"external human data")
    with pytest.raises(RuntimeError, match="指纹"):
        with protect_review_pdic_commit(review):
            review._commit_edits()
            commit_review_bundle(review, source)
    assert pdic_path(page).read_bytes() == b"external human data"


def test_success_discards_stale_deferred_checkbox_snapshot(tmp_path):
    page, entry, review = case(tmp_path)
    review.parent._deferred_save_job = "job-1"
    review.parent._deferred_save_snapshot = ("stale",)
    review.parent._deferred_save_page = page
    cancelled = []
    review.parent.after_cancel = cancelled.append
    before = snapshot_review(review)
    with protect_review_pdic_commit(review):
        review._commit_edits()
        commit_review_bundle(review, before)
    assert cancelled == ["job-1"]
    assert review.parent._deferred_save_snapshot is None
    assert review.parent._deferred_save_page is None


def test_r2_opt_in_source_can_commit_but_undo_remains_denied(tmp_path):
    from picture_capture.ui.review_transaction_actions import capture_review_before
    page, entry, review = case(tmp_path)
    review.parent.settings.proofreading_event_capture = True
    assert snapshot_review(review) is None
    before = capture_review_before(review)
    assert before is not None
    with protect_review_pdic_commit(review):
        review._commit_edits()
        commit_review_bundle(review, before)
    assert entry.word == "new"
    assert snapshot_review(review) is None


def _seed_existing_sidecar(page, review):
    from picture_capture.proofreading.simplified_review import write_records
    path = simplified_review_path_for_image(page)
    # Reuse the exact dict owned by case()._commit_edits so pending editor
    # source-word changes are represented in the real proposal cache.
    records = review._simplified_page_cache[page.stem]
    records["10,20"]["text"] = "human edited text"
    records["10,20"]["manual"] = True
    write_records(path, page.stem, records)
    review._r3_simplified_source_bytes[page.stem] = (
        path.resolve(), path.read_bytes(),
    )
    return path


@pytest.mark.parametrize("scenario", ["same_row", "extra_row", "external_deletion"])
def test_external_human_edit_before_snapshot_never_uses_stale_review_cache(
    tmp_path, scenario,
):
    """Late disk snapshot must NOT legitimize stale ReviewWindow cached rows."""
    from picture_capture.proofreading.simplified_review import read_records, write_records
    page, entry, review = case(tmp_path)
    path = _seed_existing_sidecar(page, review)
    old_pdic = pdic_path(page).read_bytes()
    if scenario == "external_deletion":
        path.unlink()
        foreign = None
    else:
        changed = read_records(path)
        if scenario == "same_row":
            changed["10,20"]["text"] = "new external manual text"
        else:
            changed["50,60"] = {
                "x": 50, "y": 60, "source_word": "foreign",
                "text": "another person's note", "manual": True,
            }
        write_records(path, page.stem, changed)
        foreign = path.read_bytes()
    source = snapshot_review(review)  # snapshot is LATER than external edit
    assert source is not None
    assert source.simplified_bytes == foreign
    with pytest.raises(RuntimeError, match="缓存来源"):
        with protect_review_pdic_commit(review):
            review._commit_edits()
            commit_review_bundle(review, source)
    assert pdic_path(page).read_bytes() == old_pdic
    assert (path.read_bytes() if path.exists() else None) == foreign
    assert entry.word == "old"
    assert not _recovery_path(page).exists()


@pytest.mark.parametrize("bad", [
    "duplicate_coordinate", "unknown_entry_field", "unknown_top_field",
    "missing_entry_field", "bool_coordinate", "string_coordinate",
    "duplicate_json_member", "nan_literal", "wrong_page",
])
def test_unowned_human_sidecar_semantics_refuse_both_bundle_and_direct_save(
    tmp_path, bad,
):
    """Display-normalized records cannot erase unparseable/ambiguous human data."""
    import json
    from picture_capture.proofreading.simplified_review import (
        guarded_write_records, read_records,
    )
    page, entry, review = case(tmp_path)
    path = _seed_existing_sidecar(page, review)
    doc = json.loads(path.read_text("utf-8"))
    row = doc["entries"][0]
    if bad == "duplicate_coordinate":
        doc["entries"].append(dict(row, text="other human edit"))
    elif bad == "unknown_entry_field":
        row["human_comment"] = "DO NOT LOSE"
    elif bad == "unknown_top_field":
        doc["manual_note"] = "DO NOT LOSE"
    elif bad == "missing_entry_field":
        del row["manual"]
    elif bad == "bool_coordinate":
        row["x"] = True
    elif bad == "string_coordinate":
        row["x"] = "10"
    elif bad == "wrong_page":
        doc["page"] = "another-page"
    if bad == "duplicate_json_member":
        raw = path.read_bytes().replace(b'"page":', b'"page":"shadow", "page":', 1)
    elif bad == "nan_literal":
        raw = path.read_bytes().replace(b'"format_version": 1', b'"format_version": NaN')
    else:
        raw = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    path.write_bytes(raw)
    # UI display reader is intentionally permissive; it may already have
    # discarded unknown fields. Pin still matches bytes, so semantic guard is
    # necessary in addition to version pinning.
    review._simplified_page_cache[page.stem] = read_records(path)
    review._r3_simplified_source_bytes[page.stem] = (path.resolve(), raw)
    original_pdic = pdic_path(page).read_bytes()
    snapshot = snapshot_review(review)
    assert snapshot is not None
    with pytest.raises(RuntimeError, match="简体人工"):
        with protect_review_pdic_commit(review):
            review._commit_edits()
            commit_review_bundle(review, snapshot)
    assert pdic_path(page).read_bytes() == original_pdic
    assert path.read_bytes() == raw
    assert entry.word == "old"
    assert not _recovery_path(page).exists()
    with pytest.raises(RuntimeError, match="简体人工"):
        guarded_write_records(page, path, page.stem, read_records(path), raw)
    assert pdic_path(page).read_bytes() == original_pdic
    assert path.read_bytes() == raw
    assert not _recovery_path(page).exists()


def test_direct_simplified_save_binds_to_captured_pdic_not_transient_reread(tmp_path, monkeypatch):
    from picture_capture.io import formats
    from picture_capture.proofreading.simplified_review import guarded_write_records

    page, entry, review = case(tmp_path)
    path = simplified_review_path_for_image(page)
    pdic = pdic_path(page)
    original = pdic.read_bytes()
    transient = original.replace(b"old#", b"foreign#", 1)
    assert transient != original
    original_reader = formats.read_pdic

    def transient_reader(filename):
        # A separately reopened file can be a different version even if
        # the following readback sees the original bytes again.
        pdic.write_bytes(transient)
        try:
            return original_reader(filename)
        finally:
            pdic.write_bytes(original)

    monkeypatch.setattr(formats, "read_pdic", transient_reader)
    records = {"10,20": {
        "x": 10, "y": 20, "source_word": "foreign",
        "text": "人工校对", "manual": True,
    }}
    with pytest.raises(RuntimeError, match="来源词条"):
        guarded_write_records(page, path, page.stem, records, None)
    assert pdic.read_bytes() == original
    assert not path.exists()
    assert not _recovery_path(page).exists()


def test_healthy_existing_human_sidecar_and_matching_pin_commits_without_loss(tmp_path):
    from picture_capture.proofreading.simplified_review import (
        guarded_write_records, read_records, write_records,
    )
    page, entry, review = case(tmp_path)
    path = _seed_existing_sidecar(page, review)
    before = read_records(path)
    old_bytes = path.read_bytes()
    source = snapshot_review(review)
    assert source is not None and source.simplified_bytes == old_bytes
    with protect_review_pdic_commit(review):
        review._commit_edits()
        commit_review_bundle(review, source)
    updated = read_records(path)
    assert updated["10,20"]["text"] == before["10,20"]["text"]
    assert updated["10,20"]["manual"] is True
    assert updated["10,20"]["source_word"] == "new"
    assert b"new#" in pdic_path(page).read_bytes()
    assert review._r3_simplified_source_bytes[page.stem] == (
        path.resolve(), path.read_bytes(),
    )
    assert not _recovery_path(page).exists()
    # The direct-save built-in and custom writer paths must preserve exact
    # native bytes and human text, including unchanged saves.
    updated["10,20"]["text"] = "人工简体𠀀"
    expected = path.read_bytes()
    reference = tmp_path / "direct-reference.json"
    write_records(reference, page.stem, updated)
    direct = guarded_write_records(page, path, page.stem, updated, expected,
                                   writer=write_records)
    assert direct == reference.read_bytes() == path.read_bytes()
    assert read_records(path)["10,20"]["text"] == "人工简体𠀀"
    calls = []
    def custom_writer(proposal, stem, records):
        calls.append(proposal)
        write_records(proposal, stem, records)
    mtime = path.stat().st_mtime_ns
    assert guarded_write_records(page, path, page.stem, updated, direct,
                                 writer=custom_writer) == direct
    assert len(calls) == 1 and calls[0] != path
    assert path.stat().st_mtime_ns == mtime
    assert not _recovery_path(page).exists()



def test_missing_pin_does_not_allow_a_prepopulated_legacy_cache_to_be_saved(tmp_path):
    page, entry, review = case(tmp_path)
    path = _seed_existing_sidecar(page, review)
    before = path.read_bytes()
    review._r3_simplified_source_bytes.clear()
    snapshot = snapshot_review(review)
    with pytest.raises(RuntimeError, match="缓存来源"):
        with protect_review_pdic_commit(review):
            review._commit_edits()
            commit_review_bundle(review, snapshot)
    assert entry.word == "old"
    assert path.read_bytes() == before
    assert not _recovery_path(page).exists()


@pytest.mark.parametrize("existing_sidecar", [False, True])
@pytest.mark.parametrize("manual", [False, True])
def test_live_review_word_rename_rebases_simplified_source_and_commits_pdic(
    tmp_path, existing_sidecar, manual,
):
    """Use the REAL production editor commit; not the fixture's pre-rebased stub.

    A normal headword rename must be allowed to move the matching companion
    record's source_word with the paired R3 bundle. The old on-disk sidecar
    is independently verified against the OLD PDIC before any publication.
    """
    from picture_capture.proofreading.main_editor_sync import commit_proofread_entries
    from picture_capture.proofreading.simplified_review import entry_key, read_records
    from picture_capture.ui import review_simplified_workflow as simpl_workflow

    page, entry, review = case(tmp_path)
    sidecar = simplified_review_path_for_image(page)
    record = review._simplified_page_cache[page.stem]["10,20"]
    record["manual"] = manual
    record["text"] = "human-locked" if manual else "auto-old"
    if existing_sidecar:
        _seed_existing_sidecar(page, review)
        # The existing sidecar has authentic pre-edit ownership.
        assert read_records(sidecar)["10,20"]["source_word"] == "old"
    review.row_entries = [entry]
    review.simplified_vars = [SimpleNamespace(get=lambda: record["text"])]
    review._simplified_display_from_value = (
        lambda word, text, is_manual: text
    )
    review._capture_simplified_edits = lambda stem: simpl_workflow._capture_simplified_edits(
        review, SimpleNamespace(simplified_entry_key=entry_key), stem,
    )
    review._commit_edits = lambda: commit_proofread_entries(review)
    before = snapshot_review(review)
    assert before is not None
    with protect_review_pdic_commit(review):
        review._commit_edits()
        commit_review_bundle(review, before)
    assert entry.word == "new"
    assert read_records(sidecar)["10,20"]["source_word"] == "new"
    assert read_records(sidecar)["10,20"]["text"] == (
        "human edited text" if existing_sidecar else ("human-locked" if manual else "auto-old")
    )
    assert pdic_path(page).read_bytes().startswith(b"new#")
    assert not _recovery_path(page).exists()


def test_live_review_rename_refuses_stale_companion_owner_before_pdic_mutation(tmp_path):
    """Do not relabel a different human correction at a coincident XY."""
    from picture_capture.proofreading.main_editor_sync import commit_proofread_entries
    from picture_capture.proofreading.simplified_review import entry_key
    from picture_capture.ui import review_simplified_workflow as simpl_workflow

    page, entry, review = case(tmp_path)
    record = review._simplified_page_cache[page.stem]["10,20"]
    record["source_word"] = "foreign-owner"
    review.row_entries = [entry]
    review.simplified_vars = [SimpleNamespace(get=lambda: "human")]
    review._simplified_display_from_value = lambda w, v, m: v
    review._capture_simplified_edits = lambda stem: simpl_workflow._capture_simplified_edits(
        review, SimpleNamespace(simplified_entry_key=entry_key), stem,
    )
    original_pdic = pdic_path(page).read_bytes()
    with pytest.raises(RuntimeError, match="(来源|原词|归属|简体)"):
        commit_proofread_entries(review)
    assert pdic_path(page).read_bytes() == original_pdic
    assert entry.word == "old"
    assert record["source_word"] == "foreign-owner"


def test_review_bridge_repairs_preexisting_main_focusout_model_ahead(tmp_path):
    """A main FocusOut may have changed Entry.word BEFORE PDIC publication.

    Exact disk old-word ownership allows staging that newer value in the
    Review editor and temporarily restoring the model to its saved baseline
    so R3 snapshot_review can authorize the paired commit. No disk write here.
    """
    from picture_capture.proofreading.main_editor_sync import bridge_main_canvas_text_into_review
    page, entry, review = case(tmp_path)
    class V:
        def __init__(self, value):
            self.value = value
        def get(self):
            return self.value
        def set(self, value):
            self.value = value
    review.vars = [V("old")]
    widget = V("main-focusout-new")
    entry.word = "main-focusout-new"
    review.parent.entry_editor_bindings = [(widget, entry)]
    assert bridge_main_canvas_text_into_review(review) == 1
    assert review.vars[0].get() == "main-focusout-new"
    assert widget.get() == "main-focusout-new"
    assert entry.word == "old"
    assert [e.word for e in __import__(
        "picture_capture.io.formats", fromlist=["read_pdic"]
    ).read_pdic(pdic_path(page))] == ["old"]


def test_review_bridge_refuses_two_divergent_texts_after_main_model_ahead(tmp_path):
    """An old disk baseline is not permission to discard a review correction."""
    from picture_capture.proofreading.main_editor_sync import bridge_main_canvas_text_into_review
    page, entry, review = case(tmp_path)
    class V:
        def __init__(self, value):
            self.value = value
        def get(self):
            return self.value
        def set(self, value):
            self.value = value
    review.vars = [V("review-new")]
    entry.word = "main-new"
    widget = V("main-new")
    review.parent.entry_editor_bindings = [(widget, entry)]
    with pytest.raises(RuntimeError, match="(冲突|同时|不同|来源)"):
        bridge_main_canvas_text_into_review(review)
    assert entry.word == "main-new"
    assert widget.get() == "main-new"
    assert review.vars[0].get() == "review-new"
    assert b"old#" in pdic_path(page).read_bytes()


class _EditableText:
    def __init__(self, text):
        self.text = text
    def get(self):
        return self.text
    def set(self, value):
        self.text = value
    def delete(self, *_args):
        self.text = ""
    def insert(self, _pos, value):
        self.text = value


def _real_r3_two_view_fixture(tmp_path):
    """Exercise production page lifecycle + editor + R3 paired file writer."""
    from picture_capture.proofreading.main_editor_sync import commit_proofread_entries
    from picture_capture.proofreading.simplified_review import entry_key
    from picture_capture.ui import review_page_lifecycle, review_simplified_workflow

    page, entry, review = case(tmp_path)
    app = review.parent
    app.settings.review_zoom_percent = 100
    app.settings.to_json = lambda *_a: None
    app._foreground_batch_state = lambda *_a: "idle"
    app._claim_page_for_manual_edit = lambda: True
    app.entry_editor_bindings = []
    app.review_window = review
    app.redraw = lambda: None
    review.winfo_exists = lambda: True
    review.vars = [_EditableText("old")]
    review.row_entries = [entry]
    review.simplified_vars = [_EditableText("manual")]
    review._simplified_display_from_value = lambda word, value, manual: value
    review._capture_simplified_edits = lambda stem: review_simplified_workflow._capture_simplified_edits(
        review, SimpleNamespace(simplified_entry_key=entry_key), stem,
    )
    review._commit_edits = lambda: commit_proofread_entries(review)
    review._review_evidence_before_save = lambda: None
    review._review_evidence_after_save = lambda _before: None
    review._stored_review_zoom_percent = lambda: 100
    deps = SimpleNamespace(settings_path=lambda root: root / "project-settings.json")
    review.save = lambda **kwargs: review_page_lifecycle.save(review, deps, **kwargs)
    return page, entry, review, app


def test_real_r3_save_click_commits_both_original_and_simplified(tmp_path):
    from picture_capture.proofreading.simplified_review import read_records
    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    review.vars[0].set("校对界面人工新词")
    assert review.save(redraw_main=False) is True
    assert entry.word == "校对界面人工新词"
    assert "校对界面人工新词" in pdic_path(page).read_text(encoding="utf-8")
    row = read_records(simplified_review_path_for_image(page))["10,20"]
    assert row["source_word"] == "校对界面人工新词"
    assert row["text"] == "manual"
    assert not _recovery_path(page).exists()


@pytest.mark.parametrize("audit_text", ["[]", "null", '"not an object"', "42", "{", None])
def test_optional_ocr_snapshot_cannot_block_review_save(tmp_path, audit_text):
    from hashlib import sha256

    from picture_capture.io.formats import read_pdic
    from picture_capture.ocr.final_decisions import final_decisions_path
    from picture_capture.proofreading.simplified_review import read_records
    from picture_capture.ui import review_page_lifecycle

    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    app.settings.proofreading_event_capture = True
    cache = app._paddle_cache_path()
    cache.write_text('{"signature":"synthetic"}', encoding="utf-8")
    audit = final_decisions_path(cache)
    if audit_text is not None:
        audit.write_text(audit_text, encoding="utf-8")
    before_image = sha256(page.read_bytes()).hexdigest()
    before_cache = cache.read_bytes()
    deps = SimpleNamespace(pdic_path=pdic_path, read_pdic=read_pdic)
    # Exercise the production pre-save evidence reader rather than the
    # fixture's default no-op. Journal publication is a separate contract.
    review._review_evidence_before_save = lambda: review_page_lifecycle._review_evidence_before_save(review, deps)
    review.vars[0].set("human correction")
    assert review.save(redraw_main=False) is True
    assert entry.word == "human correction"
    assert read_pdic(pdic_path(page))[0].word == "human correction"
    record = read_records(simplified_review_path_for_image(page))["10,20"]
    assert record["source_word"] == "human correction"
    assert record["text"] == "manual"
    assert not review._simplified_dirty_pages
    assert not review._r3_autosave_unconfirmed
    assert review._review_evidence_source_fingerprints is None
    assert sha256(page.read_bytes()).hexdigest() == before_image
    assert cache.read_bytes() == before_cache
    assert not _recovery_path(page).exists()
    if audit_text is None:
        assert not audit.exists()
    else:
        assert audit.read_text(encoding="utf-8") == audit_text


@pytest.mark.parametrize("capture_enabled, notice_case, autosave", [
    (False, "normal", False), (True, "normal", False),
    (False, "auxiliary_warning", False), (False, "dead_status_widget", False),
    (False, "dead_bundle_status", False), (False, "dead_bundle_status", True),
    (True, "evidence_failure", True), (False, "history_failure", False),
    (False, "zoom_failure", True),
])
def test_optional_history_fingerprint_failure_does_not_block_real_save(tmp_path, monkeypatch, capture_enabled, notice_case, autosave):
    from hashlib import sha256

    from picture_capture.io.formats import read_pdic
    from picture_capture.proofreading import transactions as tx
    from picture_capture.proofreading.candidate_history import CandidateReviewHistory
    from picture_capture.proofreading.simplified_review import read_records
    from picture_capture.ui import review_transaction_actions as actions

    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    review.vars[0].set("saved before diagnostic failure")
    assert review.save(redraw_main=False) is True
    assert review._r3_saved_edit_history.undo_stack
    image_sha = sha256(page.read_bytes()).hexdigest()
    cache = app._paddle_cache_path()
    cache.write_bytes(b'{"signature":"synthetic"}')
    cache_before = cache.read_bytes()
    calls = []

    class BrokenHistoryCandidate(dict):
        def __repr__(self):
            calls.append("repr")
            raise RuntimeError("unavailable optional replay witness")

    app.ocr_review_candidates = [BrokenHistoryCandidate(candidate_id="diagnostic")]
    app.settings.proofreading_event_capture = capture_enabled
    before = actions.capture_review_before(review)
    assert before is not None and not before.history_complete
    assert before.ocr_bytes == cache_before
    assert before.image_sha == image_sha
    assert calls == ([] if capture_enabled else ["repr"])
    assert tx.snapshot_review(review) is None

    real_capture = actions.snapshot_review
    captures = []
    def counted_capture(*args, **kwargs):
        captures.append(kwargs)
        return real_capture(*args, **kwargs)
    monkeypatch.setattr(actions, "snapshot_review", counted_capture)
    from tkinter import TclError
    notices = []

    def track_notice(message):
        notices.append(message)
        if (notice_case == "dead_status_widget" and "撤销历史无法确认" in message
                or notice_case == "dead_bundle_status" and "附属状态刷新失败" in message):
            raise TclError("synthetic destroyed status widget")

    app.status_var.set = track_notice
    if notice_case in ("auxiliary_warning", "dead_bundle_status"):
        def fail_auxiliary():
            if notice_case == "dead_bundle_status":
                raise TclError("synthetic destroyed page row")
            raise OSError("synthetic auxiliary refresh failure")
        app._flush_proofreading_candidate_evidence = fail_auxiliary
    elif notice_case in ("evidence_failure", "history_failure", "zoom_failure"):
        def fail_optional(*_args):
            raise RuntimeError("synthetic post-commit optional failure")
        if notice_case == "evidence_failure":
            review._review_evidence_after_save = fail_optional
        elif notice_case == "history_failure":
            monkeypatch.setattr(actions, "record_review_after", fail_optional)
        else:
            review._stored_review_zoom_percent = fail_optional

    review.vars[0].set("saved without optional history")
    if autosave:
        from picture_capture.ui import review_page_lifecycle
        assert review_page_lifecycle.autosave_commit(review, SimpleNamespace()) is True
    else:
        assert review.save(redraw_main=False) is True
    assert len(captures) == 1  # no unusable post-save replay snapshot
    if notice_case in ("auxiliary_warning", "dead_bundle_status"):
        assert any("附属状态刷新失败" in message for message in notices)
        assert not any("撤销历史无法确认" in message for message in notices)
    elif notice_case == "evidence_failure":
        assert any("校对操作日志写入失败" in message for message in notices)
    elif not capture_enabled:
        assert any("撤销历史无法确认" in message for message in notices)
    assert entry.word == "saved without optional history"
    assert read_pdic(pdic_path(page))[0].word == entry.word
    assert read_records(simplified_review_path_for_image(page))["10,20"]["source_word"] == entry.word
    history = getattr(review, "_r3_saved_edit_history", None)
    if notice_case == "history_failure":
        assert history is None
    else:
        assert history is not None
        assert not history.undo_stack and not history.redo_stack
    assert not review._r3_autosave_unconfirmed
    assert not getattr(app, "_deferred_save_uncertain", False)
    assert not review._simplified_dirty_pages
    assert not _recovery_path(page).exists()
    assert sha256(page.read_bytes()).hexdigest() == image_sha
    assert cache.read_bytes() == cache_before
    assert not CandidateReviewHistory().record(before, before)


def test_incomplete_history_does_not_authorize_source_conflict(tmp_path):
    from picture_capture.ui.review_transaction_actions import capture_review_before

    page, entry, review = case(tmp_path)
    review.parent.settings.proofreading_event_capture = True
    source = capture_review_before(review)
    assert source is not None and not source.history_complete
    pdic_path(page).write_bytes(b"foreign human PDIC")
    with pytest.raises(RuntimeError, match="指纹"):
        with protect_review_pdic_commit(review):
            review._commit_edits()
            commit_review_bundle(review, source)
    assert pdic_path(page).read_bytes() == b"foreign human PDIC"
    assert entry.word == "old"
    assert review.vars[0].get() == "new"


def test_real_main_save_click_with_open_review_uses_paired_r3_transaction(tmp_path):
    from picture_capture.ui import main_pdic_persistence
    from picture_capture.proofreading.simplified_review import read_records
    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    widget = _EditableText("主界面输入但尚未提交")
    app.entry_editor_bindings = [(widget, entry)]
    main_pdic_persistence.save_pdic(app, deps={
        "tk": SimpleNamespace(TclError=RuntimeError),
        "pdic_path": pdic_path,
        "write_pdic": lambda *_a: pytest.fail("unpaired main file writer must not run"),
    })
    assert entry.word == widget.get()
    assert review.vars[0].get() == widget.get()
    assert widget.get() in pdic_path(page).read_text(encoding="utf-8")
    assert read_records(simplified_review_path_for_image(page))["10,20"]["source_word"] == widget.get()
    assert not _recovery_path(page).exists()


def test_real_save_reopens_old_focusout_model_without_losing_main_input(tmp_path):
    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    entry.word = "旧版已FocusOut尚未落盘"
    widget = _EditableText(entry.word)
    app.entry_editor_bindings = [(widget, entry)]
    assert review.save(redraw_main=False) is True
    assert entry.word == widget.get()
    assert widget.get() in pdic_path(page).read_text(encoding="utf-8")
    assert not _recovery_path(page).exists()


def test_real_r3_conflicting_windows_refuse_and_preserve_both_inputs(tmp_path):
    page, entry, review, app = _real_r3_two_view_fixture(tmp_path)
    review.vars[0].set("校对界面不同版本")
    widget = _EditableText("主界面不同版本")
    app.entry_editor_bindings = [(widget, entry)]
    before = pdic_path(page).read_bytes()
    assert review.save(redraw_main=False) is False
    assert entry.word == "old"
    assert review.vars[0].get() == "校对界面不同版本"
    assert widget.get() == "主界面不同版本"
    assert pdic_path(page).read_bytes() == before
    assert not _recovery_path(page).exists()


def _lifecycle_widget_case(tmp_path):
    import tkinter as tk
    from picture_capture.proofreading.main_editor_sync import commit_proofread_entries
    from picture_capture.proofreading.simplified_review import entry_key
    from picture_capture.ui import review_simplified_workflow

    page, entry, review = case(tmp_path)
    app = review.parent
    app._foreground_batch_state = lambda _index: "idle"
    app.settings.to_json = lambda _path: None
    review._review_evidence_before_save = lambda: None
    review._review_evidence_after_save = lambda _evidence: None
    review._stored_review_zoom_percent = lambda: 100
    simplified_deps = SimpleNamespace(simplified_entry_key=entry_key)
    review._capture_simplified_edits = lambda stem: review_simplified_workflow._capture_simplified_edits(
        review, simplified_deps, stem,
    )
    review._simplified_display_from_value = lambda original, actual, manual: actual or original
    review._commit_edits = lambda: commit_proofread_entries(review)
    review.row_entries = [entry]
    review._bound_row_entries = lambda: list(review.row_entries)
    tcl = tk.Tcl()
    review.vars = [tk.StringVar(master=tcl, value="new")]
    review.simplified_vars = [tk.StringVar(master=tcl, value="manual")]
    deps = SimpleNamespace(settings_path=lambda root: root / "synthetic-settings.json")
    return page, entry, review, tcl, deps


def test_verified_prepublication_failure_can_retry_after_tk_rebind(tmp_path, monkeypatch):
    import tkinter as tk
    from picture_capture.io.formats import read_pdic
    from picture_capture.proofreading.simplified_review import read_records
    from picture_capture.ui import review_page_lifecycle

    page, entry, review, tcl, deps = _lifecycle_widget_case(tmp_path)
    app = review.parent
    old_pdic = pdic_path(page).read_bytes()
    real_publish = bundle._publish

    def refuse(_path, _data):
        raise OSError("synthetic pre-publication write failure")

    with monkeypatch.context() as failed_write:
        failed_write.setattr(bundle, "_publish", refuse)
        assert review_page_lifecycle.save(review, deps, redraw_main=False) is False
    assert not getattr(app, "_deferred_save_uncertain", False)
    assert getattr(review, "_r3_autosave_unconfirmed", False) is True
    assert review.vars[0].get() == "new" and entry.word == "old"
    assert pdic_path(page).read_bytes() == old_pdic
    assert not _recovery_path(page).exists()

    review.vars = [tk.StringVar(master=tcl, value="new")]
    review.simplified_vars = [tk.StringVar(master=tcl, value="manual")]
    assert bundle._publish is real_publish
    assert review_page_lifecycle.save(review, deps, redraw_main=False) is True
    assert review._r3_autosave_unconfirmed is False
    assert [(row.word, row.x, row.y) for row in read_pdic(pdic_path(page))] == [("new", 10, 20)]
    records = read_records(simplified_review_path_for_image(page))
    assert records["10,20"]["source_word"] == "new"
    assert records["10,20"]["text"] == "manual"
    assert not _recovery_path(page).exists()


def test_idle_save_refuses_until_simplified_editor_rebind_is_complete(tmp_path):
    from picture_capture.io.formats import read_pdic
    from picture_capture.proofreading.simplified_review import read_records
    from picture_capture.ui import review_page_lifecycle

    page, row, review, _tcl, deps = _lifecycle_widget_case(tmp_path)
    review.simplified_vars[0].set("latest manual correction")
    review.simplified_manual_flags.clear()
    original = pdic_path(page).read_bytes()
    sidecar = simplified_review_path_for_image(page)
    assert review_page_lifecycle.save(review, deps, redraw_main=False) is False
    assert getattr(review, "_r3_autosave_unconfirmed", False) is True
    assert row.word == "old" and pdic_path(page).read_bytes() == original
    assert not sidecar.exists()
    assert review.simplified_vars[0].get() == "latest manual correction"

    review.simplified_manual_flags[:] = [True]
    assert review_page_lifecycle.save(review, deps, redraw_main=False) is True
    assert not review._r3_autosave_unconfirmed
    assert read_pdic(pdic_path(page))[0].word == "new"
    assert read_records(sidecar)["10,20"]["text"] == "latest manual correction"
