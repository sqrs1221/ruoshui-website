"""Positive archive transfer and fail-closed Pages receipt cases."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

spec = importlib.util.spec_from_file_location("handoff", Path(__file__).with_name("rh-siglum-pages-handoff.py"))
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)
RUN = {"checkout": "a" * 40, "id": "11", "attempt": "1"}


class Contract(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.site = self.root / handoff.SITE
        self.source = self.root / "producer"
        self.site.mkdir()
        self.source.mkdir()
        self.record = {"kind": handoff.KIND, "releaseReady": False, "run": RUN.copy(), "files": {}}
        self.path = self.root / handoff.HANDOFF
        for name in handoff.REQUIRED | {".well-known/test.txt", "empty.txt"}:
            p = self.site / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("" if name == "empty.txt" else name)
        self.record["files"] = handoff.replay.site_files(self.site)
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.record))

    def test_zip_roundtrip(self):
        destination = self.source / "download"
        archive = self.source / "fixture.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as stream:
            stream.write(self.path, handoff.HANDOFF)
            for rel in self.record["files"]:
                stream.write(self.site / rel, handoff.SITE + "/" + rel)
        with zipfile.ZipFile(archive) as stream:
            # These are only this test's own bounded fixture paths.
            stream.extractall(destination)
        self.assertEqual(handoff.verify(destination, RUN)[0], len(self.record["files"]))

    def test_seal_original_receipt(self):
        self.path.unlink()
        old = self.root / handoff.ORIGINAL
        old.write_text(json.dumps({k: v for k, v in self.record.items() if k != "kind"}))
        count, _ = handoff.seal(self.root, RUN)
        self.assertEqual(count, len(self.record["files"]))
        old.unlink()
        self.source.rmdir()
        self.assertEqual(handoff.verify(self.root, RUN)[0], count)

    def setup_pair(self):
        work = self.source / "matching-workbench"
        for name in handoff.receipt.CORE:
            for root in (work, self.site):
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(name)
        report = handoff.receipt.record_stamp(work, RUN)
        report.update(kind="rhmath-verified-preview-v1", scope="browser-verified preview only",
                      releaseReady=False, tests={stage: {"bytes": 1, "sha256": "a" * 64}
                                                for stage in handoff.receipt.STAGES})
        (self.source / handoff.replay.TESTED_FILE).write_text(json.dumps(report))
        (self.source / handoff.replay.BASE_FILE).write_text("{}")
        # Transfer roots are siblings, as they are in the verification job.
        pages = self.root / "pages"
        pages.mkdir()
        self.site.rename(pages / handoff.SITE)
        self.site = pages / handoff.SITE
        self.path.unlink()
        self.path = pages / handoff.HANDOFF
        self.record["files"] = handoff.replay.site_files(self.site)
        self.write()
        return pages

    def test_pair_checks_full_pages_and_workbench_overlap(self):
        pages = self.setup_pair()
        overlap, count, _ = handoff.verify_pair(self.source, pages, RUN)
        self.assertEqual(overlap, len(handoff.receipt.CORE))
        self.assertEqual(count, len(self.record["files"]))
        self.assertGreater(count, overlap)

    def test_two_separately_valid_receipts_cannot_disagree(self):
        pages = self.setup_pair()
        (self.site / "static/latex/icu-rebuilt.wasm.pack").write_text("different engine")
        self.record["files"] = handoff.replay.site_files(self.site)
        self.write()
        handoff.verify(pages, RUN)
        with self.assertRaisesRegex(ValueError, "differs from Pages"):
            handoff.verify_pair(self.source, pages, RUN)

    def test_pair_rejects_pages_from_a_different_attempt(self):
        pages = self.setup_pair()
        self.record["run"] = {**RUN, "attempt": "2"}
        self.write()
        handoff.verify(pages, self.record["run"])
        with self.assertRaisesRegex(ValueError, "identity"):
            handoff.verify_pair(self.source, pages, RUN)

    def test_wrong_root_layout(self):
        with self.assertRaisesRegex(ValueError, "layout"):
            handoff.verify(self.root, RUN)

    def test_wrong_run_checkout_attempt_or_scope(self):
        self.source.rmdir()
        for key, value in (("id", "12"), ("checkout", "b" * 40), ("attempt", "2")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "identity"):
                handoff.verify(self.root, {**RUN, key: value})
        self.record["releaseReady"] = True
        self.write()
        with self.assertRaisesRegex(ValueError, "scope"):
            handoff.verify(self.root, RUN)

    def test_missing_or_extra_file(self):
        self.source.rmdir()
        p = self.site / ".well-known/test.txt"
        p.unlink()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            handoff.verify(self.root, RUN)
        p.write_text(".well-known/test.txt")
        (self.site / "extra").touch()
        with self.assertRaisesRegex(ValueError, "unexpected Pages file"):
            handoff.verify(self.root, RUN)

    def test_byte_drift_same_length(self):
        self.source.rmdir()
        p = self.site / "_headers"
        p.write_text("q" * p.stat().st_size)
        with self.assertRaisesRegex(ValueError, "_headers"):
            handoff.verify(self.root, RUN)

    def test_unexpected_symlink(self):
        self.source.rmdir()
        p = self.site / "_headers"
        p.unlink()
        p.symlink_to("index.html")
        with self.assertRaisesRegex(ValueError, "unexpected Pages file"):
            handoff.verify(self.root, RUN)

    def test_bad_paths_and_budgets(self):
        self.source.rmdir()
        for name in ("../outside", "a//b", "/absolute", r"a\b", "a/./b"):
            self.record["files"][name] = self.record["files"]["index.html"]
            self.write()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "path"):
                handoff.verify(self.root, RUN)
            del self.record["files"][name]
        self.record["files"]["index.html"]["bytes"] = handoff.MAX_FILE + 1
        self.write()
        with self.assertRaisesRegex(ValueError, "file identity"):
            handoff.verify(self.root, RUN)

    def test_file_count_and_total_budget(self):
        self.source.rmdir()
        with patch.object(handoff, "MAX_FILES", len(handoff.REQUIRED)):
            with self.assertRaisesRegex(ValueError, "inventory"):
                handoff.verify(self.root, RUN)
        with patch.object(handoff, "MAX_TOTAL", 1):
            with self.assertRaisesRegex(ValueError, "total size budget"):
                handoff.verify(self.root, RUN)

    def test_duplicate_json_or_oversize_receipt(self):
        self.source.rmdir()
        self.path.write_text('{"run":{},"run":{}}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            handoff.verify(self.root, RUN)
        self.path.write_text(" " * (2 * handoff.receipt.MIB + 1))
        with self.assertRaises(ValueError):
            handoff.verify(self.root, RUN)


if __name__ == "__main__":
    unittest.main()
