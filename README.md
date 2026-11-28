# BAM Rust — Bazzite Audio Mixer

Early development workspace for a native Linux audio mixer.

> **Development status: alpha.7.** The native stream-control backend now submits experimental SPA Props over the PipeWire C API, but the full mixer (virtual channels, device routing, OBS, UI) does not exist yet. Do not install it as a replacement for the working Python BAM.

## CI and building

The GitHub Actions workflow compiles and tests both the Rust core and the PipeWire-enabled binaries.

```sh
cargo test --all-targets
cargo build --release
```

On Linux with PipeWire development headers, pkg-config and libclang:

```sh
cargo test --all-targets --features native
cargo build --release --features native
cargo run --features native --bin bam-discover
```

## Experimental native control

`bam-node-control` can submit a node **SPA Props** change to an **application stream node only** (classes `Stream/Output/Audio` and `Stream/Input/Audio`). This is deliberately **not** wired to the daemon or to any hardware device. It never runs automatically. Use `bam-discover` to inspect node identifiers.

Dry-run (does not change audio):

```sh
cargo run --features native --bin bam-node-control -- gain 42 0.5
```

Actual opt-in API request:

```sh
cargo run --features native --bin bam-node-control -- gain 42 0.5 --apply
cargo run --features native --bin bam-node-control -- mute 42 true --apply
```

**Important:** A successful call means the request entered the PipeWire protocol. This is not proof that WirePlumber or the node applied it. The backend currently does not observe actual value changes, verify audio output, handle all route configurations or guarantee request timeouts. Do not use `--apply` for production audio or during livestreams.

`bam-daemon` remains an isolated **model-only** local IPC daemon. It does not change audio devices.

## Roadmap

- 0.2: completed native PipeWire graph, Dual Mix, daemon, GTK4 and OBS integration
- 0.4: Python feature parity and responsiveness
- 0.6: DSP and native effects
- 0.8: plugin host and advanced routing
- 1.0: stable packaged application

The goal is responsiveness and predictable memory residency, **not** artificially filling RAM. State caching and bounded queues belong to the control plane, not the real-time callback.

No license has been selected.
