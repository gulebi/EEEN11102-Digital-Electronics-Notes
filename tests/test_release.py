"""Exercise publication with GitHub's actual draft lookup behavior."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "notes_release", Path(__file__).resolve().parents[1] / "scripts" / "release.py"
)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
COMMIT = "a" * 40
TAG = "v2026.12.14-aaaaaaaaaaaa"
REPOSITORY = "example/notes"


def response(args, data=None, error=None):
    return subprocess.CompletedProcess(
        args, 1 if error else 0, "" if data is None else json.dumps(data), error or ""
    )


class ReleaseLookupTests(unittest.TestCase):
    def test_published_release_is_returned_directly(self):
        published = {"tag_name": TAG, "draft": False, "assets": []}
        with patch.object(release.subprocess, "run", return_value=response([], published)) as run:
            self.assertEqual(release.release_for_tag(REPOSITORY, TAG), published)
        self.assertEqual(run.call_count, 1)

    def test_draft_is_found_when_tag_endpoint_returns_404(self):
        draft = {"tag_name": TAG, "draft": True, "assets": []}
        results = [response([], error="gh: Not Found (HTTP 404)"), response([], [draft])]
        with patch.object(release.subprocess, "run", side_effect=results) as run:
            self.assertEqual(release.release_for_tag(REPOSITORY, TAG), draft)
        self.assertEqual(run.call_args_list[-1].args[0], [
            "gh", "api", f"repos/{REPOSITORY}/releases?per_page=100&page=1"
        ])

    def test_missing_release_requires_an_empty_draft_search(self):
        results = [response([], error="gh: Not Found (HTTP 404)"), response([], [])]
        with patch.object(release.subprocess, "run", side_effect=results):
            self.assertIsNone(release.release_for_tag(REPOSITORY, TAG))

    def test_draft_search_continues_to_next_page(self):
        draft = {"tag_name": TAG, "draft": True, "assets": []}
        first_page = [{"tag_name": f"other-{i}"} for i in range(100)]
        results = [response([], error="gh: Not Found (HTTP 404)"),
                   response([], first_page), response([], [draft])]
        with patch.object(release.subprocess, "run", side_effect=results) as run:
            self.assertEqual(release.release_for_tag(REPOSITORY, TAG), draft)
        self.assertTrue(run.call_args_list[-1].args[0][-1].endswith("page=2"))

    def test_authentication_failure_is_not_treated_as_missing_release(self):
        with patch.object(release.subprocess, "run", return_value=response(
            [], error="gh: Unauthorized (HTTP 401)"
        )) as run, self.assertRaisesRegex(RuntimeError, "HTTP 401"):
            release.release_for_tag(REPOSITORY, TAG)
        self.assertEqual(run.call_count, 1)

    def test_draft_search_error_is_propagated(self):
        results = [response([], error="gh: Not Found (HTTP 404)"),
                   response([], error="gh: Forbidden (HTTP 403)")]
        with patch.object(release.subprocess, "run", side_effect=results), \
                self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            release.release_for_tag(REPOSITORY, TAG)


class PrepareTests(unittest.TestCase):
    def test_prepare_packages_the_exact_pdf_and_source_identity(self):
        with tempfile.TemporaryDirectory(prefix="notes-package-") as directory:
            source = Path(directory) / "main.pdf"
            source.write_bytes(b"%PDF-1.4\nNotes\n%%EOF\n")
            dist = Path(directory) / "dist"
            with patch.object(release, "DIST", dist), \
                    patch.object(release, "git", side_effect=[
                        COMMIT, "2026-12-14T21:00:00Z"
                    ]), contextlib.redirect_stdout(io.StringIO()):
                release.prepare(source)
            self.assertEqual((dist / release.PDF_NAME).read_bytes(), source.read_bytes())
            manifest = json.loads((dist / release.MANIFEST_NAME).read_text(encoding="utf-8"))
            digest, size = release.pdf_digest(source)
            self.assertEqual(manifest["commit"], COMMIT)
            self.assertEqual(manifest["tag_name"], TAG)
            self.assertEqual(manifest["title"], "Digital Electronics Notes")
            self.assertEqual(manifest["pdf"], {
                "filename": "Digital-Electronics-Notes.pdf",
                "sha256": digest, "size_bytes": size,
            })

    def test_truncated_pdf_is_rejected_before_packaging(self):
        with tempfile.TemporaryDirectory(prefix="notes-package-") as directory:
            source = Path(directory) / "main.pdf"
            source.write_bytes(b"%PDF-1.4\nIncomplete")
            with self.assertRaisesRegex(ValueError, "Not a complete PDF"):
                release.prepare(source)


class PublishDraftTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="notes-publication-")
        self.addCleanup(self.temp.cleanup)
        self.dist = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        patch.object(release, "DIST", self.dist).start()
        patch.dict(os.environ, {
            "GITHUB_REF": "refs/heads/master", "GITHUB_SHA": COMMIT,
            "GH_REPO": REPOSITORY, "GITHUB_STEP_SUMMARY": "",
        }).start()
        pdf = self.dist / release.PDF_NAME
        pdf.write_bytes(b"%PDF-1.4\nPublication test\n%%EOF\n")
        digest, size = release.pdf_digest(pdf)
        manifest = {
            "schema_version": 1, "commit": COMMIT, "tag_name": TAG,
            "source_date": "2026-12-14T21:00:00Z",
            "pdf": {"filename": release.PDF_NAME, "sha256": digest, "size_bytes": size},
        }
        (self.dist / release.MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
        self.assets = [{"name": name, "size": (self.dist / name).stat().st_size}
                       for name in (release.PDF_NAME, release.MANIFEST_NAME)]

    def simulate(self, resume=False, missing_after_upload=False, partial_upload=False,
                 master_advanced_after_upload=False):
        state = {"exists": resume, "uploaded": False, "published": False, "created": 0}

        def run(args, **kwargs):
            command = args[1:]
            if command == ["api", f"repos/{REPOSITORY}/git/ref/heads/master"]:
                current = "b" * 40 if master_advanced_after_upload and state["uploaded"] else COMMIT
                return response(args, {"object": {"sha": current}})
            if command == ["api", f"repos/{REPOSITORY}/releases/tags/{TAG}"]:
                # A draft exists, but GitHub's tag endpoint still returns 404.
                return response(args, error="gh: Not Found (HTTP 404)")
            if command == ["api", f"repos/{REPOSITORY}/releases?per_page=100&page=1"]:
                if not state["exists"] or (missing_after_upload and state["uploaded"]):
                    return response(args, [])
                assets = self.assets[:1] if partial_upload else self.assets
                return response(args, [{"tag_name": TAG, "draft": True,
                                        "assets": assets if state["uploaded"] else []}])
            if command[:2] == ["release", "create"]:
                self.assertFalse(state["exists"], "A second draft must not be created")
                self.assertIn("--draft", command)
                state.update(exists=True, created=state["created"] + 1)
                return response(args)
            if command[:2] == ["release", "upload"]:
                self.assertTrue(state["exists"])
                state["uploaded"] = True
                return response(args)
            if command[:2] == ["release", "edit"]:
                self.assertTrue(state["uploaded"])
                self.assertIn("--draft=false", command)
                state["published"] = True
                return response(args)
            self.fail(f"Unexpected CLI command: {command}")

        with patch.object(release.subprocess, "run", side_effect=run), \
                contextlib.redirect_stdout(io.StringIO()):
            release.publish()
        return state

    def test_new_draft_is_uploaded_verified_and_published(self):
        state = self.simulate()
        self.assertTrue(state["published"])
        self.assertEqual(state["created"], 1)

    def test_failed_workflow_draft_is_resumed(self):
        state = self.simulate(resume=True)
        self.assertTrue(state["published"])
        self.assertEqual(state["created"], 0)

    def test_missing_draft_after_upload_has_a_clear_error(self):
        with self.assertRaisesRegex(RuntimeError, "draft release could not be found"):
            self.simulate(missing_after_upload=True)

    def test_partial_upload_is_not_published(self):
        with self.assertRaisesRegex(ValueError, "Incomplete release upload"):
            self.simulate(partial_upload=True)

    def test_other_branches_cannot_publish(self):
        for branch in ("dev", "main"):
            with self.subTest(branch=branch), \
                    patch.dict(os.environ, {"GITHUB_REF": f"refs/heads/{branch}"}), \
                    patch.object(release, "gh") as gh, \
                    self.assertRaisesRegex(ValueError, "only be published from master"):
                release.publish()
            gh.assert_not_called()

    def test_artifact_from_another_commit_is_rejected(self):
        with patch.dict(os.environ, {"GITHUB_SHA": "b" * 40}), \
                patch.object(release, "gh") as gh, \
                self.assertRaisesRegex(ValueError, "does not belong"):
            release.publish()
        gh.assert_not_called()

    def test_modified_pdf_is_rejected_before_contacting_github(self):
        (self.dist / release.PDF_NAME).write_bytes(b"%PDF-1.4\nChanged\n%%EOF\n")
        with patch.object(release, "gh") as gh, \
                self.assertRaisesRegex(ValueError, "does not match"):
            release.publish()
        gh.assert_not_called()

    def test_older_commit_cannot_replace_latest(self):
        with patch.object(release, "gh", return_value=json.dumps({
            "object": {"sha": "b" * 40}
        })) as gh, patch.object(release, "release_for_tag") as lookup, \
                contextlib.redirect_stdout(io.StringIO()):
            release.publish()
        self.assertEqual(gh.call_count, 1)
        lookup.assert_not_called()

    def test_existing_complete_release_is_not_published_twice(self):
        published = {"draft": False, "assets": self.assets,
                     "html_url": "https://github.com/example/notes/releases/tag/test"}
        with patch.object(release, "gh", return_value=json.dumps({
            "object": {"sha": COMMIT}
        })) as gh, patch.object(release, "release_for_tag", return_value=published), \
                contextlib.redirect_stdout(io.StringIO()):
            release.publish()
        self.assertEqual(gh.call_count, 1)

    def test_master_advancing_during_upload_keeps_release_as_draft(self):
        state = self.simulate(master_advanced_after_upload=True)
        self.assertTrue(state["uploaded"])
        self.assertFalse(state["published"])


if __name__ == "__main__":
    unittest.main()
