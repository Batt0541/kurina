# Security and private data

Kurina source releases should not contain user reports, generated metadata cache contents, Application Support state, media files, or credentials.

TheTVDB credentials are obtained interactively by Kurina and are intended to live outside the repository (for example via macOS Keychain-backed application state). Do not commit credentials, tokens, private media paths or generated reports.

Before publishing a new release, run the test suite and a secret scan, then attach the packaged ZIP to the corresponding GitHub Release rather than committing ZIP binaries to normal Git history.
