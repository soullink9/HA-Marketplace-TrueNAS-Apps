"""Release scripts: the version check and notes (scripts/release_notes.py), building and checking the zip
(scripts/build_package.py, scripts/check_package.py), and publishing on Gitea (scripts/publish_gitea_release.py)
against a fake Gitea server. These run in both release workflows, so a mistake here would stop or spoil a release.

Run:  pytest tests/test_release.py   (part of the whole suite; these checks need nothing but Python's standard
library and pytest, not Home Assistant)
"""

from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile

import pytest

sys.dont_write_bytecode = True  # keep __pycache__ out of the repository (and out of the zip built below)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_package  # noqa: E402,I001  (scripts/ is put on the path just above)
import check_package  # noqa: E402
import plan_github_releases  # noqa: E402
import release_notes  # noqa: E402

DOMAIN = "truenas_apps"
REPO = "soullink9/HA-Marketplace-TrueNAS-Apps"
ZIP = f"{DOMAIN}.zip"
TMP = Path(tempfile.mkdtemp())
VERSION = json.loads((ROOT / "custom_components" / DOMAIN / "manifest.json").read_text())["version"]


def check(ok, message):
    """One check: fails the test with ``message`` (which says what should hold) when ``ok`` is false."""
    assert ok, message


@pytest.fixture(autouse=True, scope="module")
def _temporary_files() -> Iterator[None]:
    """Delete the scratch folder once every check here has run."""
    yield
    shutil.rmtree(TMP, ignore_errors=True)


# --- release_notes.py: the tag must match every version in the project, and the notes give the zip's address ---
def notes_script(tag, root=ROOT):
    """Run release_notes.py (from `root`, a copy of the repository when a test changes files) for a tag."""
    notes = TMP / "notes.md"
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "release_notes.py"), tag, REPO, str(notes)],
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout, result.stderr


def repository_copy():
    """The files release_notes.py reads, copied somewhere a test can change them."""
    copy = Path(tempfile.mkdtemp(dir=TMP))
    paths = ["scripts/release_notes.py", "CHANGELOG.md", f"custom_components/{DOMAIN}/manifest.json"]
    paths += [path for path, _ in release_notes.VERSION_FILES]
    for path in paths:
        (copy / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, copy / path)
    return copy


def test_notes():
    """The version check, the notes and the release's title."""
    code, out, err = notes_script(f"v{VERSION}")
    notes = (TMP / "notes.md").read_text() if code == 0 else ""
    check(
        code == 0 and f"title={release_notes.release_title(VERSION)}" in out and "prerelease" not in out,
        f"the integration's own version: notes written, title given to the workflow ({out.strip()!r} {err.strip()!r})",
    )
    zip_url = f"https://github.com/{REPO}/releases/download/v{VERSION}/{ZIP}"
    check(
        zip_url in notes and "Marketplace" in notes,
        "notes say how to install: the Marketplace, or the zip's own address",
    )
    check(
        "## What's in it" in notes and release_notes.changelog_section(VERSION) is not None,
        "…then that version's changelog",
    )
    check(
        not re.search(r"\]\((?!https?:|#)", notes),
        "every link in the notes is absolute, so it works on the release page",
    )
    check(notes_script(f"V{VERSION}")[0] == 0, "a capital V works too")

    code, _, err = notes_script("v2026.1.5")
    check(code != 0 and "isn't the integration's version" in err, f"another version: refused ({err.strip()})")

    copy = repository_copy()
    manifest = copy / "custom_components" / DOMAIN / "manifest.json"
    data = json.loads(manifest.read_text())
    data["version"] = "2026.1.5"
    manifest.write_text(json.dumps(data))
    code, _, err = notes_script("v2026.1.5", copy)
    if release_notes.VERSION_FILES:
        check(code != 0 and "disagree" in err, f"one version changed and not the others: refused ({err.strip()[:90]})")
    else:
        check(
            code != 0 and "no section for 2026.1.5" in err,
            f"a version with no changelog section: refused ({err.strip()})",
        )

    copy = repository_copy()
    changelog = copy / "CHANGELOG.md"
    changelog.write_text(changelog.read_text().replace(f"## {VERSION}\n", f"## {VERSION}.2\n", 1))
    code, _, err = notes_script(f"v{VERSION}", copy)
    check(
        code != 0 and "no section" in err,
        f"only a {VERSION}.2 section: {VERSION} isn't taken for it ({err.strip()})",
    )

    check(release_notes.release_title("2026.11.29") == "V2026.11.29", "release title: V2026.11.29")


def test_version_format():
    """Only date versions are release tags, and they sort by number, part by part."""
    good = ["v2026.11.29", "V2026.1.5", "v2026.11.29.2", "v2026.11.29.10", "v2026.12.31"]
    bad = [
        "v2026.01.05",  # leading zeros: Python would read it as 2026.1.5, which no longer matches the tag
        "v2026.11.29-R2",  # a suffix: Home Assistant and the Marketplace sort it below 2026.11.29
        "v2026.11.29.1",  # the first release of a day has no fourth number
        "v2026.11.29.02",
        "v1.5.0",
        "v2026.13.1",
        "v2026.11.32",
        "v2026.11.0",
        "2026.11.29",
        "v2026.11.29\nx=1",  # would add a line to the workflow's outputs
        "v2026.11.29 ",
    ]
    check(all(release_notes.VERSION_TAG.fullmatch(tag) for tag in good), f"accepted: {', '.join(good)}")
    accepted = [tag for tag in bad if release_notes.VERSION_TAG.fullmatch(tag)]
    check(not accepted, f"refused: leading zeros, suffixes, .1, X.Y.Z, impossible dates, newlines ({accepted})")
    for tag in ("v2026.01.05", "v2026.11.29-R2"):
        code, _, err = notes_script(tag)
        check(code != 0 and "isn't a release tag" in err, f"release_notes.py refuses {tag}")
    ordered = ["v2026.2.1", "v2026.11.29", "v2026.11.29.2", "v2026.11.29.10", "v2026.11.30", "v2027.1.1"]
    check(
        sorted(sorted(ordered), key=release_notes.version_parts) == ordered,  # text order puts .10 before .2
        "sorted by number: 2026.11.29 < 2026.11.29.2 < 2026.11.29.10 < 2026.11.30",
    )
    check(
        re.fullmatch(r"(?:20[0-9]{2})\.(1[0-2]|[1-9])\.(3[01]|[12][0-9]|[1-9])(\.([2-9]|[1-9][0-9]+))?", VERSION),
        f"manifest.json's version {VERSION} is a date version",
    )
    first_heading = re.search(r"^## (.+)$", (ROOT / "CHANGELOG.md").read_text(), re.M)[1]
    check(first_heading in (VERSION, "Unreleased"), f"CHANGELOG.md starts with this version ({first_heading})")


# --- build_package.py and check_package.py: what installs as custom_components/<domain>/ ---------------------
def make_zip(name, files):
    """A zip with the given {name: content}."""
    path = TMP / name
    with zipfile.ZipFile(path, "w") as archive:
        for member, data in files.items():
            archive.writestr(member, data)
    return path


def built_files():
    """The real build's files, as {name: bytes}, to make broken copies of."""
    with zipfile.ZipFile(ROOT / "dist" / ZIP) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_package():
    """The real build passes; every kind of broken zip is refused."""
    first = build_package.build()
    first_bytes = first.read_bytes()
    check(check_package.problems_in(first) == [], f"the real build: dist/{ZIP} passes the install check")
    check(build_package.build().read_bytes() == first_bytes, "building again gives the same zip, byte for byte")
    good = built_files()
    check(all(name.startswith(f"{DOMAIN}/") for name in good), f"everything is inside {DOMAIN}/")
    check(not any("__pycache__" in name for name in good), "no __pycache__ in the zip")

    flat = {name.split("/", 1)[1]: data for name, data in good.items()}
    check(check_package.problems_in(make_zip("flat.zip", flat)) != [], f"files not inside {DOMAIN}/: refused")
    (TMP / "page.zip").write_text("<html>release page</html>")
    check(check_package.problems_in(TMP / "page.zip") != [], "a web page saved as .zip: refused")
    old = dict(good)
    manifest = json.loads(old[f"{DOMAIN}/manifest.json"])
    manifest["version"] = "0.0.1"
    old[f"{DOMAIN}/manifest.json"] = json.dumps(manifest)
    problems = check_package.problems_in(make_zip("old.zip", old))
    check(any("rebuild" in problem for problem in problems), "a zip of another version: refused")
    leftovers = {**good, f"{DOMAIN}/__pycache__/const.cpython-314.pyc": b"\0"}
    check(check_package.problems_in(make_zip("cache.zip", leftovers)) != [], "a zip with __pycache__ in it: refused")
    missing = {name: data for name, data in good.items() if name != f"{DOMAIN}/brand/icon.png"}
    check(check_package.problems_in(make_zip("noicon.zip", missing)) != [], "a zip without the icon: refused")
    no_licence = {name: data for name, data in good.items() if name != f"{DOMAIN}/LICENSE"}
    check(check_package.problems_in(make_zip("nolicence.zip", no_licence)) != [], "a zip without the licence: refused")
    small = {**good, f"{DOMAIN}/brand/icon@2x.png": good[f"{DOMAIN}/brand/icon.png"]}
    problems = check_package.problems_in(make_zip("small.zip", small))
    check(any("must be 512x512" in problem for problem in problems), f"an icon of the wrong size: refused {problems}")
    unsafe = {**good, f"{DOMAIN}/../evil.py": b""}
    check(check_package.problems_in(make_zip("unsafe.zip", unsafe)) != [], "a path climbing out with ..: refused")
    wrong_domain = dict(good)
    manifest = json.loads(good[f"{DOMAIN}/manifest.json"])
    manifest["domain"] = "something_else"
    wrong_domain[f"{DOMAIN}/manifest.json"] = json.dumps(manifest)
    check(
        check_package.problems_in(make_zip("domain.zip", wrong_domain)) != [], "a manifest for another domain: refused"
    )


# --- publish_gitea_release.py against a fake Gitea ------------------------------------------------------------
class FakeGitea(BaseHTTPRequestHandler):
    """Just enough of Gitea's release API: releases by tag, create, edit, delete and upload attachments."""

    releases = {}
    calls = []
    uploads = {}  # asset id -> (bytes, sent as "attachment", content type)
    next_id = 1

    def log_message(self, *args):
        """Keep the test's output to its results."""

    def reply(self, code, body=None):
        """Send a JSON reply."""
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        """Every method: check the token, then act like Gitea's release endpoints."""
        base = "/api/v1/repos/owner/repo"
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        FakeGitea.calls.append((self.command, self.path, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != "token secret":
            return self.reply(401, {"message": "token is required"})
        if not path.startswith(base):
            return self.reply(404, {"message": "not found"})
        path = path[len(base) :]
        if self.command == "GET" and path.startswith("/releases/tags/"):
            tag = path.rsplit("/", 1)[1]
            found = [release for release in FakeGitea.releases.values() if release["tag_name"] == tag]
            if found:
                return self.reply(200, found[0])
            return self.reply(404, {"message": "release not found"})
        if self.command == "POST" and path == "/releases":
            release = {**json.loads(body), "id": FakeGitea.next_id, "assets": []}
            FakeGitea.releases[release["id"]] = release
            FakeGitea.next_id += 1
            return self.reply(201, release)
        match = re.fullmatch(r"/releases/(\d+)(/assets(?:/(\d+))?)?", path)
        if not match or int(match[1]) not in FakeGitea.releases:
            return self.reply(404, {"message": "not found"})
        release = FakeGitea.releases[int(match[1])]
        if self.command == "PATCH" and not match[2]:
            release.update(json.loads(body))
            return self.reply(200, release)
        if self.command == "DELETE" and match[3]:
            release["assets"] = [asset for asset in release["assets"] if asset["id"] != int(match[3])]
            return self.reply(204)
        if self.command == "POST" and match[2] and not match[3]:
            boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
            part = body.split(b"--" + boundary)[1]
            head, content = part.split(b"\r\n\r\n", 1)
            name = self.path.split("name=")[1]
            asset = {"id": FakeGitea.next_id, "name": name}
            content_type = re.search(rb"Content-Type: ([^\r]+)", head)[1].decode()
            FakeGitea.uploads[asset["id"]] = (content[:-2], b'name="attachment"' in head, content_type)
            FakeGitea.next_id += 1
            release["assets"].append(asset)
            return self.reply(201, asset)
        return self.reply(405, {"message": "method not allowed"})

    do_GET = do_POST = do_PATCH = do_DELETE = handle_any


def test_publish(socket_enabled):
    """Create, update, refuse: the Gitea side of a release."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitea)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    gitea_url = f"http://127.0.0.1:{server.server_port}"
    files = [ROOT / "dist" / ZIP] + [ROOT / "dist" / name for _, name in build_package.EXTRA_COPIES]
    env = {**os.environ, "GITHUB_SERVER_URL": gitea_url, "GITHUB_REPOSITORY": "owner/repo", "RELEASE_TOKEN": "secret"}
    notes_script(f"v{VERSION}")
    notes = (TMP / "notes.md").read_text()

    def run_publish(title, extra_env=None, upload=files):
        command = [sys.executable, str(ROOT / "scripts" / "publish_gitea_release.py"), tag, "abc123", title]
        command += [str(TMP / "notes.md")] + [str(path) for path in upload]
        return subprocess.run(command, env={**env, **(extra_env or {})}, capture_output=True, text=True)

    tag = "v2026.1.9"
    result = run_publish("V2026.1.9")
    release = next(iter(FakeGitea.releases.values()), {})
    check(
        result.returncode == 0
        and release.get("tag_name") == "v2026.1.9"
        and release.get("target_commitish") == "abc123"
        and release.get("name") == "V2026.1.9"
        and release.get("body") == notes
        and release.get("prerelease") is False,
        f"new release: created with its tag on the released commit, title and notes ({result.stdout.strip()!r} {result.stderr.strip()!r})",
    )
    uploaded = {asset["name"]: FakeGitea.uploads[asset["id"]] for asset in release.get("assets", [])}
    check(
        sorted(uploaded) == sorted(path.name for path in files)
        and all(uploaded[path.name][:2] == (path.read_bytes(), True) for path in files),
        f'…and its files uploaded byte for byte, as Gitea\'s "attachment" field ({", ".join(sorted(uploaded))})',
    )
    check(uploaded.get(ZIP, (None, None, ""))[2] == "application/zip", "the zip is sent as application/zip")
    check(all(auth == "token secret" for _, _, auth in FakeGitea.calls), "every call carries the token")

    result = run_publish("V2026.1.9 again")
    check(
        result.returncode == 0
        and len(FakeGitea.releases) == 1
        and release["name"] == "V2026.1.9 again"
        and sorted(asset["name"] for asset in release["assets"]) == sorted(path.name for path in files),
        "run again for the same tag: the release is updated and its files replaced, not doubled",
    )

    result = run_publish("V2026.1.9", {"RELEASE_TOKEN": "wrong"})
    check(
        result.returncode != 0 and "401" in result.stderr,
        f"a token Gitea refuses: stops with Gitea's answer ({result.stderr.strip()[:80]})",
    )
    result = run_publish(
        "V2026.1.9 inside", {"GITHUB_SERVER_URL": "https://gitea.example.invalid", "GITEA_INTERNAL_URL": gitea_url}
    )
    check(
        result.returncode == 0 and release["name"] == "V2026.1.9 inside",
        "public address unreachable from the runner: GITEA_INTERNAL_URL is used instead",
    )
    result = run_publish("V2026.1.9", {"RELEASE_TOKEN": ""})
    check(
        result.returncode != 0 and "RELEASE_TOKEN" in result.stderr, "no token: stops and says which setting is missing"
    )
    result = run_publish("V2026.1.9", upload=[])
    check(
        result.returncode != 0 and "Nothing to upload" in result.stderr, "no files named: stops before touching Gitea"
    )
    calls_before = len(FakeGitea.calls)
    tag = "v1.9.0-beta"
    result = run_publish("V1.9.0 Beta")
    check(
        result.returncode != 0 and "isn't a release tag" in result.stderr and len(FakeGitea.calls) == calls_before,
        "a tag that isn't a date version: refused before touching Gitea",
    )
    server.shutdown()


# --- plan_github_releases.py: which releases GitHub still needs, after a push from Gitea's mirror ---
def test_plan():
    """Missing and draft releases are planned oldest first; "Latest" goes only to the newest version."""
    plan = plan_github_releases.plan
    tags = ["v1.5.0", "v2026.11.29", "v2026.11.29.10", "v2026.11.29.2", "v2026.12.1", "latest", "v2026.01.05"]
    releases = [{"tagName": "v1.5.0", "isDraft": False}, {"tagName": "v2026.11.29", "isDraft": True}]
    planned, skipped = plan(tags, releases)
    check(
        [entry["tag"] for entry in planned] == ["v2026.11.29", "v2026.11.29.2", "v2026.11.29.10", "v2026.12.1"]
        and not skipped,
        "every date tag without a published release (a draft counts as missing), oldest first by number; "
        "old X.Y.Z tags and other tags ignored",
    )
    check([entry["tag"] for entry in planned if entry["latest"]] == ["v2026.12.1"], "only the newest version is Latest")
    check(
        plan(["v2026.11.29"], [{"tagName": "v2026.11.29", "isDraft": False}]) == ([], []),
        "every release published: nothing to do",
    )
    planned, _ = plan(["v2026.11.28", "v2026.11.29"], [{"tagName": "v2026.11.29", "isDraft": False}])
    check(planned == [{"tag": "v2026.11.28", "latest": False}], "an older version published late isn't made Latest")
    planned, skipped = plan(["v2026.1.1", "v2026.1.2"], [], buildable=lambda tag: tag != "v2026.1.1")
    check(
        skipped == ["v2026.1.1"] and [entry["tag"] for entry in planned] == ["v2026.1.2"],
        "a tag without the scripts is left out",
    )

    # The script itself, in a real repository: an old tag from before scripts/, then two releases, one published.
    repo = Path(tempfile.mkdtemp(dir=TMP))
    git = ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "old"], check=True)
    subprocess.run([*git, "tag", "v2026.1.1"], check=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "release_notes.py").write_text("")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "scripts"], check=True)
    subprocess.run([*git, "tag", "v2026.1.2"], check=True)
    subprocess.run([*git, "tag", "v2026.1.3"], check=True)
    (repo / "releases.json").write_text(json.dumps([{"tagName": "v2026.1.2", "isDraft": False}]))
    outputs = repo / "outputs.txt"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "plan_github_releases.py"), "releases.json", str(outputs)],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    check(
        result.returncode == 0 and outputs.read_text() == 'releases=[{"tag": "v2026.1.3", "latest": true}]\n',
        f"the script writes the plan to the step's outputs ({result.stderr.strip() or outputs.read_text().strip()})",
    )
    check("::warning::v2026.1.1" in result.stdout, "…and warns, in the run's log, about the tag it can't build")


# --- the workflows: no telemetry, bash, pinned actions, nothing downloaded from GitHub on Gitea ------------------
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml")) + sorted(
    (ROOT / ".gitea" / "workflows").glob("*.yml")
)
EXPECTED_WORKFLOWS = 5  # update when a workflow is added or removed


def top_level_block(text, key):
    """The lines of a top-level YAML block (``env:``, ``defaults:``), without its heading (no YAML library needed)."""
    lines = text.splitlines()
    try:
        start = lines.index(f"{key}:")
    except ValueError:
        return []
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith((" ", "#")):
            break
        block.append(line.strip())
    return block


def test_no_telemetry():
    """Every workflow turns telemetry off at the top of its env: block (rule: no telemetry, ever)."""
    check(len(WORKFLOWS) == EXPECTED_WORKFLOWS, f"{EXPECTED_WORKFLOWS} workflows ({len(WORKFLOWS)} found)")
    for path in WORKFLOWS:
        env = [line for line in top_level_block(path.read_text(), "env") if line and not line.startswith("#")]
        check(
            env[:2] == ['GH_TELEMETRY: "false"', 'DO_NOT_TRACK: "1"'],
            f"{path.relative_to(ROOT)}: env starts with GH_TELEMETRY and DO_NOT_TRACK",
        )


def test_workflows():
    """bash everywhere, no actions on Gitea, actions pinned to a commit, actions/checkout never on pull requests."""
    for path in WORKFLOWS:
        text = path.read_text()
        name = path.relative_to(ROOT)
        check(top_level_block(text, "defaults")[:2] == ["run:", "shell: bash"], f"{name}: bash is the default shell")
        uses = re.findall(r"uses:\s*(\S+)", text)
        if ".gitea" in path.parts:
            check(not uses, f"{name}: no uses: (Gitea would download them from GitHub)")
            check(re.search(r"image: python:3\.14-trixie@sha256:[0-9a-f]{64}", text), f"{name}: image pinned by digest")
        check(all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", use) for use in uses), f"{name}: every action pinned by SHA")
        if any(use.startswith("actions/checkout@") for use in uses):
            check(
                "pull_request" not in text
                and text.count("persist-credentials: false") == text.count("actions/checkout@"),
                f"{name}: actions/checkout only where pull requests can't run it, without stored credentials",
            )
        installs = re.findall(r"pip install[^\n]*", text)
        check(
            all("--require-hashes" in line and "requirements-ci.txt" in line for line in installs),
            f"{name}: installs nothing but the hash-pinned requirements-ci.txt by itself",
        )
        runs_checks = re.search(r"run: scripts/check\.sh", text)
        if runs_checks:
            check(
                "scripts/install_test_requirements.sh" in text[: runs_checks.start()],
                f"{name}: installs the pinned test requirements (scripts/install_test_requirements.sh) before checking",
            )


def test_minimum_home_assistant_agrees():
    """The oldest Home Assistant release supported is the same everywhere it's written down."""
    hacs = json.loads((ROOT / "hacs.json").read_text())["homeassistant"]
    minimum = hacs.removesuffix(".0")
    places = {
        "README.md": r"\*\*Needs:\*\* Home Assistant (\d{4}\.\d+) or newer",
        "docs/Installation.md": r"\*\*Needs:\*\* Home Assistant (\d{4}\.\d+) or newer",
        "CONTRIBUTING.md": r"`hacs.json` says `(\d{4}\.\d+)\.0`",
    }
    check(re.fullmatch(r"\d{4}\.\d+\.0", hacs), f"hacs.json sets the minimum explicitly ({hacs})")
    for path, pattern in places.items():
        found = re.findall(pattern, (ROOT / path).read_text())
        check(found and set(found) == {minimum}, f"{path} says Home Assistant {minimum} ({found})")
    blueprints = sorted((ROOT / "blueprints").rglob("*.yaml")) if (ROOT / "blueprints").exists() else []
    for path in blueprints:
        check(f'min_version: "{hacs}"' in path.read_text(), f"{path.relative_to(ROOT)}: min_version {hacs}")
