#!/usr/bin/env python3
"""Validate the static Alaco package registry metadata."""

from __future__ import annotations

import json
import argparse
import re
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "packages"
PACKAGE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*\Z")
SEMVER = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?\Z"
)
SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")
REGISTRY = "alaco-lang/pkg-registry"


class ValidationError(Exception):
    pass


def load_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValidationError(f"{path.relative_to(ROOT)}: {error}") from error
    if not isinstance(value, dict):
        raise ValidationError(f"{path.relative_to(ROOT)}: expected a JSON object")
    return value


def valid_semver(version: object) -> bool:
    return isinstance(version, str) and SEMVER.fullmatch(version) is not None


def validate_immutable_history() -> None:
    result = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "origin/main", "packages"],
        check=True,
        capture_output=True,
        text=True,
    )
    previous_files = [
        line for line in result.stdout.splitlines() if line.endswith(".json")
    ]
    for relative_path in previous_files:
        path = ROOT / relative_path
        if not path.is_file():
            raise ValidationError(f"{relative_path}: published package metadata cannot be removed")
        previous = subprocess.run(
            ["git", "show", f"origin/main:{relative_path}"],
            check=True,
            capture_output=True,
            text=True,
        )
        old_package = json.loads(previous.stdout)
        current_package = load_json(path)
        current_versions = {
            release.get("version"): release
            for release in current_package.get("versions", [])
            if isinstance(release, dict)
        }
        for old_release in old_package.get("versions", []):
            version = old_release.get("version")
            current_release = current_versions.get(version)
            if current_release is None:
                raise ValidationError(f"{relative_path}: published version {version} cannot be removed")
            for field in ("sha256", "download"):
                if current_release.get(field) != old_release.get(field):
                    raise ValidationError(
                        f"{relative_path}: published version {version} cannot change {field}"
                    )


def validate(check_releases: bool = False) -> list[str]:
    index = load_json(ROOT / "index.json")
    entries = index.get("packages")
    if not isinstance(entries, list):
        raise ValidationError("index.json: 'packages' must be an array")

    indexed: dict[str, dict] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValidationError("index.json: every package entry must be an object")
        name = entry.get("name")
        if not isinstance(name, str) or not PACKAGE_NAME.fullmatch(name) or name == "std":
            raise ValidationError(f"index.json: invalid package name {name!r}")
        if name in indexed:
            raise ValidationError(f"index.json: duplicate package {name!r}")
        if not valid_semver(entry.get("latest")):
            raise ValidationError(f"index.json: {name!r} has an invalid latest version")
        if not isinstance(entry.get("description", ""), str):
            raise ValidationError(f"index.json: {name!r} description must be a string")
        indexed[name] = entry

    if list(indexed) != sorted(indexed):
        raise ValidationError("index.json: package entries must be sorted by name")

    metadata_files = sorted(
        path for path in PACKAGES.glob("*.json") if path.name != "index.json"
    )
    metadata_names = {path.stem for path in metadata_files}
    if metadata_names != set(indexed):
        missing = sorted(set(indexed) - metadata_names)
        unindexed = sorted(metadata_names - set(indexed))
        raise ValidationError(
            f"package index mismatch (missing metadata: {missing}; unindexed metadata: {unindexed})"
        )

    validated: list[str] = []
    for path in metadata_files:
        package = load_json(path)
        name = path.stem
        if package.get("name") != name:
            raise ValidationError(f"{path.relative_to(ROOT)}: package name does not match filename")
        for field in ("description", "repository"):
            if field in package and not isinstance(package[field], str):
                raise ValidationError(f"{path.relative_to(ROOT)}: {field} must be a string")

        versions = package.get("versions")
        if not isinstance(versions, list) or not versions:
            raise ValidationError(f"{path.relative_to(ROOT)}: 'versions' must be a non-empty array")
        seen: set[str] = set()
        for release in versions:
            if not isinstance(release, dict):
                raise ValidationError(f"{path.relative_to(ROOT)}: release entries must be objects")
            version = release.get("version")
            if not valid_semver(version):
                raise ValidationError(f"{path.relative_to(ROOT)}: invalid release version {version!r}")
            if version in seen:
                raise ValidationError(f"{path.relative_to(ROOT)}: duplicate release {version}")
            seen.add(version)
            checksum = release.get("sha256")
            if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
                raise ValidationError(f"{path.relative_to(ROOT)}: {version} has an invalid SHA-256")
            if not isinstance(release.get("yanked", False), bool):
                raise ValidationError(f"{path.relative_to(ROOT)}: {version} yanked must be boolean")

            expected_asset = f"{name}-{version}.tar.gz"
            expected_tag = f"{name}-v{version}"
            download = release.get("download")
            parsed = urlparse(download) if isinstance(download, str) else None
            expected_path = f"/{REGISTRY}/releases/download/{expected_tag}/{expected_asset}"
            if (
                parsed is None
                or parsed.scheme != "https"
                or parsed.netloc != "github.com"
                or parsed.path != expected_path
                or parsed.query
                or parsed.fragment
            ):
                raise ValidationError(f"{path.relative_to(ROOT)}: {version} has an invalid release URL")
            if check_releases:
                release_url = f"https://api.github.com/repos/{REGISTRY}/releases/tags/{expected_tag}"
                headers = {
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "alaco-registry-validator",
                }
                if token := os.environ.get("GITHUB_TOKEN"):
                    headers["Authorization"] = f"Bearer {token}"
                request = Request(release_url, headers=headers)
                try:
                    with urlopen(request, timeout=20) as response:
                        release_data = json.load(response)
                except Exception as error:  # urllib exposes HTTP and transport failures separately.
                    raise ValidationError(f"{path.relative_to(ROOT)}: GitHub release {expected_tag!r} is unavailable: {error}") from error
                assets = release_data.get("assets", [])
                if release_data.get("tag_name") != expected_tag or not any(
                    asset.get("name") == expected_asset
                    and asset.get("state") == "uploaded"
                    and asset.get("browser_download_url") == download
                    for asset in assets
                ):
                    raise ValidationError(f"{path.relative_to(ROOT)}: GitHub release {expected_tag!r} is missing {expected_asset!r}")

        latest = package.get("latest")
        if latest not in seen:
            raise ValidationError(f"{path.relative_to(ROOT)}: latest must reference a published version")
        summary = indexed[name]
        if summary.get("latest") != latest:
            raise ValidationError(f"index.json: {name!r} latest version does not match package metadata")
        if summary.get("description", "") != package.get("description", ""):
            raise ValidationError(f"index.json: {name!r} description does not match package metadata")
        validated.append(name)
    return validated


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-releases", action="store_true", help="check that every referenced GitHub release asset exists")
    parser.add_argument("--verify-immutable", action="store_true", help="reject changes to previously published release identities")
    arguments = parser.parse_args()
    try:
        if arguments.verify_immutable:
            validate_immutable_history()
        names = validate(check_releases=arguments.verify_releases)
    except ValidationError as error:
        print(f"Registry validation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
    print(f"Registry validation passed ({len(names)} packages).")
