"""Synthetic full-resolution analysis benchmark; no real project or model access."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import time
from types import SimpleNamespace

import numpy as np
from PIL import Image, __version__ as pillow_version

from picture_capture.preprocess.analysis_image import build_analysis_image


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--width', type=int, default=4000)
    parser.add_argument('--height', type=int, default=6000)
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    if min(args.width, args.height) <= 0 or args.repeats < 2:
        parser.error('positive dimensions and at least two warm repeats required')
    # Fixed strokes, lines, detached dots and isolated specks; no large random float array.
    gray = np.full((args.height, args.width), 255, dtype=np.uint8)
    gray[15::32, 10:-10] = 0
    gray[16::32, 10:-10:7] = 0
    rng = np.random.default_rng(20261014)
    y = rng.integers(0, args.height, size=max(1, gray.size // 1000))
    x = rng.integers(0, args.width, size=y.size)
    gray[y, x] = 0
    source = Image.fromarray(gray).convert('RGB')
    del gray, x, y
    settings = SimpleNamespace(analysis_denoise_strength='auto')
    times = []
    try:
        for _ in range(args.repeats + 1):
            start = time.perf_counter()
            with build_analysis_image(source, settings) as result:
                times.append((time.perf_counter() - start) * 1000)
                profile = result.info.get('analysis_denoise_profile')
                digest = hashlib.sha256(result.tobytes()).hexdigest()
        warm = times[1:]
        peak = None
        try:
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            peak /= 1024 ** 2 if platform.system() == 'Darwin' else 1024
        except ImportError:
            pass
        print(json.dumps(dict(python=platform.python_version(), numpy=np.__version__, pillow=pillow_version,
                              platform=platform.system(), width=args.width, height=args.height,
                              repeats=args.repeats, first_ms=times[0], warm_ms=warm,
                              median_ms=statistics.median(warm),
                              p95_ms=statistics.quantiles(warm, n=20, method='inclusive')[-1],
                              process_peak_rss_mib=peak, digest=digest, profile=profile)))
    finally:
        source.close()


if __name__ == '__main__':
    main()
