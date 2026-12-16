# Press Relay

**One shift learns. The next checks the fix.** A support team can remember why a label import failed without copying the mailing list into shared memory. Built for [ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), challenge 02, Never Solve It Twice.

![Press Relay comparing two shifts on a one-column export](docs/overview.png)

## Watch the 78-second walkthrough

Open the [captioned video](docs/walkthrough.mp4) or download the repository and open [the video page](docs/index.html) in a browser. The page has five chapter links and twelve transcript entries. It also works as a static site with the docs folder as its root.

## Review in two minutes

Open **[report.html](docs/report.html)** locally in a desktop browser. The download is self-contained. The screen is a record of a completed benchmark. The Python runner below makes the live Meko calls.

1. Select **First visit** for One-column import. PR-310 shows a file that put six columns into one. Open **Show steps** to see the handbook check, review and publication of the repair to Meko.
2. Select **Repeat visit**. PR-316 came from another shift with different input bytes. It references PR-310. The evening agent still has to validate its own output. Click the label twice to see a postcode with leading zeroes.
3. Select **Held for review**. The first damaged file also contains vertical bars. A superficially similar fix cannot reconcile the headings. No proof is released.
4. Use **Compare without sharing** to switch from the first-versus-repeat comparison to a control with identical tickets and a new, unshared workspace.

## What changed between shifts

Two Python support agents use different Meko agent identities and a new conversation for every ticket. Their policy is deterministic. Meko's local search supplies the learned candidates. No generative model runs at inference time. The agents share the repair method, never the mailing rows.

- **Inspect** the file locally. Derive structural observations from delimiters, headers, line breaks and encodings. Search the Meko datapack with `context_search` before attempting repairs.
- **Learn** from an unfamiliar problem. Try six bounded readers and require one passing proposal. Retrieve its indexed handbook article. An approved fix goes through `memory_add` and `memory_promote`. The shared entry contains a structural observation, a repair identifier, a revision and a source ticket.
- **Reuse** only a promoted entry matching the known revision and a supported reader. Search rank cannot release a label. Parse the new bytes, check fields and unique references, and round-trip the proposed UTF-8 CSV. The support conversation records the synthetic subject, disposition and reference using `conversation_add_message`.
- **Hold** files with no verified repair or a declined review. Only approved new repairs become shared knowledge. The benchmark uses scripted approvals. Run with `--review` to make those decisions in the terminal.

## Recorded experiment

The corpus contains 40 different synthetic files. Six first visits establish the handbook cases, then 30 variations test reuse and four malformed files test refusal. Each repair family has six examples. Morning and evening use separate conversations. The paired experiment uses two new datapacks on one local engine, each indexed with the same six handbook articles. Each ticket runs once in each pack before the next ticket begins. The control searches the handbook and logs tickets but never teaches or reuses a repair. Each method goes first on 15 repeat visits.

| Median | First visits | Repeat visits with sharing | Same repeats without sharing |
| --- | ---: | ---: | ---: |
| Elapsed per ticket | 405.40 ms | 202.45 ms | 270.70 ms |
| Estimated context tokens | 265.5 | 52 | 265.5 |
| Recorded steps | 16 | 5 | 14 |
| Readers attempted | 6 | 1 | 6 |

In the recorded run all 30 repeat visits reused a morning repair. Sharing was faster on 29 of 30 matched pairs. Both configurations emitted the same 36 proofs containing 216 labels and held all four malformed files. The audit checks exact decoded rows against the fixture answers, including accents, field order, embedded newlines and leading zeroes. The agent never receives the fixture answers. Validation on a live file checks structure and round-trip integrity. A production operator would still need to confirm that a label represents the intended address.

Timing starts before conversation creation and stops after logging. Initial indexing, engine startup and display time are excluded. A step is a recorded event such as a reader attempt or a memory write. Estimated context means the length of the diagnosis, considered suggestions and relevant handbook text divided by four, rounded up per ticket. It excludes ignored hits and protocol fields. These are text-size estimates, not billing or model usage. The raw runs include separate Meko metrics and tool timings. See [shared run](evidence/share/run.json) and [control](evidence/control/run.json).

The six repair types are known in advance. The test measures cross-session reuse on familiar file structures. It does not establish performance on unknown formats. The reduction in steps was consistent across three experiments. Elapsed time depended on the machine workload.

### Why pair the inputs?

The first [sequential test](evidence/sequential/share/run.json) gave median times of 224.24 ms with sharing and [280.39 ms without](evidence/sequential/control/run.json). In a [second test](evidence/repeat/share/run.json), the order reversed to 298.22 ms with sharing and [260.34 ms without](evidence/repeat/control/run.json). A video encode overlapped part of the second test. The cause of the reversal was not isolated. The paired design above limits time drift by running both methods on each file in succession. The [full comparison](evidence/summary.json) retains all three results. The timings describe these particular runs. The clearest benefit was one verified reader attempt per repeat instead of six.

## Check the evidence locally

Use Python 3.11 or newer with the standard library. From the repository root, run

~~~sh
python3 -B -m unittest
python3 -B verify_release.py
~~~

The first command tests file handling and decision rules. The second reads all six run logs and 216 print proofs in [proofs.zip](proofs.zip) and checks the synthetic answers, source tickets and medians. It rebuilds the report in a temporary directory and checks that every byte matches [the published report](docs/report.html). No external account, model or Meko download is needed to review these results.

## Reproduce with a fresh Meko engine

Use a non-root Linux x86-64 account with Python 3.11+, GNU tar, executable temporary storage under `/var/tmp` and local loopback. Tested on Ubuntu under WSL. Download **meko-1.20261215.0-linux-x64.tar.gz** from [Yugabyte's official release](https://github.com/yugabyte/meko/releases/tag/meko-v1.20261215.0) into the project root. The helper verifies SHA-256 `fbc0fabc6de2c15aef7924df9595a8d022907346328f4a7d838c8152f9c02a84` before extracting the release. The binary and its models are not distributed here.

```sh
python3 -B reproduce.py meko-1.20261215.0-linux-x64.tar.gz experiment --paired
```

The helper needs a new output directory. It launches a temporary local engine with two isolated datapacks, passes that instance's token to its child process in memory, shuts down the engine and removes the temporary home. It does not run an installer, link a cloud account or change an existing agent configuration. The recorded tests ran in a loopback-only network namespace. The helper itself does not disable your network. The benchmark can take several minutes. Open `experiment/share/report.html` when the audit finishes. Each run gets fresh identifiers and timings. Use `--both` in place of `--paired` for the sequential design with two separate engine launches.

For operator review, use a new folder and run

```sh
python3 -B reproduce.py meko-1.20261215.0-linux-x64.tar.gz review --review
```

Type `APPROVE` to share a newly verified repair. Press Enter to withhold it. A later ticket still needs a review if no usable fix is available. Reviewer time is part of this interactive run. Use only the provided synthetic fixtures.

## Implementation and disclosure

- [preflight.py](preflight.py) supplies the six readers, diagnostics and fictional examples.
- [localmeko.py](localmeko.py) uses the local Meko MCP endpoint over loopback. [run.py](run.py) implements ticket policy, retrieval, review, recording and reporting.
- [viewer.html](viewer.html) is the report template. Open the generated report for the interactive results.
- [audit.py](audit.py) independently parses the proofs and checks the evidence. Negative tests include a stale repair revision, a very similar but invalid proposal and a declined review.

OpenAI Codex assisted with project design, implementation, fictional test data, interface, verification, documentation and the demo. All address examples are synthetic. The local context engine is [Yugabyte Meko](https://github.com/yugabyte/meko). No hosted inference service or production print system was used.
