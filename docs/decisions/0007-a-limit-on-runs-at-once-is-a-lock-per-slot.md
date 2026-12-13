# A limit on runs at once is a lock held per slot, set by a file root owns

Status: accepted, 2026-12-10. Built with the change that adds this record; the [pool guide](../pools.md) says how it behaves.

## Context

Shuttle is one command per run, with no process that stays between runs. Nothing limited how many runs of an executor that spends a vendor's quota could go at once. A caller of Shuttle can be an agent, so a limit the caller can set or move is not a limit.

## Decision

1. **The count is of held locks.** Each run of a pool holds an exclusive lock on one slot file for the life of its process. The kernel gives the lock back however the process ends, so the count needs no clean-up, no age rule and no process id. A slot's content only says when its holder started, to work out a wait; it never says a slot is held.
2. **Counting and taking happen under one lock per pool**, so two runs cannot both take the last place. The wait for it is bounded.
3. **The limit is read from a fixed path that root owns**, and the slots are in a fixed folder. Nothing a caller sends or sets moves either. A file that is there and cannot be trusted refuses the run; no file means no limit, so a host that sets none is not changed.
4. **A refused run is refused, not queued.** The record says how long to wait. Waiting inside Shuttle would hold a process and a request open for work that has not started.
5. **The look comes before the gates**, so a refusal starts nothing.

## Alternatives considered

- **Count the runs' scopes with the service manager.** Not taken: a scope does not cover the whole of a run, and a count and a start cannot be made one step with it.
- **A count kept in a file.** Not taken: a killed run never gives its number back.
- **A limit in the request or the environment.** Not taken: the caller is what is limited.
- **A server that hands out places.** Not taken: Shuttle has none, and a lock held by the run's own process needs none.

## Consequences

- The limit stops accidents, not intent; the ways round it are listed in the [pool guide](../pools.md).
- It counts one user's runs on one host.
- A run that ends with something it started not seen stopped gives its slot back when Shuttle exits.
- The wait is a guess from a typical run's length that the host's owner gives, not a promise.
