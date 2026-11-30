> **Estado do projeto em 30/11/2026:** há dois componentes distintos. O **mixer Python/GTK BAM v0.9.23** foi validado pelo usuário em Bazzite (medidores responsivos, Drag & Drop, transferência de aplicativos, criação de canal sem chiado). **O código completo dessa linha Python ainda não está versionado neste repositório**; a distribuição validada permanece no pacote ZIP da sessão de desenvolvimento. Este repositório contém o **núcleo Rust experimental alpha.20**. Não substitua a instalação Python pelo binário Rust. Veja [estado de integração](docs/python-gtk/STATUS.md), [histórico](docs/python-gtk/CHANGELOG.md) e [instalação](docs/python-gtk/INSTALL.md).

# BAM Rust — Bazzite Audio Mixer

Early development workspace for a native Linux audio mixer.

> **alpha.20 adds an opt-in native dual-output signal mirror.** It now creates and owns two isolated virtual sinks and mirrors Monitor to Stream without calling subprocesses. Full per-app dual gain staging, hardware output configuration, OBS integration, and GTK UI are still pending.

> **Development status: alpha.20.** The Bazzite user verified real Monitor-to-Stream audio in alpha.19 (captured 131072 bytes, peak 6000). This release adds an optional hardware monitoring bridge and OBS capture source discovery; no automatic physical device changes. The native stream-control backend maintains an opt-in persistent PipeWire connection and submits experimental SPA Props over the PipeWire C API, but the full mixer (virtual channels, device routing, OBS, UI) does not exist yet. Do not install it as a replacement for the working Python BAM.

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

By default, `bam-daemon` is still **model-only**. Native mode is an isolated explicit opt-in; it does not change hardware devices.


## Persistent experimental daemon (alpha.20)

The default `bam-daemon` is unchanged and **model-only**. With the `native` build feature, there is an additional, explicitly opt-in mode:

```sh
cargo run --features native --bin bam-daemon -- --native
```

This starts a **separate** socket at `$XDG_RUNTIME_DIR/bam-rust-native-alpha/control.sock`. It does not replace the Python BAM or its service. The PipeWire connection and stream-proxy cache are retained between local IPC commands. Only application stream nodes may be modified.

Native IPC protocol (one line per connection): `nodes`, `node <id> read`, `node <id> gain <0.0..1.0>`, `node <id> mute <true|false>`, and optional trailing `verify` on gain/mute commands. Existing model commands still work, but are not connected to actual routing.

- Without `verify`, the daemon still returns `OK submitted-unverified` for a successful protocol submission.
- `node <id> read` independently queries the node's SPA Props using `pw_node_enum_params` and reports only **actually observed** fields as `OK observed-props volume=... mute=...`. Unavailable properties are omitted; no default gain or mute is fabricated.
- With `verify`, a write is compared with the independently enumerated SPA Props. Only a matching readback returns `OK observed-props`. Unsupported reads return `ERR native-15` and mismatched values return `ERR unverified-mismatch`.
- Readback means the **node reports the requested SPA Props**, not that the audio is audible or that a WirePlumber-managed stream volume has necessarily changed. No real audio environment has yet validated this behavior.

Recovery: the daemon polls native events while idle, performs bounded periodic health checks and automatically reconnects using exponential retry backoff (250 ms to 8 s). It also recovers stale local IPC sockets after unexpected termination. Failed audio writes are **never replayed**, because their outcome may be uncertain. Commands issued during an outage return `ERR native-21`; a failed write is never presented as successfully applied.

Caveats: SPA Props readback is implemented but not yet validated against real PipeWire/WirePlumber streams; no full Dual Mix, and native commands may block briefly while the server connection is retried. This is an experimental integration point, not a usable mixer. Avoid applying commands to production streams.

## Isolated PipeWire integration test (alpha.20)

GitHub Actions now launches its **own** temporary PipeWire server and starts BAM's native daemon in a private runtime directory. It verifies connection, explicit failure when the server stops, automatic reconnection after restart, and repeated socket requests. This test does **not** touch host sound devices and never sends audio writes. It validates real PipeWire connections and recovery. A **synthetic playback stream** is created inside the isolated server, discovered by the native registry, and queried for real SPA Props. Experimental volume writes are attempted only on that synthetic stream, never on physical audio devices. The check reports whether the readback confirms the requested volume, but does not consider unsupported SPA Props a success. This does not yet validate Stream/Monitor routing or OBS.

Run the same sandbox check on a development Linux host with the PipeWire runtime installed:

```sh
cc -std=gnu11 -Wall -Wextra tests/synthetic_stream.c -o /tmp/bam-ci-stream $(pkg-config --cflags --libs libpipewire-0.3)
python3 tests/pipewire_lifecycle.py target/release/bam-daemon /tmp/bam-ci-stream
```

## Experimental native pipewire-pulse stream control (alpha.20)

`bam-pulse-control` uses **libpulse directly** (not `pactl` or another subprocess) to enumerate and control PulseAudio-compatible playback sink-inputs exposed by `pipewire-pulse`. Indices are **Pulse sink-input IDs**, not PipeWire node IDs. Supports read, volume, mute, and explicit `--apply` writes. A write only reports success after an independent Pulse server readback matches the request.

Build: `cargo build --release --features pulse` (requires `libpulse-dev` or your distribution's equivalent).

Read-only discovery: `bam-pulse-control list` and `bam-pulse-control read <pulse-index>`.

Dry-run: `bam-pulse-control gain <pulse-index> 0.5`.

Explicit experimental write: `bam-pulse-control gain <pulse-index> 0.5 --apply`.

The optional Pulse backend is also available through the persistent daemon when built with `--features pulse`:

```sh
cargo run --features pulse --bin bam-daemon -- --pulse
```

It creates a separate socket at `$XDG_RUNTIME_DIR/bam-rust-pulse-alpha/control.sock`. It supports `pulse list`, `pulse read <index>`, `pulse gain <index> <0..1>`, and `pulse mute <index> true|false`. Native writes return `OK observed-pulse` only after server readback matches. The connection is cached, reconnects with bounded backoff, and never automatically replays a possibly applied write. GitHub CI checks daemon IPC volume and mute against a real isolated synthetic PulseAudio client, independently reads back through the CLI, **restarts pipewire-pulse**, and verifies that the daemon correctly recovers and applies mute on a new stream. The default daemon and Python BAM are unchanged. The GitHub workflow now also runs a headless `pipewire-pulse` instance with a private null sink and a synthetic PulseAudio playback client. The test must confirm actual server readback of both volume and mute. All writes are confined to that temporary isolated server; the host's audio hardware remains untouched.

## Experimental native Dual Mix mirror (alpha.20)

The opt-in Pulse daemon now manages its own session-unique virtual endpoints (named `bam_rust_<id>_monitor` and `bam_rust_<id>_stream`) through **libpulse** (no pactl or subprocesses). The `module-loopback` bridge carries the entire Monitor sink mix into Stream. The bridge is **one way**, so it does not form a feedback cycle. Both null sinks are independent capture endpoints; nothing is routed to physical speakers automatically.

Start the experimental daemon separately from Python BAM:

```sh
cargo build --release --features pulse
./target/release/bam-daemon --pulse
```

From a second terminal:

```sh
./target/release/bamctl dual start
./target/release/bamctl dual status
./target/release/bamctl list
./target/release/bamctl route 42 monitor
./target/release/bamctl obs-source
# OBS on Linux: choose the corresponding PulseAudio output monitor source.
# To hear BAM Monitor in a headset, first identify the physical output:
pactl list short sinks
./target/release/bamctl monitor attach 'alsa_output.YOUR_HEADSET_NAME'
./target/release/bamctl monitor status
./target/release/bamctl monitor detach
./target/release/bamctl dual stop
```

Each `bamctl dual start` and `bamctl dual status` response includes both actual virtual sink names (`monitor_name=...`, `stream_name=...`), alongside their numeric indices. Names are unique to a daemon connection and must not be guessed from an earlier run. **This avoids collisions with legacy `bam_monitor` / `bam_stream` devices from the Python BAM or a prior failed attempt.** Existing devices and modules are not adopted or removed. Replace `42` with an actual Pulse **sink-input** index from `bamctl list`. `bamctl` uses the local Unix domain socket at `$XDG_RUNTIME_DIR/bam-rust-pulse-alpha/control.sock` and does not open, change, or route physical audio devices. The experimental IPC commands are `pulse dual start`, `pulse dual status`, `pulse dual stop`, `pulse busses`, and `pulse route <id> monitor|stream`.

**Monitor and OBS (alpha.20):** `bamctl obs-source` prints the exact per-session `<stream_name>.monitor` capture source to select in OBS's **Audio Output Capture (PulseAudio)** source. Use only the BAM Stream output to avoid double capture. This command discovers a source; it does not control OBS or silently change its settings. To hear Monitor on your physical headset, use the explicitly opt-in `bamctl monitor attach <physical_sink_name>` command after checking the correct `alsa_output.*` or `bluez_output.*` sink through `pactl list short sinks`. The native libpulse bridge does not change the system default device or the hardware volume. `bamctl monitor detach` removes only the additional module BAM created. Dual Stop and graceful daemon exit also clean it up. No unrelated Python BAM streams/modules are claimed.

**Restrictions and lifecycle:** BAM refuses to claim preexisting sinks with those names. Repeated start is rejected instead of duplicating the bridge. Explicit stop unloads only modules created by that daemon; on graceful SIGTERM or SIGINT it also attempts to tear them down. Abrupt termination or server faults can still leave virtual devices behind; inspect the Pulse module list before restarting. Mirror gain is shared upstream with the Monitor mix. Independent per-application Monitor/Stream gains, direct OBS setup, routing to actual headphones, DSP and GTK UI **are not implemented**.

GitHub CI uses a private PipeWire, WirePlumber, and D-Bus runtime, first creates legacy `bam_monitor` and `bam_stream` to reproduce the real-world collision, then creates uniquely named Rust-owned sinks, confirms their module and route indices, plays an original generated test tone into Monitor, records from Stream, and requires a **nonzero audio signal** simultaneously in Stream and a synthetic headset sink, checks virtual-output rejection, explicit detachment, reattachment, and OBS source discovery, then verifies explicit and graceful cleanup. The user's actual audio devices and the working Python BAM are untouched.

## Roadmap

- 0.2: native PipeWire graph, experimental dual-output topology, daemon, GTK4 and OBS integration (in progress)
- 0.4: Python feature parity and responsiveness
- 0.6: DSP and native effects
- 0.8: plugin host and advanced routing
- 1.0: stable packaged application

The goal is responsiveness and predictable memory residency, **not** artificially filling RAM. State caching and bounded queues belong to the control plane, not the real-time callback.

No license has been selected.
