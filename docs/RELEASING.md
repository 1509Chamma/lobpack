# Releasing

## Two kinds of version

- **Package versions** follow semantic versioning: `MAJOR.MINOR.PATCH`. Until 1.0.0, a minor version may change the Python API.
- **File format versions** are separate. They are recorded inside each file: block tags such as `OBB6`, section tags such as `XTR1`, and the `schema` field in META. A package release may add a new file version, but **it must keep reading every older one**. Writers always write the newest stable version.

## Steps

1. Update `CHANGELOG.md`, the version in `pyproject.toml`, and `SPEC.md` if anything on disk changed.
2. Make sure CI is green, including the fuzz job.
3. Tag the release: `git tag vX.Y.Z && git push --tags`. The Wheels workflow builds wheels for Linux, macOS and Windows and an sdist, and uploads them as build artifacts.
4. **Publishing to PyPI.** The `publish` job in `.github/workflows/wheels.yml` is switched off (`if: false`). To turn it on, create the project on PyPI, add this repository as a trusted publisher there (environment name `pypi`), then remove `if: false`.

## Release rhythm

Release when there is something worth having, and at least every few months while the project is active. Security fixes are released as soon as they are ready.
