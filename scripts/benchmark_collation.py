from __future__ import annotations
import argparse
import importlib.util
import json
import random
import statistics
import sys
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthetic headword collation benchmark (no GUI or project data)")
    parser.add_argument("--module-file", type=Path, default=Path(__file__).resolve().parents[1] / "src/picture_capture/lexicon/collation.py")
    parser.add_argument("--words", type=int, default=12000)
    parser.add_argument("--repeats", type=int, default=9)
    args = parser.parse_args()
    if args.words <= 0 or args.repeats < 2:
        parser.error("--words must be positive and --repeats at least two")
    spec = importlib.util.spec_from_file_location("pc_benchmark_collation", args.module_file)
    if spec is None or spec.loader is None:
        parser.error("--module-file must identify a Python source module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    rng = random.Random(20261014)
    syllables = ("cha", "lla", "ción", "ño", "é", "a", "dz", "sch", "a-b", "ß", "字", "3", "ü", "·", "œ")
    words = ["".join(rng.choices(syllables, k=rng.randint(2, 5))) for _ in range(args.words)]
    modes = ("eng", "spa_traditional", "custom", "unicode")
    custom = "a b c ch d dz e f g h i j k l ll m n ñ o p q r s sch t u v w x y z"
    for mode in modes:
        for name in ("collation_key", "display_key"):
            fn = getattr(module, name)
            times = []
            for _ in range(args.repeats + 1):
                start = time.perf_counter_ns()
                for word in words:
                    fn(word, mode, "spa", custom)
                times.append((time.perf_counter_ns() - start) / 1e6)
            warm = times[1:]
            print(json.dumps({"mode": mode, "operation": name, "words": args.words, "repeats": args.repeats, "first_batch_ms": round(times[0], 3), "median_ms": round(statistics.median(warm), 3), "p95_ms": round(statistics.quantiles(warm, n=20, method="inclusive")[-1], 3)}))
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(json.dumps({"process_peak_rss_mib": round(peak / (1024 ** 2 if sys.platform == "darwin" else 1024), 3)}))
    except ImportError:
        print(json.dumps({"process_peak_rss_mib": None}))


if __name__ == "__main__":
    main()
