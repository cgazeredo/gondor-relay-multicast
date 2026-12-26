# Contributing to gondor-relay-multicast

You do not need to write code to help: telling us which TV, speaker or app works through the relay is just as useful as a fix.

## Before you start

- This project has a short [Code of Conduct](CODE_OF_CONDUCT.md).
- **Do not post private data.** Remove public IP addresses, MAC addresses, device names and serial numbers from logs and packet captures.
- Report security problems in private. See [SECURITY.md](SECURITY.md).
- Planning something big? Describe it in an issue first, so no work is wasted.
- Keep each pull request to one subject.

## What fits this project

The relay is small on purpose. These rules keep it that way:

- **No privileges:** it must run without root and without capabilities.
- **No dependencies** outside the Python standard library.
- **One way:** clients ask, devices answer. Client networks never see each other.
- **Everything received is untrusted:** new packet handling needs checks, and tests for malformed input.

## Development setup

You need Linux and Python 3.11 or newer. Docker is needed only for the end-to-end test. On Windows, use WSL.

```sh
git clone https://github.com/cgazeredo/gondor-relay-multicast.git
cd gondor-relay-multicast
```

Run the same checks as CI:

```sh
python3 -W error -m unittest discover -s tests -v
ruff check .
docker build -t gondor-relay-multicast:dev . && tests/lab/run.sh gondor-relay-multicast:dev
```

The end-to-end test creates containers and networks named `gondor-lab-*`, on `10.99.1.0/24` to `10.99.3.0/24`, and removes them at the end.

## Project layout

| Path | Purpose |
|---|---|
| `gondor_relay_multicast.py` | the whole relay, in one file |
| `tests/test_gondor_relay_multicast.py` | unit tests |
| `tests/lab/` | end-to-end test with a fake TV and fake phones |
| `examples/` | Docker Compose example |

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Make your change. Add or update tests when the behavior changes.
3. Update `CHANGELOG.md` under **Unreleased** if users will notice the change.
4. Open the pull request and fill in the template. CI must pass.

Pull requests are squash-merged and the title goes into the history, so make it a short command, like `Fix SSDP answers lost when two phones search at once`.

By contributing, you agree that your work is licensed under the [GPL-3.0](LICENSE), like the rest of the project.

## Releasing (maintainer)

1. Change `VERSION` in `gondor_relay_multicast.py`, and the image tag in `examples/docker-compose.yaml`.
2. Move the **Unreleased** section of `CHANGELOG.md` under the new version.
3. After CI passes on `main`, push a tag: `git tag v1.2.3 && git push origin v1.2.3`.

The release workflow runs the tests again, checks that the tag matches `VERSION`, publishes the amd64 and arm64 images to `ghcr.io`, and creates the GitHub release. The Git history also has the original project's releases, but their tags are not published here.
