"""Pixel-exact white compositing without full-page RGBA intermediates."""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageOps

from picture_capture.preprocess.page_pixels import normalize_page_rgb


def legacy_alpha(source: Image.Image) -> Image.Image:
    with ImageOps.exif_transpose(source) as oriented:
        with oriented.convert("RGBA") as rgba, Image.new("RGBA", rgba.size, "white") as white:
            with Image.alpha_composite(white, rgba) as composed:
                return composed.convert("RGB")


def test_all_channel_and_alpha_values_match_legacy_rounding():
    pixels = np.empty((256, 256, 4), dtype=np.uint8)
    pixels[:, :, 0] = np.arange(256, dtype=np.uint8)[None, :]
    pixels[:, :, 1] = 255 - pixels[:, :, 0]
    pixels[:, :, 2] = np.roll(pixels[:, :, 0], 93, axis=1)
    pixels[:, :, 3] = np.arange(256, dtype=np.uint8)[:, None]
    with Image.fromarray(pixels) as source, legacy_alpha(source) as expected:
        with normalize_page_rgb(source) as actual:
            assert actual.mode == "RGB" and actual.size == source.size
            assert actual.tobytes() == expected.tobytes()
            assert actual.info == expected.info
        np.testing.assert_array_equal(np.asarray(source), pixels)


@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "RGB", "L"])
def test_alpha_modes_orientation_and_source_ownership(mode, orientation):
    rng = np.random.default_rng(20261014)
    with Image.fromarray(rng.integers(0, 256, (23, 31, 4), dtype=np.uint8)) as rgba:
        with rgba.convert(mode) as source:
            if mode == "P":
                source.info["transparency"] = bytes(range(256))
            elif mode == "RGB":
                source.info["transparency"] = source.getpixel((0, 0))
            elif mode == "L":
                source.info["transparency"] = source.getpixel((0, 0))
            exif = source.getexif()
            exif[274] = orientation
            source.info["exif"] = exif.tobytes()
            source.info["comment"] = b"source metadata"
            before, info, size = source.tobytes(), source.info.copy(), source.size
            with legacy_alpha(source) as expected, normalize_page_rgb(source) as actual:
                assert actual is not source and actual.size == expected.size
                assert actual.mode == expected.mode == "RGB"
                assert actual.tobytes() == expected.tobytes()
                assert actual.info == expected.info
                actual.putpixel((0, 0), (1, 2, 3))
            assert (source.tobytes(), source.info, source.size) == (before, info, size)


def test_rgba_path_avoids_redundant_convert_and_alpha_composite(monkeypatch):
    with Image.new("RGBA", (13, 11), (23, 57, 91, 173)) as source:
        with legacy_alpha(source) as expected:
            def unexpected(*args, **kwargs):
                pytest.fail("RGBA normalization allocated a redundant full-page intermediate")

            monkeypatch.setattr(Image.Image, "convert", unexpected)
            monkeypatch.setattr(Image, "alpha_composite", unexpected)
            with normalize_page_rgb(source) as actual:
                assert actual.tobytes() == expected.tobytes()


def test_alpha_paste_failure_closes_destination_and_keeps_source(monkeypatch):
    destinations = []

    def fail(self, *args, **kwargs):
        destinations.append(self)
        raise RuntimeError("synthetic paste failure")

    with Image.new("RGBA", (9, 7), (23, 57, 91, 173)) as source:
        before = source.tobytes()
        monkeypatch.setattr(Image.Image, "paste", fail)
        with pytest.raises(RuntimeError, match="synthetic paste failure"):
            normalize_page_rgb(source)
        assert source.tobytes() == before
        assert len(destinations) == 1
        with pytest.raises(ValueError):
            destinations[0].getpixel((0, 0))
