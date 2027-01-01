# Shuttle

When a coding agent says it finished, a caller still needs to know how the process ended, what changed in Git, and what evidence survived. Shuttle runs one command or agent under a time limit in a Linux workspace and writes a **receipt** the caller can inspect. A program can build on that receipt even when the run times out.

![The caller supplies a request and Git working copy. Shuttle checks the request, runs the executor inside a boundary, and records the ending and Git state. The caller reads the receipt.](docs/images/run.svg)

**Read one example.** The [sample request](contract/samples/requests/plain.json) gives a command 30 seconds. In the [sample timeout receipt](contract/samples/outcomes/time-limit.json), `ending` is `time_limit` and `everything_stopped` is true. Those are observations Shuttle records for this example. An agent's own account of what it built belongs in a separate part of the receipt.

## What works today

Shuttle has command, Codex, pi and Claude drivers. The pi driver has been exercised with a stand-in. A systemd user scope controls the run's lifetime and optional memory cap. Inside it, bubblewrap controls which files the executor can see and change. The boundary is designed for cooperative tools. Running requires Python 3.12 or later, Linux, systemd 254 or later with a user manager, Git, bubblewrap and `setsid` (util-linux). A strict box needs bubblewrap 0.8.0 or later. Endpoint runs also need `socat`, `setpriv` and the system Python at `/usr/bin/python3`. A request may name a branch of the repository as its destination; the run then writes its closing commit there (or to `shuttle/<request id>`), as [the boundary document](docs/boundary.md) says. Without a destination the change stays in the place and its freeze reference.

- **Inspect a request** with `python3 -m shuttle check <request.json>`. This runs the configured gates and reports refusals without starting the executor or claiming the request ID.
- **Summarize token use** with `python3 -m shuttle usage <records-folder>`, which reads existing receipts.
- **Execute it** with `python3 -m shuttle run <request.json>`. The [caller contract](contract/README.md) has the schemas, sample records and version history. Paths in the samples stand for resources the caller supplies.
- **Ask a run to stop** with `python3 -m shuttle stop <records folder> <request id> <reason> [--wait <seconds>]`. It leaves a stop record that the run looks for, and the run ends itself.
- **Ask about a run** with `python3 -m shuttle status <records folder> <request id>`. It answers `running`, `ended` or `lost`, and a run that was killed is closed with a late outcome record.
- **Close killed runs** with `python3 -m shuttle sweep <records folder>`. It closes the runs a killed Shuttle left open in that folder, a bounded number at a time.

[Treadle](https://github.com/mlutton/treadle) uses Shuttle several times for one work item. Shuttle answers “How did this run end?” Treadle combines those answers with check results and a judge's verdict to decide how the work item ended.

## Explore the design

| If you want to understand… | Start here |
| --- | --- |
| What each driver runs and how a session works | [Requests and executor calls](docs/runs.md) |
| What a run can access and how its limits work | [The execution boundary](docs/boundary.md) |
| What changed and what the receipt can establish | [Records and evidence](docs/records.md) |
| Why these choices were made | [Design decisions](docs/decisions/README.md) · [Glossary](GLOSSARY.md) |

## Pools

If a run is refused because of a host limit, see [pool configuration, concurrent runs and quota pacing](docs/pools.md).

## Checking a change

Start with the [contributor checks](docs/checks.md) for setup, the test suite and fault testing. The [change process](docs/process.md) describes review and merge.

## The per-run report

The hosted tests job measures coverage in the check itself and publishes its report in the job
summary and the `report` artifact. The base check runs without coverage and publishes the guard
file listing. See [the run report](docs/checks.md#the-per-run-report).
