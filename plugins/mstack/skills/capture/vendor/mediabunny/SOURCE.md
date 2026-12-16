# Mediabunny

`render.mjs` loads `mediabunny.min.mjs` into the browser to pack the frames it encodes with WebCodecs into an mp4 or webm file. The file ships with the skill, so capture needs no install beyond Playwright.

| Item | Value |
|---|---|
| Version | 1.66.5 |
| Package | https://www.npmjs.com/package/mediabunny/v/1.66.5 |
| File | `dist/bundles/mediabunny.min.mjs` from the npm tarball, unchanged |
| sha256 | `42d6f069c9a96836f97be3a93a5c4fdceb3695217e04a07bf345ae597c0dc9c4` |
| License | MPL-2.0, in `LICENSE` from the same tarball |

## Updating

1. In an empty folder outside the repository, run `npm pack mediabunny@<version>`. Pick a version at least two weeks old.
2. Check that the `integrity` it prints matches `npm view mediabunny@<version> dist.integrity`.
3. Unpack it with `tar -xzf mediabunny-<version>.tgz`. Copy `package/dist/bundles/mediabunny.min.mjs` and `package/LICENSE` here without changes.
4. Update the version, the package URL, and the sha256 in the table above. `plugins/mstack/tests/test-capture.sh` checks the sha256.
5. Run `CAPTURE_BROWSER_CACHE=~/.cache ./plugins/mstack/tests/test-capture.sh` and confirm that replay makes the video.
