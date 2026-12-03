"""Execute selected structural/static checks and decks; retain ordinary whole-book cache units."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tbook import academic, build, buildcache, config, derived, paths, slides, theme  # noqa: E402
from ci import testing  # noqa: E402


def run(command):
    subprocess.run(command, check=True)


def browser_selection(selected, shards, name):
    by_name = {shard["shard"]: shard["items"] for shard in shards}
    assigned = [item for items in by_name.values() for item in items]
    if (name not in by_name or len(by_name) != len(shards) or not all(by_name.values())
            or sorted(assigned) != sorted(selected)):
        raise ValueError("incomplete or invalid browser shard assignment")
    return by_name[name]


def selected_slides(items):
    site = config.load_site()
    books = {b.slug: b for b in config.load_books()}
    known = {f"{b.slug}/{d}" for b in books.values() for d in slides.deck_names(b)}
    if len(items) != len(set(items)) or set(items) - known:
        raise ValueError("invalid, duplicate or missing selected deck")
    for slug, book in books.items():
        names = [x.split("/")[1] for x in items if x.split("/")[0] == slug]
        if not names:
            continue
        theme.write()
        derived.refresh(book)
        build._figures(book)
        out = build.slides_dir(slug)
        unit = buildcache.slides_unit(site, book, out)
        if set(names) == set(slides.deck_names(book)):
            slides.build(site, book, out)
        elif buildcache.run(unit, None, repo=site.repo or None) == "missing":
            # Partial output must never be saved under the complete book's unit key.
            slidev = [d for d in names if not academic.is_academic(book.slides_dir / d)]
            if slidev:
                slides._build_slidev(site, book, out, decks=slidev)
            for name in names:
                if name not in slidev:
                    academic.build_deck(site, book, name, out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("structure", "viz-static", "slides-static", "slides", "unit", "browser", "layer-manifests"))
    parser.add_argument("--plan-file", type=Path, required=True)
    parser.add_argument("--shard", help="browser shard identifier from the plan")
    args = parser.parse_args()
    plan = json.loads(args.plan_file.read_text(encoding="utf-8"))
    selected = plan["selections"]["normal"]
    books = selected["books"]
    kind = args.kind
    if (kind == 'browser') != (args.shard is not None):
        parser.error('--shard is required for browser jobs and only valid there')
    if kind in ("unit", "browser"):
        names = selected["unit_tests" if kind == "unit" else "browser_tests"]
        if kind == 'browser':
            names = browser_selection(names, plan['browser'], args.shard)
        testing.run_tests(names, required=kind == "browser")
    elif kind == "layer-manifests":
        testing.check_layer_manifests(paths.ROOT, selected["layer_manifests"])
    elif kind == "structure":
        # Deleted/hidden final book still needs global structural validation.
        run([str(paths.ROOT / "tbook"), "check", *[v for b in books for v in ("--book", b)]])
    elif kind == "viz-static":
        run(["node", "tools/node/viz-validate.mjs", *books])
    elif kind == "slides-static":
        run(["node", "tools/node/slides-check.mjs", *[v for b in books for v in ("--book", b)]])
    elif kind == "slides":
        selected_slides(plan["slides"])
    else:
        raise ValueError(f"unknown check: {kind}")


if __name__ == "__main__":
    main()
