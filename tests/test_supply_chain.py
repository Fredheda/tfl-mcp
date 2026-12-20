"""Guards the supply-chain rules of this repo.

1. A 14-day install cooldown (`poetry.toml`) beside every `pyproject.toml`.
2. No `pip` or `pipx` install of a package without an exact `==` pin.
3. Every GitHub Action pinned by commit, with its release as a comment.
4. `function_app/requirements.txt` holds exact `==` pins only (no hashes, on
   purpose).
5. Every Docker image (a `FROM` base and a `docker run` image) carries its
   `@sha256:` digest.
"""

import re
import shlex
import subprocess
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Installed with `-r` because it pins every package with `==`, checked line by
# line below. It has no hashes on purpose: Azure's remote build installs it, and
# exact pins under the 14-day window were chosen over hashes for this file.
PINNED_REQUIREMENTS = {"function_app/requirements.txt"}
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
FROM_LINE = re.compile(
    r"^FROM\s+(?:--\S+\s+)?(?P<image>\S+)(?:\s+AS\s+(?P<alias>\S+))?\s*$",
    re.IGNORECASE,
)
RUN_OPTIONS_WITH_VALUE = {
    "-v",
    "--volume",
    "-w",
    "--workdir",
    "-e",
    "--env",
    "-u",
    "--user",
    "--entrypoint",
    "--name",
    "-p",
    "--publish",
}

USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")
PINNED_REF = re.compile(r"^[\w./-]+@[0-9a-f]{40}$")
PINNED_COMMENT = re.compile(r"^\s+#\s+v\d")
INSTALL_LINE = re.compile(r"\b(?:pip|pipx) install\b(?P<args>.*)")
EXACT_PIN = re.compile(r"^[A-Za-z0-9_.\[\]-]+==[0-9][A-Za-z0-9.]*$")
PINNED_LINE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][A-Za-z0-9.+!]*$")


def project_files(*pathspecs: str) -> list[Path]:
    """Tracked and new (not ignored) files that match the git pathspecs."""
    out = subprocess.run(
        [
            "git",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            *pathspecs,
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [REPO_ROOT / line for line in out.splitlines()]


def install_sources() -> list[Path]:
    return project_files(".github/workflows/*", "*Dockerfile", "*.sh")


def offending_lines(paths: list[Path], is_offender: Callable[[str], bool]) -> list[str]:
    found: list[str] = []
    for path in paths:
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if is_offender(line):
                found.append(f"{path.relative_to(REPO_ROOT)}:{number}: {line.strip()}")
    return found


def is_unpinned_use(line: str) -> bool:
    match = USES_LINE.match(line)
    if match is None or match["ref"].startswith("./"):
        return False
    pinned = PINNED_REF.match(match["ref"]) and PINNED_COMMENT.match(match["rest"])
    return not pinned


def has_loose_install(line: str) -> bool:
    match = INSTALL_LINE.search(line)
    if match is None:
        return False
    tokens = re.split(r"&&|\|\||[|;\\]", match["args"])[0].split()
    if "--dry-run" in tokens:
        return False
    loose = False
    index = 0
    while index < len(tokens):
        token = tokens[index].strip("\"'")
        if token == "-r":
            index += 1
            requirements = tokens[index].strip("\"'") if index < len(tokens) else ""
            loose = loose or requirements not in PINNED_REQUIREMENTS
        elif not token.startswith("-") and not EXACT_PIN.match(token):
            loose = True
        index += 1
    return loose


def test_every_pyproject_has_the_14_day_cooldown():
    missing = []
    for pyproject in project_files("*pyproject.toml"):
        poetry_toml = pyproject.with_name("poetry.toml")
        text = poetry_toml.read_text() if poetry_toml.exists() else ""
        has_section = re.search(r"^\[solver\]$", text, re.MULTILINE)
        has_window = re.search(r"^min-release-age = 14$", text, re.MULTILINE)
        if not (has_section and has_window):
            missing.append(str(poetry_toml.relative_to(REPO_ROOT)))
    assert missing == []


def test_pip_and_pipx_install_only_exact_versions():
    assert offending_lines(install_sources(), has_loose_install) == []


def is_loose_requirement(line: str) -> bool:
    text = line.strip()
    return bool(text) and not text.startswith("#") and not PINNED_LINE.match(text)


def test_pinned_requirements_hold_only_exact_pins():
    found: list[str] = []
    for name in sorted(PINNED_REQUIREMENTS):
        lines = (REPO_ROOT / name).read_text().splitlines()
        assert any(PINNED_LINE.match(line) for line in lines), f"{name} pins nothing"
        found += [f"{name}: {line}" for line in lines if is_loose_requirement(line)]
    assert found == []


def test_every_action_is_pinned_by_commit_with_its_release():
    found = offending_lines(project_files(".github/workflows/*"), is_unpinned_use)
    assert found == []


def dockerfile_bases(path: Path) -> list[str]:
    """Base images of a Dockerfile's stages: no stage aliases, no `scratch`."""
    stages = [
        match
        for line in path.read_text().splitlines()
        if (match := FROM_LINE.match(line.strip()))
    ]
    aliases = {match["alias"].lower() for match in stages if match["alias"]}
    return [
        match["image"]
        for match in stages
        if match["image"].lower() not in aliases | {"scratch"}
    ]


def docker_run_image(line: str) -> str | None:
    """The image of a `docker run` line, read after the options and their values."""
    text = line.strip()
    if text.startswith("#") or "docker run" not in text:
        return None
    tokens = shlex.split(text.split("docker run", 1)[1].rstrip("\\"))
    index = 0
    while index < len(tokens) and tokens[index].startswith("-"):
        index += 2 if tokens[index] in RUN_OPTIONS_WITH_VALUE else 1
    return tokens[index] if index < len(tokens) else None


def test_every_dockerfile_base_image_is_pinned_by_digest():
    found = [
        f"{path.relative_to(REPO_ROOT)}: {image}"
        for path in project_files("*Dockerfile")
        for image in dockerfile_bases(path)
        if not DIGEST.search(image)
    ]
    assert found == []


def test_every_docker_run_image_is_pinned_by_digest():
    found: list[str] = []
    for path in project_files(".github/workflows/*", "*.sh"):
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            image = docker_run_image(line)
            if image is not None and not DIGEST.search(image):
                found.append(f"{path.relative_to(REPO_ROOT)}:{number}: {image}")
    assert found == []
