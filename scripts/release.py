"""Package the notes and publish the exact build artifact through GitHub CLI."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


PDF_NAME = "Digital-Electronics-Notes.pdf"
MANIFEST_NAME = "notes-release.json"
DIST = Path("dist")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def pdf_digest(path):
    data = path.read_bytes()
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError(f"Not a complete PDF: {path}")
    return hashlib.sha256(data).hexdigest(), len(data)


def prepare(source):
    digest, size = pdf_digest(source)
    commit = git("rev-parse", "HEAD")
    source_date = git("show", "-s", "--format=%cI", "HEAD")
    version = f"v{source_date[:10].replace('-', '.')}-{commit[:12]}"
    manifest = {
        "schema_version": 1,
        "title": "Digital Electronics Notes",
        "tag_name": version,
        "commit": commit,
        "source_date": source_date,
        "pdf": {"filename": PDF_NAME, "sha256": digest, "size_bytes": size},
    }
    DIST.mkdir(exist_ok=True)
    shutil.copyfile(source, DIST / PDF_NAME)
    (DIST / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Prepared {version}: {PDF_NAME} ({size} bytes)")


def gh(*args):
    result = subprocess.run(["gh", *args], text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result.stdout


def release_for_tag(repository, tag):
    result = subprocess.run(
        ["gh", "api", f"repos/{repository}/releases/tags/{tag}"],
        text=True,
        capture_output=True,
    )
    if result.returncode == 0:
        return json.loads(result.stdout)
    if "(HTTP 404)" not in result.stderr:
        raise RuntimeError(result.stderr.strip())

    # The tag endpoint only returns published releases. With contents:write,
    # the list endpoint also includes drafts, even before their tag exists.
    page = 1
    while True:
        releases = json.loads(gh(
            "api", f"repos/{repository}/releases?per_page=100&page={page}"
        ))
        for release in releases:
            if release["tag_name"] == tag:
                return release
        if len(releases) < 100:
            return None
        page += 1


def publish():
    if os.environ.get("GITHUB_REF") != "refs/heads/master":
        raise ValueError("Releases can only be published from master.")
    repository = os.environ["GH_REPO"]
    manifest = json.loads((DIST / MANIFEST_NAME).read_text(encoding="utf-8"))
    commit = manifest["commit"]
    tag = manifest["tag_name"]
    expected_tag = f"v{manifest['source_date'][:10].replace('-', '.')}-{commit[:12]}"
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or tag != expected_tag:
        raise ValueError("Invalid release identity.")
    if commit != os.environ["GITHUB_SHA"]:
        raise ValueError("The artifact does not belong to this workflow commit.")
    digest, size = pdf_digest(DIST / PDF_NAME)
    if manifest["schema_version"] != 1 or manifest["pdf"] != {
        "filename": PDF_NAME, "sha256": digest, "size_bytes": size
    }:
        raise ValueError("The PDF does not match the release manifest.")

    # A rerun of an older workflow must not replace a newer release as Latest.
    current = json.loads(gh("api", f"repos/{repository}/git/ref/heads/master"))
    if current["object"]["sha"] != commit:
        print("master has advanced; the newer workflow will publish its version.")
        return

    existing = release_for_tag(repository, tag)
    if existing is not None and not existing["draft"]:
        assets = {asset["name"] for asset in existing["assets"]}
        if not {PDF_NAME, MANIFEST_NAME}.issubset(assets):
            raise ValueError("The published release is missing required assets.")
        print(f"This commit is already published: {existing['html_url']}")
        return

    notes = DIST / "release-notes.md"
    notes.write_text(
        "Digital Electronics notes for EEEN11102, compiled from the sources below.\n\n"
        f"- Source commit: {commit}\n"
        f"- Source date: {manifest['source_date']}\n"
        f"- PDF: `{PDF_NAME}`\n"
        f"- PDF SHA-256: `{digest}`\n\n"
        "Download the PDF to read the notes. The source archives contain the "
        "LaTeX project. `notes-release.json` describes this PDF for website integration.\n",
        encoding="utf-8",
    )
    if existing is None:
        gh("release", "create", tag, "--repo", repository,
           "--target", commit, "--draft", "--title",
           f"Digital Electronics Notes | {tag}", "--notes-file", str(notes))

    # Only a draft is modified. Failed uploads never replace the public PDF.
    gh("release", "upload", tag, str(DIST / PDF_NAME), str(DIST / MANIFEST_NAME),
       "--repo", repository, "--clobber")
    uploaded = release_for_tag(repository, tag)
    if uploaded is None:
        raise RuntimeError(
            "The draft release could not be found after uploading its files. "
            "It has not been published; retry the workflow."
        )
    sizes = {asset["name"]: asset["size"] for asset in uploaded["assets"]}
    if any(sizes.get(name) != (DIST / name).stat().st_size
           for name in (PDF_NAME, MANIFEST_NAME)):
        raise ValueError("Incomplete release upload; the release remains a draft.")
    # master may have advanced during the upload as well.
    current = json.loads(gh("api", f"repos/{repository}/git/ref/heads/master"))
    if current["object"]["sha"] != commit:
        print("master advanced during upload; this release remains a draft.")
        return
    gh("release", "edit", tag, "--repo", repository, "--draft=false", "--latest")
    url = f"https://github.com/{repository}/releases/tag/{tag}"
    print(f"Published {url}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(f"Published [{tag}]({url}) with `{PDF_NAME}`.\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare").add_argument("pdf", type=Path)
    commands.add_parser("publish")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.pdf)
    else:
        publish()
