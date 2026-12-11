# agent-toolkit

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Tools for coding agents.

| Folder | What it holds | Start here |
|--------|---------------|------------|
| [`pstack-out-of-tree/`](./pstack-out-of-tree/) | A framework for running [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) against a team's repository without adding files to it | [Quick Start](./pstack-out-of-tree/README.md#quick-start) |
| [`skills/`](./skills/) | Agent skills that work from any repository, such as `/capture` | [Install](./skills/README.md#install) |

The two install separately, and neither needs the other.

## Develop this repository

[`AGENTS.md`](./AGENTS.md) holds the rules. Before you open a pull request, run every check and test with the command CI runs:

```bash
./dev/run-all.sh
```

It runs the checks for the whole repository and the skills in `dev/`, and the framework's tests in `pstack-out-of-tree/dev/`.

`.github/workflows/dependabot-auto-merge.yml` merges Dependabot's patch and minor updates to this repository's own actions once every other check on the pull request has passed, and leaves major updates for a person. It runs only in this repository and does nothing for wrappers.
