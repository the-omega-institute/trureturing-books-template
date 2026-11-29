"""CI transfers verified whole entries, keeps input-key misses, and never publishes PR stores."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import unittest
from unittest import mock

from tbook import buildcache
from test_buildcache import Scratch, tree, write
from test_ci_performance import ci_module
from test_verification import GITHUB_DIR, action_steps, gha_if, read_steps, workflow_jobs

cache_store = ci_module("cache_store")


class CacheStoreTest(unittest.TestCase):
    def unit(self, root, value="one"):
        return buildcache.Unit("pdf", "demo/zh/screen", buildcache.Inputs().text("chapter", value),
                               [root / "build/book.pdf", root / "build/figures"])

    def store(self, root, value="one", content="first"):
        unit = self.unit(root, value)
        write(unit.outputs[0], content)
        write(unit.outputs[1] / "drawing.svg", content + " drawing")
        buildcache.store(unit)
        return unit

    def test_media_key_tracks_only_its_target(self):
        with Scratch() as scratch:
            self.assertEqual(cache_store.media_key("films"), "")
            out = scratch.root / "build/video.mp4"
            write(out, "movie")
            def store_video(title):
                buildcache.store(buildcache.Unit("films", "book/movie", buildcache.Inputs().text("title", title), [out]))
            store_video("first")
            first = cache_store.media_key("films")
            self.assertRegex(first, r"^film-cache-v1-[a-f0-9]{64}$")
            self.store(scratch.root)
            self.assertEqual(cache_store.media_key("films"), first)
            self.assertEqual(cache_store.media_key("viz-stills"), "")
            store_video("second")
            self.assertNotEqual(cache_store.media_key("films"), first)

    def test_only_added_verified_entries_are_exported(self):
        with Scratch() as s:
            before = self.store(s.root)
            baseline = s.root / "before.json"
            self.assertEqual(cache_store.snapshot(buildcache.store_root(), baseline), 1)
            added = self.store(s.root, "two")
            out = s.root / "shard"
            self.assertEqual(cache_store.export(buildcache.store_root(), baseline, out), 1)
            self.assertFalse((out / before.entry_dir().relative_to(buildcache.store_root())).exists())
            exported = out / added.entry_dir().relative_to(buildcache.store_root())
            self.assertEqual(buildcache.verify(exported), "")
            # A repaired entry counts as added when the restored bytes were already damaged.
            (before.entry_dir() / "files/0").write_text("corrupt", encoding="utf-8")
            cache_store.snapshot(buildcache.store_root(), baseline)
            self.store(s.root)
            self.assertEqual(cache_store.export(buildcache.store_root(), baseline, out), 1)

    def test_same_input_key_is_never_merged_file_by_file(self):
        with Scratch() as s:
            unit = self.store(s.root, content="first")
            first, second = s.root / "first", s.root / "second"
            shutil.copytree(buildcache.store_root(), first)
            shutil.rmtree(buildcache.store_root())
            self.store(s.root, content="different encoding")
            shutil.copytree(buildcache.store_root(), second)
            shutil.rmtree(buildcache.store_root())
            self.assertEqual(cache_store.merge(buildcache.store_root(), [first, second]), 1)
            self.assertEqual(tree(unit.entry_dir()), tree(first / unit.entry_dir().relative_to(buildcache.store_root())))
            self.assertTrue(buildcache.restore_local(unit))
            self.assertEqual(unit.outputs[0].read_text(), "first")
            self.assertEqual((unit.outputs[1] / "drawing.svg").read_text(), "first drawing")
            # A later shard for the same key cannot replace the validated encoding already present.
            cache_store.merge(buildcache.store_root(), [second])
            self.assertEqual(buildcache.verify(unit.entry_dir()), "")
            self.assertTrue(buildcache.restore_local(unit))
            self.assertEqual(unit.outputs[0].read_text(), "first")

    def test_selected_film_cache_hits_survive_an_older_complete_aggregate_baseline(self):
        with Scratch() as s:
            def film_unit(value):
                return buildcache.Unit("films", "demo/explanation", buildcache.Inputs().text("film", value),
                                       [s.root / "build/film.mp4"])
            current = film_unit("current")
            for index in range(buildcache.KEEP):
                old = film_unit(f"old-{index}")
                write(old.outputs[0], "old video")
                buildcache.store(old)
                meta = json.loads((old.entry_dir() / "entry.json").read_text())
                (old.entry_dir() / "entry.json").write_text(json.dumps(dict(meta, created=100 + index)))
            stale = s.root / "complete-store"
            shutil.copytree(buildcache.store_root(), stale)
            shutil.rmtree(buildcache.store_root())
            write(current.outputs[0], "current video")
            buildcache.store(current)
            meta = json.loads((current.entry_dir() / "entry.json").read_text())
            (current.entry_dir() / "entry.json").write_text(json.dumps(dict(meta, created=1)))
            self.store(s.root)  # unrelated unchanged PDF must remain out of the shard
            baseline, shard = s.root / "before.json", s.root / "film-shard"
            cache_store.snapshot(buildcache.store_root(), baseline)
            self.assertTrue(buildcache.restore_local(current))
            self.assertEqual(cache_store.export(buildcache.store_root(), baseline, shard), 0)
            self.assertEqual(cache_store.export(buildcache.store_root(), baseline, shard,
                                               include_units={("films", current.name)}), 1)
            self.assertFalse((shard / "pdf").exists())
            cache_store.merge(stale, [shard], prefer_imported=True)
            entry = stale / current.entry_dir().relative_to(buildcache.store_root())
            self.assertEqual(buildcache.verify(entry), "")
            self.assertEqual((entry / "files/0").read_text(), "current video")

    def test_corruption_wrong_identity_and_links_are_not_imported(self):
        with Scratch() as s:
            unit = self.store(s.root)
            shard = s.root / "shard"
            shutil.copytree(buildcache.store_root(), shard)
            entry = shard / unit.entry_dir().relative_to(buildcache.store_root())
            shutil.rmtree(buildcache.store_root())
            stored_pdf = entry / "files/0"
            original = stored_pdf.read_bytes()
            stored_pdf.write_bytes(b"damaged")
            self.assertEqual(cache_store.merge(buildcache.store_root(), [shard]), 0)
            stored_pdf.write_bytes(original)
            meta = json.loads((entry / "entry.json").read_text())
            (entry / "entry.json").write_text(json.dumps(dict(meta, unit="other/zh/screen")))
            self.assertEqual(cache_store.merge(buildcache.store_root(), [shard]), 0)
            (entry / "entry.json").write_text(json.dumps(meta))
            external = write(s.root / "external.pdf", original)
            stored_pdf.unlink()
            stored_pdf.symlink_to(external)
            self.assertEqual(cache_store.merge(buildcache.store_root(), [shard]), 0)
            self.assertEqual(external.read_bytes(), original)
            self.assertFalse(buildcache.restore_local(unit))

    def test_independent_inventory_preserves_unselected_films_before_partial_shards(self):
        with Scratch() as s:
            def unit(name, version):
                return buildcache.Unit("films", "demo/" + name, buildcache.Inputs().text("film", version),
                                       [s.root / "build" / f"{name}.mp4"])
            def store(item, content):
                write(item.outputs[0], content)
                buildcache.store(item)
            store(unit("b", "old"), "old b")
            aggregate = s.root / "aggregate"
            shutil.copytree(buildcache.store_root(), aggregate)
            shutil.rmtree(buildcache.store_root())
            a, b = unit("a", "current"), unit("b", "current")
            store(a, "current a")
            store(b, "current b")
            baseline = s.root / "film-baseline"
            shutil.copytree(buildcache.store_root(), baseline)
            snapshot, shard = s.root / "before.json", s.root / "partial-shard"
            cache_store.snapshot(buildcache.store_root(), snapshot)
            cache_store.export(buildcache.store_root(), snapshot, shard, include_units={("films", a.name)})
            cache_store.merge(aggregate, [baseline], prefer_imported=True)
            cache_store.merge(aggregate, [shard], prefer_imported=True)
            for item in (a, b):
                entry = aggregate / item.entry_dir().relative_to(buildcache.store_root())
                self.assertEqual(buildcache.verify(entry), "")
                self.assertEqual((entry / "files/0").read_text(), f"current {item.name.rsplit('/', 1)[1]}")

    def test_merge_preserves_only_recent_valid_keys_without_tools_or_fonts(self):
        with Scratch() as s:
            units = []
            with mock.patch.object(buildcache, "_keep_newest"):
                for index in range(buildcache.KEEP + 2):
                    unit = self.store(s.root, str(index))
                    entry = unit.entry_dir()
                    meta = json.loads((entry / "entry.json").read_text())
                    meta["created"] = index
                    (entry / "entry.json").write_text(json.dumps(meta))
                    units.append(unit)
            shard = s.root / "shard"
            shutil.copytree(buildcache.store_root(), shard)
            shutil.rmtree(buildcache.store_root())
            external = s.root / "external"
            write(external / "keep.txt", "outside")
            buildcache.store_root().mkdir(parents=True)
            (buildcache.store_root() / "linked").symlink_to(external, target_is_directory=True)
            write(buildcache.store_root() / "junk.txt", "unverified")
            with mock.patch.object(buildcache, "units", side_effect=AssertionError("no toolchain key calculation")):
                self.assertEqual(cache_store.merge(buildcache.store_root(), [shard]), buildcache.KEEP)
            self.assertEqual(len(buildcache.stored()), buildcache.KEEP)
            self.assertFalse((buildcache.store_root() / "linked").exists())
            self.assertFalse((buildcache.store_root() / "junk.txt").exists())
            self.assertEqual((external / "keep.txt").read_text(), "outside")
            self.assertTrue(buildcache.restore_local(units[-1]))
            self.assertEqual(buildcache.run(self.unit(s.root, "new input"), None), "missing")

    def test_root_links_and_overlapping_transfers_are_refused(self):
        with Scratch() as s:
            unit = self.store(s.root)
            baseline = s.root / "before.json"
            cache_store.snapshot(buildcache.store_root(), baseline)
            for out in (buildcache.store_root(), buildcache.store_root().parent,
                        buildcache.store_root() / "nested"):
                with self.subTest(out=out), self.assertRaises(ValueError):
                    cache_store.export(buildcache.store_root(), baseline, out)
            linked = s.root / "linked"
            linked.symlink_to(buildcache.store_root(), target_is_directory=True)
            with self.assertRaises(ValueError):
                cache_store.merge(linked, [])
            self.assertEqual(buildcache.verify(unit.entry_dir()), "")


class CacheTransferWorkflowTest(unittest.TestCase):
    def test_action_cache_miss_uses_a_verified_artifact_for_pr_main_and_release(self):
        steps = action_steps("build-cache")
        lookup = next(step for step in steps if step.get("id") == "trusted")
        for event, ref in (("push", "refs/heads/main"), ("push", "refs/tags/v1"), ("pull_request", "refs/pull/1/merge")):
            for film, store in (("", ""), ("film-cache-v1-123", ""), ("", "build-cache-v1-123")):
                context = {"inputs.mode": "restore", "inputs.scope": "all", "steps.film-restore.outputs.cache-matched-key": film,
                           "steps.restore.outputs.cache-matched-key": store}
                self.assertEqual(gha_if(lookup["if"], event=event, ref=ref, context=context), not (film or store))
        self.assertIn("trusted_cache.py", lookup["run"])

    def test_exports_only_restore_shared_stills_and_keep_pages_url(self):
        jobs = workflow_jobs(GITHUB_DIR / "workflows" / "ci.yml")
        build, slides = (next(s for s in jobs[job] if s.get("uses") == "./.github/actions/build-cache")
                         for job in ("build", "media"))
        self.assertEqual(build["with"]["scope"], "${{ matrix.target == 'html' && 'none' || 'images' }}")
        self.assertEqual(slides["with"]["scope"], "none")
        steps = action_steps("build-cache")
        for event, ref in (("push", "refs/heads/main"), ("pull_request", "refs/pull/1/merge")):
            context = {"inputs.mode": "restore", "inputs.scope": "none",
                       "inputs.pages-url": "https://example.org/books",
                       "steps.trusted.outputs.artifact-id": "",
                       "steps.film-baseline.outputs.artifact-scope": "",
                       "steps.film-baseline.outputs.artifact-id": "",
                       "inputs.film-baseline": "false",
                       "steps.prune.outputs.changed": "",
                       "steps.film-restore.outputs.cache-matched-key": "",
                       "steps.restore.outputs.cache-matched-key": ""}
            for step in steps:
                if step.get("uses", "").startswith(("actions/cache", "actions/download-artifact")) or step.get("id") == "trusted":
                    self.assertFalse(gha_if(step["if"], event=event, ref=ref, context=context), step["name"])
            pages_url = next(s for s in steps if "TBOOK_BASE_URL" in s.get("run", ""))
            self.assertTrue(gha_if(pages_url["if"], event=event, ref=ref, context=context))

    def test_ci_resolves_the_pages_url_only_for_selected_consumers(self):
        workflow = GITHUB_DIR / "workflows" / "ci.yml"
        jobs = workflow_jobs(workflow)
        lookups = [(job, step) for job, steps in jobs.items() for step in steps
                   if step.get("uses", "").startswith("actions/configure-pages@")]
        self.assertEqual([job for job, _ in lookups], ["plan"])
        lookup = lookups[0][1]
        self.assertEqual(lookup["id"], "pages")
        self.assertEqual(lookup["continue-on-error"], "true")
        self.assertIn("pages_url: ${{ steps.pages.outputs.base_url }}", workflow.read_text())
        for selected in ("", "build", "media", "films"):
            context = {f"steps.plan.outputs.{job}": str(job == selected).lower()
                       for job in ("build", "media", "films")}
            self.assertEqual(gha_if(lookup["if"], event="pull_request", ref="refs/pull/1/merge",
                                    context=context), bool(selected))

    def test_pages_film_shards_reuse_the_probed_url(self):
        jobs = workflow_jobs(GITHUB_DIR / "workflows" / "pages.yml")
        probe = next(s for s in jobs["probe"] if s.get("id") == "pages")
        self.assertIn("ci.pages_schedule --probe", probe["run"])
        for job in ("films", "build"):
            self.assertFalse(any(s.get("uses", "").startswith("actions/configure-pages@") for s in jobs[job]))
            restore = next(s for s in jobs[job] if s.get("with", {}).get("mode") == "restore")
            self.assertEqual(restore["with"]["pages-url"], "${{ needs.probe.outputs.base_url }}")

    def test_ci_build_jobs_download_only_their_plans_release_index(self):
        workflow = GITHUB_DIR / "workflows" / "ci.yml"
        jobs = workflow_jobs(workflow)
        producer = next(s for s in jobs["plan"] if s.get("id") == "release-index")
        upload = next(s for s in jobs["plan"] if s.get("id") == "share-release-index")
        self.assertEqual(producer["continue-on-error"], "true")
        self.assertEqual(upload["continue-on-error"], "true")
        source = workflow.read_text()
        self.assertIn("release_index: ${{ steps.share-release-index.outputs.artifact-id }}", source)
        self.assertEqual(source.count("- *download-release-index"), 3)
        download = next(s for s in read_steps(source.replace("- &download-release-index\n        name:", "- name:"))
                        if s.get("name") == "Download this plan's Release cache index")
        self.assertEqual(download["with"]["artifact-ids"], "${{ needs.plan.outputs.release_index }}")
        self.assertEqual(download["continue-on-error"], "true")
        self.assertNotIn("run-id", download["with"])
        self.assertNotIn("github-token", download["with"])
        for job in ("stills", "build", "media", "films"):
            consumer = next(s for s in jobs[job] if "TBOOK_CI_RELEASE_INDEX" in s.get("env", {}))
            self.assertEqual(consumer["env"]["TBOOK_CI_RELEASE_INDEX"],
                             f'{download["with"]["path"]}/release-index.json')

    def test_pages_publishes_stills_separately_from_the_complete_archive(self):
        steps = workflow_jobs(GITHUB_DIR / "workflows" / "pages.yml")["build"]
        upload = next(s for s in steps if s.get("with", {}).get("name") == "tbook-image-store")
        self.assertEqual(upload["with"]["path"], ".cache/artifacts/viz-stills")
        self.assertTrue(gha_if(upload["if"], event="push", ref="refs/heads/main"))
        self.assertFalse(gha_if(upload["if"], event="workflow_dispatch", ref="refs/heads/feature"))
        self.assertTrue(upload["continue-on-error"])

    def test_complete_publishers_merge_the_independent_inventory(self):
        for workflow, job in (("ci.yml", "check"), ("pages.yml", "build"),
                              ("release.yml", "build"), ("template-release.yml", "site")):
            steps = workflow_jobs(GITHUB_DIR / "workflows" / workflow)[job]
            restore = next(s for s in steps if s.get("uses") == "./.github/actions/build-cache" and
                           s.get("with", {}).get("mode") == "restore")
            self.assertEqual(restore["with"].get("film-baseline"), "true", workflow)
        steps = action_steps("build-cache")
        download = next(s for s in steps if s.get("id") == "film-baseline")
        merge = next(s for s in steps if "cache_store.py merge" in s.get("run", ""))
        self.assertLess(steps.index(download), steps.index(merge))
        self.assertIn("--prefer-imported", merge["run"])
        self.assertIn("steps.film-baseline.outputs.artifact-scope == 'films'", merge["if"])

    def test_film_actions_cache_hit_skips_the_complete_store_but_miss_can_migrate(self):
        steps = action_steps("build-cache")
        films = next(s for s in steps if s.get("id") == "film-restore")
        legacy = next(s for s in steps if s.get("id") == "restore")
        for scope in ("all", "images", "films"):
            for matched in ("", "film-cache-v1-123"):
                context = {"inputs.mode": "restore", "inputs.scope": scope,
                           "steps.film-restore.outputs.cache-matched-key": matched}
                self.assertEqual(gha_if(films["if"], event="push", ref="refs/heads/main", context=context),
                                 scope == "films")
                self.assertEqual(gha_if(legacy["if"], event="push", ref="refs/heads/main", context=context),
                                 scope != "films" or not matched)
                for step in (films, legacy):
                    self.assertFalse(gha_if(step["if"], event="pull_request", ref="refs/pull/1/merge", context=context))

    def test_film_shards_restore_only_videos_and_publish_after_trusted_success(self):
        for workflow in ("ci.yml", "pages.yml"):
            jobs = workflow_jobs(GITHUB_DIR / "workflows" / workflow)
            restore = next(s for s in jobs["films"] if s.get("uses") == "./.github/actions/build-cache")
            self.assertEqual(restore["with"]["scope"], "films")
            export = next(s for s in jobs["films"] if "cache_store.py export" in s.get("run", ""))
            env_name = "CI_ITEMS" if workflow == "ci.yml" else "FILMS_JSON"
            self.assertIn(f"--include-films-env {env_name}", export["run"])
            self.assertEqual(export["env"][env_name], "${{ toJSON(matrix.items) }}")
            producer = jobs["check" if workflow == "ci.yml" else "build"]
            merge = next(s for s in producer if "cache_store.py merge" in s.get("run", ""))
            self.assertIn("--prefer-imported", merge["run"])
            publish = next(s for s in producer if s.get("with", {}).get("name") == "tbook-film-store")
            save = next(s for s in producer if s.get("uses") == "./.github/actions/build-cache/save-media"
                        and s["with"]["target"] == "films")
            self.assertEqual(publish["with"]["path"], ".cache/artifacts/films")
            context = {"steps.verified.outcome": "success", "needs.plan.outputs.films": "true",
                       "steps.cache-merge.outputs.entries": "1"}
            for step in (save, publish):
                self.assertTrue(gha_if(step["if"], event="push", ref="refs/heads/main", context=context))
                self.assertFalse(gha_if(step["if"], event="pull_request", ref="refs/pull/1/merge", context=context))
                self.assertNotIn("always()", step["if"])
                if workflow == "ci.yml":
                    self.assertFalse(gha_if(step["if"], event="push", ref="refs/heads/main",
                                            context={**context, "needs.plan.outputs.films": "false"}))
                    self.assertFalse(gha_if(step["if"], event="push", ref="refs/heads/main",
                                            context={**context, "steps.verified.outcome": "failure"}))

    def test_only_default_branch_jobs_upload_shards_and_the_aggregate_publishes_after_verification(self):
        jobs = workflow_jobs(GITHUB_DIR / "workflows/ci.yml")
        for job in ("build", "media", "films"):
            steps = jobs[job]
            snapshot = next(s for s in steps if "cache_store.py snapshot" in s.get("run", ""))
            export = next(s for s in steps if "cache_store.py export" in s.get("run", ""))
            upload = next(s for s in steps if s.get("with", {}).get("name", "").startswith("tbook-build-shard-"))
            self.assertIn("${{ github.run_attempt }}", upload["with"]["name"])
            self.assertLess(steps.index(snapshot), steps.index(export))
            self.assertLess(steps.index(export), steps.index(upload))
            for step in (snapshot, export, upload):
                step_context = {"steps.cache-shard.outputs.entries": "1"}
                for event in ("push", "workflow_dispatch", "schedule"):
                    self.assertTrue(gha_if(step["if"], event=event, ref="refs/heads/main", context=step_context))
                for event, ref in (("pull_request", "refs/pull/1/merge"),
                                   ("pull_request_target", "refs/heads/main"),
                                   ("push", "refs/heads/feature"), ("push", "refs/tags/v1")):
                    self.assertFalse(gha_if(step["if"], event=event, ref=ref, context=step_context))
        steps = jobs["check"]
        verify = next(i for i, s in enumerate(steps) if "--verify --needs-file" in s.get("run", ""))
        merge = next(i for i, s in enumerate(steps) if "cache_store.py merge" in s.get("run", ""))
        publish = next(i for i, s in enumerate(steps) if s.get("with", {}).get("name") == "tbook-build-store")
        self.assertLess(verify, merge)
        self.assertLess(merge, publish)
        self.assertNotIn("always()", steps[merge]["if"])
        self.assertNotIn("continue-on-error", steps[verify], "failed plan verification must stop publication")
        download = next(s for s in steps if s.get("with", {}).get("pattern", "").startswith("tbook-build-shard-"))
        self.assertNotEqual(download["with"].get("merge-multiple"), "true")
        self.assertIn("${{ github.run_attempt }}", download["with"]["pattern"])
        save = next(s for s in steps if s.get("uses") == "./.github/actions/build-cache" and s["with"]["mode"] == "save")
        self.assertEqual(save["with"]["prune"], "false")
        context = {f"needs.plan.outputs.{key}": "true" for key in ("build", "media", "films")}
        context["steps.verified.outcome"] = "success"
        self.assertTrue(gha_if(steps[merge]["if"], event="push", ref="refs/heads/main", context=context))
        for outcome in ("failure", "cancelled", "skipped", ""):
            self.assertFalse(gha_if(steps[merge]["if"], event="push", ref="refs/heads/main",
                                    context={**context, "steps.verified.outcome": outcome}))
        for event, ref in (("pull_request", "refs/pull/1/merge"), ("pull_request_target", "refs/heads/main"),
                           ("push", "refs/heads/feature"), ("workflow_dispatch", "refs/heads/feature"),
                           ("push", "refs/tags/v1")):
            self.assertFalse(gha_if(steps[merge]["if"], event=event, ref=ref, context=context))


if __name__ == "__main__":
    unittest.main()
