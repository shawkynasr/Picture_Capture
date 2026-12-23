"""Measure full-resolution transparent page normalization in a fresh process."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import time

import numpy as np
from PIL import Image, __version__ as pillow_version
from picture_capture.preprocess.page_pixels import normalize_page_rgb


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=4000)
    parser.add_argument("--height", type=int, default=6000)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if min(args.width, args.height) <= 0 or args.repeats < 2:
        parser.error("positive dimensions and at least two warm repeats required")
    source = Image.new("RGBA", (args.width, args.height), (35, 80, 120, 127))
    # Distinct alpha values and coloured pixels throughout the page.
    for y in range(0, args.height, 128):
        source.paste((y % 256, 200, 33, (y // 128 * 37) % 256),
                     (0, y, args.width, min(y + 64, args.height)))
    times = []
    try:
        for _ in range(args.repeats + 1):
            start = time.perf_counter_ns()
            with normalize_page_rgb(source) as result:
                times.append((time.perf_counter_ns() - start) / 1e6)
                digest = hashlib.sha256(result.tobytes()).hexdigest()
        peak = None
        try:
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            peak /= 1024 ** 2 if platform.system() == "Darwin" else 1024
        except ImportError:
            pass
        print(json.dumps(dict(python=platform.python_version(), numpy=np.__version__, pillow=pillow_version,
                              platform=platform.system(), width=args.width, height=args.height,
                              repeats=args.repeats, first_ms=times[0], warm_ms=times[1:],
                              median_ms=statistics.median(times[1:]),
                              p95_ms=statistics.quantiles(times[1:], n=20, method="inclusive")[-1],
                              process_peak_rss_mib=peak, digest=digest)))
    finally:
        source.close()


if __name__ == "__main__":
    main()
