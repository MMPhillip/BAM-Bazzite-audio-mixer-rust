# Rust channel-routing staging

This branch introduces a **standalone, dependency-free pure Rust routing planner** at `staging/rust-channel-routing.rs`. It is not yet hooked into the running daemon.

The planner handles stable channel identifiers, independent user-selected names, per-channel virtual sink names, multiple apps per channel, and an ordered CreateSink -> MoveStream plan. It refuses duplicate stream observations, duplicate channel/app assignments, and conflicts with observed BAM-owned sinks. It does not execute or delete audio resources or alter the default sink.

## Safety and release status
This is **NOT INSTALLABLE**, and is not a release of the full BAM mixer. Before enabling real graph mutations, a Rust PipeWire backend must:
- establish session-scoped ownership of every created sink and reject foreign nodes;
- watch node/registry events instead of polling, and verify node identity before stream moves;
- apply graph changes transactionally, with crash recovery and rollback;
- implement per-bus volumes and genuine PCM peak meters without Python/parec in the critical path;
- migrate the GTK UI to gtk-rs, and provide compatibility-safe installation and rollback.

The existing Python-based working mixer is unchanged. Tests are included with the code but are not reported as passing until run in a Rust toolchain.
