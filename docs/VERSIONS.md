# QuantDesk version history

Each source link opens a fixed Git commit. The pull request links show the changes and checks. For a version still in review, use the exact commit listed in its pull request. A draft is a preview.

| Version | Source snapshot | Pull request | Change |
| --- | --- | --- | --- |
| 0.8.3 | [`df3c8ee3`](https://github.com/acodingchungus/quantdesk-market-structure/tree/df3c8ee3314ede640d99c0643f73ee3f1b2e771e) | [#12](https://github.com/acodingchungus/quantdesk-market-structure/pull/12) | Audited daily research foundation |
| 0.8.2 | [`56c0ec45`](https://github.com/acodingchungus/quantdesk-market-structure/tree/56c0ec45030b10fffe9d697c13f6fa4c6b1377c2) | [#11](https://github.com/acodingchungus/quantdesk-market-structure/pull/11) | Cross-asset confirmation |
| 0.8.1 | [`b91bec8c`](https://github.com/acodingchungus/quantdesk-market-structure/tree/b91bec8ce9189b60137631c464396c0a1f31b962) | [#10](https://github.com/acodingchungus/quantdesk-market-structure/pull/10) | Adaptive Cross-Market layout |
| 0.8.0 | [`93e6a8a3`](https://github.com/acodingchungus/quantdesk-market-structure/tree/93e6a8a30123b17cd1778d799d78be39a2c8070b) | [#10](https://github.com/acodingchungus/quantdesk-market-structure/pull/10) | Cross-Market and watchlists |
| 0.7.3 | [`53d93ed1`](https://github.com/acodingchungus/quantdesk-market-structure/tree/53d93ed115acb9dc65ec3eb5ae0e60d6ada4be5b) | [#9](https://github.com/acodingchungus/quantdesk-market-structure/pull/9) | Replay performance |
| 0.7.2 | [`34099401`](https://github.com/acodingchungus/quantdesk-market-structure/tree/3409940134079406312a6014a90cc3e94e126ef1) | [#8](https://github.com/acodingchungus/quantdesk-market-structure/pull/8) | Multi-asset backfill |
| 0.7.1 | [`219055ef`](https://github.com/acodingchungus/quantdesk-market-structure/tree/219055ef8f476a7faa6b6cef8b299df8c83687ca) | [#7](https://github.com/acodingchungus/quantdesk-market-structure/pull/7) | Credentials and replay |
| 0.7.0 (restored) | [`3eed1a99`](https://github.com/acodingchungus/quantdesk-market-structure/tree/3eed1a995816b6b5602a4efc9cea7a3e5f7c3781) | [#6](https://github.com/acodingchungus/quantdesk-market-structure/pull/6) | Restored the missing research module |
| 0.7.0 (original) | [`5b491ee8`](https://github.com/acodingchungus/quantdesk-market-structure/tree/5b491ee8ef29190fd66a78a8d5c9b3f2be86f23a) | [#5](https://github.com/acodingchungus/quantdesk-market-structure/pull/5) | First research engine merge |
| 0.6.3 | [`cdc915f4`](https://github.com/acodingchungus/quantdesk-market-structure/tree/cdc915f4a9d807d0e2834be9dbb541012a3d8fc1) | [#4](https://github.com/acodingchungus/quantdesk-market-structure/pull/4) | SIP archive |
| 0.6.2 | [`acedcbaa`](https://github.com/acodingchungus/quantdesk-market-structure/tree/acedcbaa968a65fe8dac6eee54cf7c972b5fb54e) | [#3](https://github.com/acodingchungus/quantdesk-market-structure/pull/3) | Midnight replay and restored modules |
| 0.6.1 | [`1c8325f8`](https://github.com/acodingchungus/quantdesk-market-structure/tree/1c8325f8d2b531294befd583ef437ed007e84ee5) | [#3](https://github.com/acodingchungus/quantdesk-market-structure/pull/3) | Graphite interface |
| 0.5.0 | [`c1522ac6`](https://github.com/acodingchungus/quantdesk-market-structure/tree/c1522ac6db9676b7d3bdca85b8efafffb99ee637) | [#2](https://github.com/acodingchungus/quantdesk-market-structure/pull/2) | Executed volume profile |
| 0.4.0 | [`17041f9e`](https://github.com/acodingchungus/quantdesk-market-structure/tree/17041f9e1a49f6bb0af2bef85369a3b2fe56c873) | [#1](https://github.com/acodingchungus/quantdesk-market-structure/pull/1) | Intraday replay |
| 0.3.1 | [`7fdac7ab`](https://github.com/acodingchungus/quantdesk-market-structure/tree/7fdac7ab7dfb29d879278de23ccaba735e3506e9) | Initial commit | Initial repository snapshot |

The index uses merge commits where available. The v0.6.1 and v0.8.0 links point to individual commits inside later pull requests. Earlier release notes may describe versions without a separate Git snapshot.

## Compare or restore a version

To inspect an older version, open its source link. To run that version alongside current work, use a separate worktree in a new directory under the ignored `outputs/` folder. For example, from the project root with Git access, these commands retrieve v0.8.3 without switching the current checkout.

```powershell
git fetch origin main
git worktree add --detach outputs/versions/v0.8.3 df3c8ee3314ede640d99c0643f73ee3f1b2e771e
```

Git restores the tracked source. Local datasets, keys, journals, reports and virtual environments stay separate. Use synthetic data or a separate data copy for old versions. To bring an old behavior back to main, propose the restoration on a new version branch and pull request. Keep the intervening history intact.

## Publishing a version

1. Check the remote default branch, existing version branches and pull requests. Start each new version from the current merged baseline on its own `feature/vX.Y.Z-description` branch. Never reuse a previous version's branch.
2. Test the changes, review the file list for private data, and publish one pull request for the version. Record the exact commit, tests, limitations and launch steps. Add follow-up commits to that version's open pull request without rewriting earlier commits.
3. Leave merging to the maintainer. Keep prior branches, tags and commits intact. Never force-push, move a published tag or reset a shared branch to roll back. Record each new merge in this index when preparing the next version.
