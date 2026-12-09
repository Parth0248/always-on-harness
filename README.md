# Relay

Relay is a small, single-user personal agent that runs on a server. A browser message or a timer wakes a worker, the worker calls a coding SDK, and the result waits in an outbox. The console can close while the server continues to work.

[Watch the walkthrough and demo on YouTube](https://youtu.be/0Q6HhOGz8ZM)

[Download the walkthrough, browser replay, captions, and transcript](https://github.com/Parth0248/always-on-harness/releases/tag/v0.1.0)

## Run locally

Requires Python 3.11+ with SQLite 3.35+. Python 3.13 is used in CI and the container. The default demo runner uses the standard library and runs without provider credentials.

```sh
python -m harness
```

Open [the console](http://127.0.0.1:8765) and paste the token from `.state/access-token`. Leave the process running while testing timers. Use `python -m harness --data /path/to/state --port 8766` to change the database directory and port. You can supply a pre-generated access token through `RELAY_TOKEN` instead. Keep the token and data directory private.

### Follow the demo

1. In **Memory**, save `project` as `Northstar release` and `next step` as `Run cache regression tests before tagging the release.`
2. In **Overview**, queue `Summarize my project`. Find the request in **Inbox** and its reply in **Outbox**.
3. In **Timers**, schedule the same prompt with a short delay. Set a repeat interval for a recurring timer or leave the field blank for one run. Close the browser or restart the server with the same data directory. On return, look for a timer event and its reply.
4. Queue `Draft a handoff for the cache cleanup`. Inspect its filename and full Markdown in **Approvals**, then approve and download it. Queue a second handoff and deny it. **Outbox** shows both decisions.

To run this scenario in an isolated browser and a temporary database, install Playwright and its browser.

```sh
python -m pip install -r requirements-demo.txt
python -m playwright install chromium
python scripts/demo.py
```

Use `--browser msedge` or `--browser chrome` for an installed browser. Add `--capture .build/footage --record` to save the screenshots and recording. The test checks the timer after a process restart, the pre-approval download response, the downloaded bytes, the denial, the surviving history, and the mobile layout.

## Run with Claude

The Claude adapter wraps the Claude Agent SDK. Install the pinned SDK in your Python environment and configure supported SDK authentication for that environment. For a server, provide an Anthropic API key using your secret manager or protected environment. `CLAUDE_MODEL` optionally selects a model. A run sends the current request, its source, and up to twelve recent notes to the provider.

```sh
python -m pip install -r requirements-claude.txt
python -m harness --runner claude
```

Use the same browser console. You can ask for a coding plan, paste a snippet for review, or request an export. The adapter starts each run in an empty temporary directory with the built-in SDK tools and external MCP servers disabled. The SDK returns a structured reply and, optionally, a proposed Markdown file. An operator approves or denies the exact file at the harness boundary. Provider calls can recur after a process crash or lease expiry. Replies and exported artifacts are fenced by the current attempt.

To verify a live SDK reply through the harness, run `python scripts/demo.py --claude-smoke` after configuring provider authentication and installing the browser requirements. The scripted request asks for the result of a small Python expression.

## Keep it running on a server

```sh
docker compose up -d --build --wait
docker compose exec -T relay cat /var/lib/relay/access-token
```

The container runs as a dedicated non-root user with a read-only root filesystem. The `relay-data` volume holds the database and token. Docker's `unless-stopped` restart policy starts Relay again after a process exit or Docker restart, subject to manual stops. For a remote server, connect through an SSH tunnel from your workstation and open the same local console address.

```sh
ssh -L 8765:127.0.0.1:8765 user@server
```

To enable the Claude build, copy `.env.example` to `.env`, set `INSTALL_CLAUDE=1` and `RELAY_RUNNER=claude`, and supply your key using a protected environment. Rebuild with `docker compose up -d --build --wait`. Use `docker compose logs -f relay` for startup and worker diagnostics. Keep the named volume when recreating the container. For a backup, stop the service briefly and back up the volume or use SQLite's online backup API.

## How the pieces fit

```mermaid
flowchart LR
    Browser --> Inbox
    Timer --> Inbox
    Inbox --> Worker
    Memory --> Worker
    Worker --> Runner["Coding SDK"]
    Runner --> Plan["Validated plan"]
    Plan --> Outbox
    Plan --> Approval
    Operator --> Approval
    Approval --> Outbox
    Approval --> Artifact["Approved Markdown"]
```

| Piece | Implementation |
| --- | --- |
| Inbox | A durable row per browser request or scheduled occurrence. A worker claims the oldest eligible event with a 75-second lease. A stopped worker’s lease can be reclaimed up to three total attempts. |
| Timers | One-time or recurring schedules. Queueing an event and advancing its timer share a transaction. On restart a missed recurring window yields one catch-up event, and the cadence resumes. |
| Memory | Up to 40 owner-edited key/value notes. New runs receive the 12 most recently updated notes. Save the same key to update a note. |
| Permissions | An authenticated owner reviews an immutable filename and body. Approval, artifact, and receipt commit together. Denial records a receipt, and the download API serves approved artifacts. Repeating the same decision is idempotent. |
| Outbox | Durable replies, errors, review notices, and decision receipts refer back to their inbox events. The web console shows the latest 40 entries. |

The scheduler can enqueue events while the SDK is busy. The worker's default SDK timeout is 60 seconds. The lease identifier is the event's incrementing attempt number. The completion transaction rejects expired leases and older attempts. Explicit SDK errors yield a visible failed event. Idle polls perform local database work and use zero provider calls.

### Attach another SDK

Implement the async `Runner` protocol in [runners.py](harness/runners.py) and register its constructor in `RUNNERS`. The adapter receives `{id, source, prompt}` and a dictionary of memory notes. Respond with a plain dictionary containing a nonempty `reply` and `export` set to `null` or an object with `filename` and `content`. Relay validates that schema and accepts one Markdown export per event. Give a new adapter the same side-effect boundary so provider retries can leave one durable outcome.

### Interface and storage

The console is a loopback-oriented HTTP service for one owner. Each state read, mutation, and download uses `Authorization: Bearer <token>`. All mutations accept JSON. An unauthenticated `GET /healthz` reports whether both background loops are alive. Requests, notes, draft Markdown, and results persist as local SQLite data. The console keeps the token in tab session storage until **Lock console** or the tab session ends.

| Method and path | Input |
| --- | --- |
| `GET /api/state` | Console state |
| `POST /api/inbox` | `prompt` |
| `POST /api/timers` | `label`, `prompt`, `delay` in seconds, optional `interval` |
| `POST /api/timers/{id}/cancel` | Empty object |
| `POST /api/memory` | `key`, `value` |
| `POST /api/memory/delete` | `key` |
| `POST /api/approvals/{id}/decision` | `decision` of `approved` or `denied` |
| `GET /api/artifacts/{id}` | The associated approval ID |

## Verification and media

```sh
python -m unittest discover -s tests -v
python scripts/demo.py
```

The unit suite exercises competing timer ticks, lease expiration and stale workers, exhaustion, duplicate approvals, input validation, authenticated access, and denial. The browser test and optional live Claude test use the application’s normal HTTP entry points. See [the media build notes](docs/media.md) for rendering the walkthrough and its timed captions.

Design references are [NeuralAgent](https://github.com/avbiswas/neural-agent), [the Neural Breakdown walkthrough](https://youtu.be/qk2WqjDtAEM), [Anthropic’s always-on agent guide](https://claude.com/resources/articles/building-always-on-agents), and [the Claude Agent SDK Python reference](https://code.claude.com/docs/en/agent-sdk/python).
