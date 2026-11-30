"""Checks a release tag against the integration's version, and writes the release's notes.

Used by both release workflows (.gitea/workflows/release.yml and .github/workflows/release.yml):
    python3 scripts/release_notes.py <tag> <owner/repo on GitHub> <notes file>
(the tag is v<version>, whether the release was started from the Run workflow button or by pushing a tag).
The notes always point at the public copy on GitHub, also in a release made on Gitea.

Versions are dates: YYYY.M.D with no leading zeros (2026.11.29), and a fourth number from 2 for a second release on
the same day (2026.11.29.2). That is Home Assistant's own format, and it sorts correctly for the Marketplace and
for Python (see CONTRIBUTING.md). Anything else, pre-release suffixes included, is refused (VERSION_TAG below).

1. The tag must name the version everywhere the project carries it (manifest.json, and VERSION_FILES below), and
   CHANGELOG.md must have a section for it. A mismatch fails the release, so a zip is never published under the
   wrong version.
2. The notes are short install steps (the Marketplace, or the zip by hand, with the zip's own download address),
   then that version's section of CHANGELOG.md. Links in the changelog are relative to the repository; they're
   made absolute (at the tag) so they work on the release page.

Prints, for the workflow: "title=..." (v2026.11.29 -> "V2026.11.29").
Exits non-zero, with the reason, when the release must not go ahead.
"""

import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
# A release tag, matched in full: v or V, then YYYY.M.D (month 1-12, day 1-31, no leading zeros), then optionally
# a fourth number of 2 or more for a later release on the same day. Checked before the tag goes anywhere else.
VERSION_TAG = re.compile(r"[vV][0-9]{4}\.(1[0-2]|[1-9])\.(3[01]|[12][0-9]|[1-9])(\.([2-9]|[1-9][0-9]+))?")
DOMAIN = "truenas_apps"
NAME = "TrueNAS Apps"  # the name the Marketplace lists it under
ZIP = f"{DOMAIN}.zip"  # the same name in every release, so .../releases/latest/download/<ZIP> always works
# Every other place that carries the version, as (file, pattern whose first group is the version).
VERSION_FILES = []
EXTRA_ASSETS = []  # files published next to the zip, as (file name, what it is for)


def project_versions():
    """Every version the project carries, as {where: version}; they must all agree."""
    manifest = ROOT / "custom_components" / DOMAIN / "manifest.json"
    versions = {str(manifest.relative_to(ROOT)): json.loads(manifest.read_text())["version"]}
    for path, pattern in VERSION_FILES:
        found = re.findall(pattern, (ROOT / path).read_text(), re.M)
        if not found:
            versions[path] = None
        for index, version in enumerate(found):
            label = path if len(found) == 1 else f"{path} (#{index + 1})"
            versions[label] = version
    return versions


def version_parts(tag):
    """A version tag as numbers, for sorting: v2026.11.29.2 -> (2026, 11, 29, 2), v2026.11.29 -> (2026, 11, 29, 1).

    The first release of a day counts as 1, so it sorts before the day's second (.2). Raises ValueError for a tag
    that isn't a release tag.
    """
    if not VERSION_TAG.fullmatch(tag):
        raise ValueError(f"{tag!r} isn't a release tag (vYYYY.M.D, or vYYYY.M.D.N for a later release that day)")
    parts = [int(part) for part in tag[1:].split(".")]
    if len(parts) == 3:
        parts.append(1)
    return tuple(parts)


def changelog_section(version):
    """CHANGELOG.md's section for `version` (the text under "## <version>"), or None.

    The version has to match the heading's whole version: 2026.11.29 doesn't take 2026.11.29.2's section.
    """
    text = (ROOT / "CHANGELOG.md").read_text()
    heading = re.compile(rf"^## {re.escape(version)}[ \t]*$", re.M)
    start = heading.search(text)
    if not start:
        return None
    following = re.compile(r"^## ", re.M).search(text, start.end())
    end = following.start() if following else len(text)
    return text[start.end() : end].strip()


def absolute_links(text, repo, tag):
    """Relative links (README.md#install, docs/Installation.md...) as links to the repository at the tag."""

    def fix(match):
        target = match[2]
        if re.match(r"^[a-z]+:", target) or target.startswith("#"):
            return match[0]  # already absolute, or a link within the page
        path, _, anchor = target.partition("#")
        if path in ("", "README.md"):
            url = f"https://github.com/{repo}/tree/{tag}"
        else:
            url = f"https://github.com/{repo}/blob/{tag}/{path}"
        if anchor:
            url += "#" + anchor
        return f"[{match[1]}]({url})"

    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", fix, text)


def release_title(version):
    """The release's name on Gitea and GitHub: 2026.11.29 -> "V2026.11.29"."""
    return f"V{version}"


def install_steps(repo, tag):
    """How to install this release: the Marketplace first, the zip by hand as the alternative."""
    download = f"https://github.com/{repo}/releases/download/{tag}"
    steps = (
        "## Install\n\n"
        f"- **From the Marketplace**: **Settings → Marketplace**, search for "
        f"**{NAME}** and install it. If it's already installed, the Marketplace offers this release as an update.\n"
        f"- **By hand:** download **{ZIP}** below ({download}/{ZIP}), unzip it into `/config/custom_components/` "
        f"(you get `/config/custom_components/{DOMAIN}/`), and restart Home Assistant.\n"
    )
    for name, description in EXTRA_ASSETS:
        steps += f"- **{name}** ({download}/{name}): {description}\n"
    return steps + "\n[Installation](docs/Installation.md) has the details.\n\n"


def main():
    """Check the tag, write the notes file, and tell the workflow the release's title."""
    tag, repo, notes_file = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    if not VERSION_TAG.fullmatch(tag):
        sys.exit(f"{tag!r} isn't a release tag: use vYYYY.M.D (v2026.11.29), or vYYYY.M.D.N for a later one that day")
    version = tag[1:]
    versions = project_versions()
    if len(set(versions.values())) != 1:
        listed = ", ".join(f"{where} says {found}" for where, found in versions.items())
        sys.exit(f"The versions disagree ({listed}): make them match first")
    project = next(iter(versions.values()))
    if version != project:
        sys.exit(
            f"{version} isn't the integration's version ({project}): release {project}, or change the version first"
        )
    section = changelog_section(project)
    if not section:
        sys.exit(f"CHANGELOG.md has no section for {project}: add one first")

    notes = install_steps(repo, tag) + "## What's in it\n\n" + section + "\n"
    notes_file.write_text(absolute_links(notes, repo, tag))
    print(f"title={release_title(project)}")


if __name__ == "__main__":
    main()
