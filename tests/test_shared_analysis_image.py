from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from picture_capture.preprocess.analysis_image import build_analysis_image


def _pixel(image: Image.Image, x: int, y: int) -> tuple[int, int, int]:
    value = np.asarray(image, dtype=np.uint8)[y, x]
    return tuple(int(v) for v in value)


def test_shared_analysis_image_removes_truly_isolated_speck() -> None:
    image = Image.new("RGB", (80, 60), "white")
    image.putpixel((8, 8), (0, 0, 0))

    cleaned = build_analysis_image(image)

    assert cleaned.size == image.size
    assert _pixel(cleaned, 8, 8) == (255, 255, 255)


def test_shared_analysis_image_preserves_thin_vertical_rule() -> None:
    image = Image.new("RGB", (80, 60), "white")
    draw = ImageDraw.Draw(image)
    draw.line((15, 5, 15, 50), fill="black", width=1)

    cleaned = build_analysis_image(image)

    assert _pixel(cleaned, 15, 25) == (0, 0, 0)
    assert _pixel(cleaned, 15, 10) == (0, 0, 0)


def test_shared_analysis_image_preserves_thin_horizontal_rule() -> None:
    image = Image.new("RGB", (80, 60), "white")
    draw = ImageDraw.Draw(image)
    draw.line((5, 25, 70, 25), fill="black", width=1)

    cleaned = build_analysis_image(image)

    assert _pixel(cleaned, 20, 25) == (0, 0, 0)
    assert _pixel(cleaned, 60, 25) == (0, 0, 0)


def test_shared_analysis_image_preserves_detached_mark_near_glyph() -> None:
    image = Image.new("RGB", (80, 60), "white")
    draw = ImageDraw.Draw(image)
    # A simple synthetic stem plus a detached accent/dot close enough to be part
    # of the same printed character neighborhood.
    draw.rectangle((30, 24, 32, 42), fill="black")
    draw.rectangle((30, 18, 31, 19), fill="black")

    cleaned = build_analysis_image(image)

    assert _pixel(cleaned, 30, 18) == (0, 0, 0)
    assert _pixel(cleaned, 31, 19) == (0, 0, 0)


def test_shared_analysis_image_does_not_change_coordinates_or_source() -> None:
    image = Image.new("RGB", (51, 73), "white")
    image.putpixel((4, 6), (0, 0, 0))
    before = image.copy()

    cleaned = build_analysis_image(image)

    assert cleaned.size == (51, 73)
    assert np.array_equal(np.asarray(image), np.asarray(before))


def test_shared_analysis_whitening_matches_numpy_and_drops_exif_only_on_removal():
    from dataclasses import asdict
    from types import SimpleNamespace

    from PIL import ImageOps
    from picture_capture.preprocess.adaptive_denoise import adaptive_speck_remove_mask
    from picture_capture.preprocess.analysis_image import normalize_page_rgb, _generic_analysis_ink

    for mode in ("RGB", "RGBA", "L", "LA", "P", "1"):
        for orientation in (1, 6):
            with Image.new("RGB", (81, 63), (245, 248, 240)) as base:
                draw = ImageDraw.Draw(base)
                draw.point((5, 5), fill=(0, 10, 20))
                draw.line((40, 10, 40, 50), fill="black", width=1)
                image = base.convert(mode)
            with image:
                exif = image.getexif()
                exif[274] = orientation
                exif[270] = "scan description"
                image.info["exif"] = exif.tobytes()
                image.info["custom"] = "original"
                before = image.tobytes()
                original_info = image.info.copy()
                with normalize_page_rgb(image) as normalized:
                    with ImageOps.grayscale(normalized) as gray:
                        ink = _generic_analysis_ink(gray)
                    for strength in ("off", "auto"):
                        remove, profile = adaptive_speck_remove_mask(ink, strength=strength)
                        assert bool(np.any(remove)) == (strength == "auto")
                        expected = np.asarray(normalized).copy()
                        expected[remove] = 255
                        settings = SimpleNamespace(analysis_denoise_strength=strength)
                        with build_analysis_image(image, settings) as cleaned:
                            assert cleaned is not image
                            assert cleaned.mode == "RGB" and cleaned.size == normalized.size
                            assert np.array_equal(np.asarray(cleaned), expected)
                            expected_info = {} if strength == "auto" else normalized.info.copy()
                            expected_info["analysis_denoise_profile"] = asdict(profile)
                            expected_info["_picture_capture_analysis_strength"] = strength
                            assert cleaned.info == expected_info
                            assert dict(cleaned.getexif()) == (
                                {} if strength == "auto" else dict(normalized.getexif())
                            )
                        assert image.tobytes() == before
                        assert image.info == original_info
