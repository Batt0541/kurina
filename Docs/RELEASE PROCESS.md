# Releasing Kurina

## Before tagging

Merge the intended changes, including any version and changelog updates. Use a
clean checkout of the exact commit to ship. Check `git log -1` and confirm
`origin` points to the intended GitHub repository. The helper does not bump
versions, commit files or push a branch.

Run `bash scripts/release.sh --check` from the repository root with Python
3.12 and Bash. This runs the same checks as branch and pull request CI on
macOS. Python compilation, Bash syntax, JSON profile parsing, terminal
interaction boundaries and the full unittest suite must pass. The suite
includes the compatibility engine and UI architecture checks.

## Publish a new version

On macOS open **RELEASE_KURINA.command**, enter a new tag and confirm the
displayed commit. Alternatively run the following command, replacing the
example with the intended version.

```bash
bash scripts/release.sh v0.8.3
```

This validates locally, creates an annotated tag on HEAD and pushes that tag
to origin. Use your normal Git credentials. A successful push only starts
the release process. Any new tag push matching `v*` triggers the same workflow,
including tags pushed manually.

## Verify the release

Watch **Actions → Release**. The tagged revision runs the shared macOS checks
again. Only after success does the Ubuntu publishing job archive the event
commit using Git and create the release with the built-in GitHub token.
Validation has read-only contents access. Only publication has contents write
access. No repository secrets are required.

Check **Releases** for the matching tag and asset, for example
`Kurina-v0.8.3-Test.zip`. The ZIP contains the tagged files under `Kurina/`.
Local caches, untracked files and generated test outputs are excluded.
Compare the commit printed by `unzip -z Kurina-v0.8.3-Test.zip` with
`git rev-parse 'v0.8.3^{commit}'`.

## Recovery

- If the push failed after local tagging, verify the local tag and remote
  state before retrying with `git push origin refs/tags/v0.8.3`.
- A failed validation skips publication. Fix source problems in a new commit
  and use a fresh version. Never move or overwrite a published tag.
- For a transient Actions failure, inspect the run and any draft release
  before rerunning failed jobs. If upload failed, verify the draft and asset
  against the tag before completing publication. Existing releases are never
  overwritten by this workflow.
