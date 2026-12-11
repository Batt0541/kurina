# Release Archive

Kurina’s Git history contains exact source snapshots recovered from the project workspace. The original packaged ZIPs are intended to be attached to matching GitHub Releases.

## Exact source/package snapshots available

| Version | Package timestamp | ZIP | SHA-256 | Git commit |
|---|---|---|---|---|
| v0.6.2.1 | 2026-09-05 01:52:26 | `Kurina-v0.6.2.1-Test.zip` | `2835fea35cb1195ec2afce40ae750880b3f8a0ab31a32a1cb1a629551fa9ccef` | `c9a550215dbc` |
| v0.6.2.2 | 2026-09-05 03:40:12 | `Kurina-v0.6.2.2-Test.zip` | `ca36d40b2f929b4c07b3ed608b5de2d6ffc2aed8745ae1f15f1e41bf4b51aabd` | `34b7cb656638` |
| v0.6.2.3 | 2026-09-05 04:30:32 | `Kurina-v0.6.2.3-Test.zip` | `31b7a4652caff5f14f85ee3e3cef206259157b9579850e63c15ad8c5bfa34503` | `fe9ba4505aa4` |
| v0.6.2.4 | 2026-09-27 03:22:46 | `Kurina-v0.6.2.4-Test.zip` | `d29a5825caadad5111b38a6853574cfa8ba9c256c5a17fe4754cddae5c4aab00` | `a3cf494faf1f` |
| v0.6.2.5 | 2026-10-03 01:50:18 | `Kurina-v0.6.2.5-Test.zip` | `3835a0f7a10ac5fe36c715e307a69d6a93ae3dd26fcbed69f7bed95788b7b19f` | `4a12fdebff30` |
| v0.6.2.6 | 2026-10-03 02:18:34 | `Kurina-v0.6.2.6-Test.zip` | `a2723425724d92b480f0d1588c4b3edd6a466e747812558d408d087fe4eaa28c` | `895cfd9f8892` |
| v0.6.2.7 | 2026-10-03 02:34:14 | `Kurina-v0.6.2.7-Test.zip` | `376fa805c0e2a06e77150b9a4019f8feab51b4b1a5f65cedf766f592d9af89ea` | `688e8541c46a` |
| v0.7.0 | 2026-10-03 16:31:58 | `Kurina-v0.7.0-Test.zip` | `b1a6dd176b337ac0ed039705e92f403ef28ea1e9115518b6b49cefda7ee31dde` | `c52965c886c4` |
| v0.7.1 | 2026-10-03 21:14:24 | `Kurina-v0.7.1-Test.zip` | `16ddcccaf82bb5804f313c03e61021764199b43aff9d3fdedd624620523e0778` | `cb0a516dc948` |
| v0.7.1.1 | 2026-10-03 22:40:00 | `Kurina-v0.7.1.1-Test.zip` | `fe96ef5057553f58ed996176dd3ee18ed2adae4138fa56fca83dceeb298fb09c` | `c44c5d8781fd` |
| v0.7.1.2 | 2026-10-03 23:28:28 | `Kurina-v0.7.1.2-Test.zip` | `3328f82ed5a98a2fc3fd3cf91b17e6b11ab18d409be9c4e2e9eceb1edbca55e0` | `1bc93df79be0` |
| v0.7.2 | 2026-10-07 21:32:24 | `Kurina-v0.7.2-Test.zip` | `1be39d4e459b60fa1885229be2b596366d540730cd05c735db69ae7ae82a0a2d` | `fc44629b6a7c` |
| v0.8.0 | 2026-10-12 21:23:02 | `Kurina-v0.8.0-Test.zip` | `2179c790c3b24c22275d606c4c47dde0c30ab6390cdec491ca4c551e2bc76560` | `d12d0bb5b142` |
| v0.8.1 | 2026-10-13 00:31:24 | `Kurina-v0.8.1-Test.zip` | `a994c07fce296ecb883620f9d365ad17ebcdb14b748c61f19219ae3c682d357e` | `146b966c5f84` |
| v0.8.2 | 2026-10-14 19:18:06 | `Kurina-v0.8.2-Test.zip` | `e6bd1055e6a9759dbc21748ce8649a7101b70cd9cc89f650113d230573b7e142` | `9f383412a732` |

## Earlier documented history

The current source tree retains changelogs for these older versions, but their original full source ZIPs were not available in the current project workspace and therefore were **not reconstructed as fake historical tags**:

v0.3.2, v0.4, v0.4.1, v0.4.1.1, v0.4.1.2, v0.4.1.3, v0.4.2, v0.4.2.1, v0.4.2.2, v0.4.2.3, v0.4.3, v0.4.4, v0.4.4.1, v0.5, v0.5.1, v0.5.2, v0.5.2.1, v0.5.3, v0.5.4, v0.5.4.1, v0.6, v0.6.1, v0.6.1.1, v0.6.1.2, v0.6.1.3, v0.6.2.

Their release notes remain available under [`Changelogs/`](../Changelogs/).

## Import policy

- Tags represent canonical Test releases, not intermediate Candidate packages.
- `v0.8.0-Candidate` is preserved separately as a prerelease archive but is not a canonical release tag.
- Python bytecode/cache artefacts are omitted from Git source history; the original ZIP assets remain byte-for-byte preserved.
- No user reports, local caches, credentials, or personal runtime state are imported into Git history.
