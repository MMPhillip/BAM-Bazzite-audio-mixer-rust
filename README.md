# BAM Rust — Bazzite Audio Mixer

Early development workspace for a native Linux audio mixer.

> **Development status: model-only alpha.** This project does not yet route or modify actual audio. Do not install it as a replacement for the working Python BAM.

## Building and testing

```sh
cargo test --all-targets
cargo build --release
```

Optional read-only PipeWire registry probe on a Linux host with PipeWire development headers, pkg-config and libclang:

```sh
cargo build --release --features native
cargo run --features native --bin bam-discover
```

`bam-daemon` is an experimental local Unix-socket **model-only** daemon; it does not touch sound devices.

## Roadmap

- 0.2: real native PipeWire routing, Dual Mix, daemon, GTK4 and OBS integration
- 0.4: Python feature parity and responsiveness
- 0.6: DSP and native effects
- 0.8: plugin host and advanced routing
- 1.0: stable packaged application

The primary goal is responsiveness and predictable memory residency, **not** artificially filling RAM. State caching and bounded command queues belong on the control plane, not the real-time audio callback.

Source snapshot based on internal alpha.6; GitHub CI is the first compilation validation. No GitHub build result should be assumed until Actions completes. No license has been selected.
