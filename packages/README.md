# Package metadata

Each package has a json file named after its package name: `<package>.json`.

The file contains "name", "description", "repository", "latest", and a "versions" array. Each version record has "version", "sha256", "download", and optional "yanked" fields.

Release archives are attached to GitHub Releases with the asset name `<package>-<version>.tar.gz`. Archives are immutable once published.
