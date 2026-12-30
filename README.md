# Alaco Package Registry

The official package registry for the [Alaco programming language](https://github.com/alaco-lang/alaco).

The registry is hosted entirely on GitHub:

- `index.json` contains the searchable package index.
- `packages/<name>.json` contains package metadata and immutable release records.
- GitHub Releases store the source archives as `<name>-<version>.tar.gz` assets.
- GitHub Actions validates every proposed registry change.

## Publishing

Package maintainers authenticate with GitHub CLI and run `alaco pkg publish` from a package directory. Alaco creates a GitHub Release, uploads the source archive, and opens a pull request containing the package metadata and index updates. The registry workflow validates the pull request. A registry maintainer reviews and merges it before the release appears in package searches and dependency resolution.

Publishing requires write access to this repository. Registry maintainers can manage repository collaborators through `alaco pkg owner`.

## Metadata format

`index.json` has a `packages` array. Each entry contains `name`, `latest`, and `description`:

```json
{
  "packages": [
    {
      "name": "example",
      "latest": "1.0.0",
      "description": "An example Alaco package."
    }
  ]
}
```

Each `packages/<name>.json` file contains `name`, `description`, `repository`, `latest`, and `versions`. Every version record contains `version`, `sha256`, `download`, and `yanked`:

```json
{
  "name": "example",
  "description": "An example Alaco package.",
  "repository": "https://github.com/example/example",
  "latest": "1.0.0",
  "versions": [
    {
      "version": "1.0.0",
      "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "download": "https://github.com/alaco-lang/pkg-registry/releases/download/example-v1.0.0/example-1.0.0.tar.gz",
      "yanked": false
    }
  ]
}
```

Run `python3 scripts/validate_registry.py` to validate the index and package metadata locally. The GitHub Actions workflow also checks that every referenced GitHub Release contains its expected archive asset and that previously published version checksums and download URLs remain unchanged.
