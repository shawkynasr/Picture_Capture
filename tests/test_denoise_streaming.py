"""Exact full-page denoising parity and bounded window lifetime."""
from __future__ import annotations

from dataclasses import asdict
import weakref

import numpy as np
import pytest

from picture_capture.preprocess import adaptive_denoise as denoise


@pytest.mark.parametrize('shape', [(1, 1), (1, 29), (29, 1), (17, 23), (67, 53)])
def test_streaming_matches_independent_window_counts(shape):
    rng = np.random.default_rng(20261014)
    for density in (0.01, 0.05, 0.3, 1.0):
        ink = rng.random(shape) < density
        ink[0, 0] = True
        ink = ink[:, ::-1]
        before = ink.copy()
        local5, local11, vertical, horizontal, local17 = (
            denoise._box_sum(ink, y, x) for y, x in ((2, 2), (5, 5), (6, 0), (0, 6), (8, 8))
        )
        sparse_ratio = float(np.count_nonzero(ink & (local5 <= 5) & (local11 <= 10))) / np.count_nonzero(ink)
        auto_scale = next(value for threshold, value in ((.080, 1.60), (.045, 1.40), (.025, 1.22), (.012, 1.08), (0, .92))
                     if sparse_ratio >= threshold)
        # All strengths used the same seeded mask and reference counts.
        for strength in ('weak', 'auto', 'strong'):
            scale = auto_scale
            if strength == 'weak':
                scale = max(.65, scale * .70)
            elif strength == 'strong':
                scale = max(1.45, scale * 1.35)
            l5 = max(2, min(8, round(3.0 * scale)))
            l11 = max(3, min(15, round(5.0 * scale)))
            direction = max(2, min(6, round(2.2 * scale)))
            near = {'weak': 10, 'auto': 12, 'strong': 18}[strength]
            candidate = ink & (local5 <= l5) & (local11 <= l11) & (vertical <= direction) & (horizontal <= direction)
            expected = candidate & (local17 < near)
            actual, profile = denoise.adaptive_speck_remove_mask(ink, strength=strength)
            np.testing.assert_array_equal(actual, expected, err_msg=f"{shape=}, {density=}, {strength=}")
            np.testing.assert_array_equal(ink, before, err_msg=f"{shape=}, {density=}, {strength=}")
            assert asdict(profile) == dict(requested=strength, effective_scale=scale,
                                          ink_pixels=int(np.count_nonzero(ink)), sparse_ratio=sparse_ratio,
                                          local5_limit=l5, local11_limit=l11, directional_limit=direction,
                                          near_text_limit=near, candidate_pixels=int(np.count_nonzero(candidate)),
                                          removed_pixels=int(np.count_nonzero(expected))), (shape, density, strength)


def test_windows_released_before_next_directional_window(monkeypatch):
    original = denoise._iter_box_sums
    seen = []

    def observe(*args):
        for array in original(*args):
            if len(seen) >= 2:
                assert all(ref() is None for ref in seen[:-1])
            seen.append(weakref.ref(array))
            yield array
            del array

    monkeypatch.setattr(denoise, '_iter_box_sums', observe)
    ink = np.eye(80, dtype=bool)
    denoise.adaptive_speck_remove_mask(ink)
    assert len(seen) == 5
    assert all(ref() is None for ref in seen)


@pytest.mark.parametrize('shape', [(0, 0), (0, 5), (5, 0), (10, 20)])
def test_empty_and_disabled_paths_do_not_allocate_integral(monkeypatch, shape):
    def unexpected(*args):
        pytest.fail('unnecessary integral image')
    monkeypatch.setattr(denoise, '_iter_box_sums', unexpected)
    for ink, strength in ((np.zeros(shape, dtype=bool), 'auto'), (np.ones(shape, dtype=bool), 'off')):
        result, profile = denoise.adaptive_speck_remove_mask(ink, strength=strength)
        assert result.shape == shape and result.dtype == np.bool_ and not result.any()
        assert profile.removed_pixels == profile.candidate_pixels == 0


def test_shared_box_sums_match_individual_zero_padded_sums() -> None:
    rng = np.random.default_rng(20261008)
    radii = ((2, 2), (5, 5), (6, 0), (0, 6), (8, 8))

    for shape, probability in (
        ((1, 1), 1.0),
        ((7, 11), 0.2),
        ((31, 37), 0.05),
        ((64, 48), 0.65),
    ):
        mask = rng.random(shape) < probability
        shared = denoise._box_sums(mask, radii)

        assert len(shared) == len(radii)
        for actual, (radius_y, radius_x) in zip(shared, radii):
            expected = denoise._box_sum(mask, radius_y, radius_x)
            np.testing.assert_array_equal(actual, expected)


def test_shared_box_sums_accepts_empty_radius_list() -> None:
    mask = np.zeros((5, 7), dtype=bool)
    assert denoise._box_sums(mask, ()) == ()
