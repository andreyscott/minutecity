"""
Pre-build the on-disk OSM area cache so no user ever waits for a PBF parse.

Run from the backend/ directory:

    python -m scripts.build_cache                 # the built-in city presets
    python -m scripts.build_cache 3.35,6.43,3.46,6.51 7.46,9.04,7.55,9.10

Each bbox is parsed once (~1 min per region on a laptop) and written to
OSM_CACHE_DIR. The Dockerfile runs this at image build time, so containers
start with a warm disk cache.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time

from services.osm_service import RegionNotCoveredError, get_area

# Keep in sync with PRESET_CITIES in frontend/lib/utils.ts.
PRESET_BBOXES: dict[str, tuple[float, float, float, float]] = {
    "Lagos": (3.355, 6.43, 3.455, 6.51),
    "Benin City": (5.6, 6.3, 5.7, 6.4),
    "Abuja": (7.46, 9.04, 7.55, 9.10),
    "London": (-0.15, 51.48, -0.05, 51.53),
}


async def _build(targets: dict[str, tuple[float, float, float, float]]) -> int:
    failures = 0
    for name, bbox in targets.items():
        started = time.perf_counter()
        try:
            _, cached = await get_area(bbox)
            how = "already cached" if cached else "parsed"
            print(f"✓ {name:12s} {how:15s} {time.perf_counter() - started:6.1f}s")
        except RegionNotCoveredError:
            print(f"- {name:12s} skipped (no PBF covers this bbox)")
        except Exception as exc:  # keep going: one bad region shouldn't stop the rest
            failures += 1
            print(f"✗ {name:12s} failed: {exc}")
    return failures


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.WARNING)
    if argv:
        targets = {arg: tuple(float(v) for v in arg.split(",")) for arg in argv}
    else:
        targets = PRESET_BBOXES
    return 1 if asyncio.run(_build(targets)) else 0  # type: ignore[arg-type]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
