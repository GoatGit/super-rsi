# Adversarial Probes (Primal Column Generation & Dual Cutting Planes)

In Super RSI, every round pairs two opposing roles:

- **Primal Column Generation (`G`)**: expand the candidate action space beyond the first obvious patch—surface overlooked designs with strictly better risk/gain tradeoffs.
- **Dual Cutting-Plane Separation (`A`)**: attack the current passing patch to find an **active separating cut**—a concrete, reproducible input or execution schedule that breaks the patch or breaches tail latency/memory limits. Generic risk commentary without a runnable reproducer is a **redundant shallow cut** and has zero value.

## Contents

- Primal Column Generation Patterns
- Dual Cutting Planes For Self-Healing (`heal`)
- Dual Cutting Planes For Performance (`perf`)
- Platform, Async & Runtime Red-Line Probes
- Coupled Joint-Block Moves
- Promoting Active Cuts

## Primal Column Generation Patterns

Before writing code in `propose`, force at least 2–3 distinct candidate columns:

| Level | `heal` Example | `perf` Example |
|---|---|---|
| Local / Surgical (`narrow`) | Guard boundary, fix off-by-one, repair null handling | Hoist invariant out of hot loop, remove redundant copy/serialization |
| Structural (`keep`/`narrow`) | Fix state-machine invariant or ownership boundary | Replace linear scan with index/hash/heap; arena or buffer reuse |
| Architectural (`pivot`) | Redesign retry/idempotency protocol or concurrency model | Batching + streaming pipeline, lock-free/sharded state, algorithmic complexity drop |

## Dual Cutting Planes For Self-Healing (`heal`)

Construct concrete failing inputs or schedules targeting the exact invariant touched by the patch:

1. **Empty & Degenerate Inputs**: empty string/list/map, zero, negative numbers, `NaN`/`Inf`, single-element boundary, exact threshold values (`n-1`, `n`, `n+1`).
2. **Malformed & Adversarial Payloads**: invalid UTF-8, deeply nested structures, duplicate keys, missing optional fields, huge inputs, path traversal strings.
3. **State & Ordering**: duplicate calls (idempotency), out-of-order events, partial failure mid-transaction, cancellation/timeout before cleanup.
4. **Concurrency**: two threads/coroutines racing on check-then-act, lock re-entry, stale cache read after write.
5. **Differential / Metamorphic Checks**: compare patched output against a slow reference implementation or check invariants (`decode(encode(x)) == x`, permutation invariance, monotonicity).

## Dual Cutting Planes For Performance (`perf`)

A patch that speeds up the happy-path microbenchmark often fails under realistic worst-case distributions:

1. **Tail & Skewed Distributions**: Zipfian hot keys, worst-case hash collisions, highly skewed group sizes, long-tail large payloads.
2. **Cold Start & Cache Thrash**: first-call latency, cache eviction under high cardinality (unbounded cache memory leak!), cache stampede.
3. **End-to-End Parity**: differential test verifying byte-for-byte (or within explicit `eps`) equivalence between baseline and optimized outputs across randomized inputs.
4. **Memory & Resource Envelope**: peak RSS, allocation count, file descriptor leaks, GC pause spikes under sustained load.

## Platform, Async & Runtime Red-Line Probes

Unit tests rarely catch platform, lifecycle, or packaging failures until production or Release CI. Always run the matching probe checklist during `audit-fix` dual-track review or Full Track Stage `A`:

1. **macOS & Desktop Packaging**:
   - **Main-thread UI/AppKit assertions**: verify `NSOpenPanel`, `NSWindow`, menu/tray APIs, and Electron/Tauri UI dialogs are strictly dispatched on the main thread—never from background worker/async threads.
   - **Mach-O Signing & Notarization**: verify every bundled native binary/addon (`.node`, `.dylib`, `.so`, sidecar executables) inside release artifacts is signed with `--timestamp --options runtime` and matches target architectures.
   - **Filesystem & Sandbox**: check case-sensitive vs. case-insensitive paths, spaces/CJK characters, and symlink/containment escapes.
2. **Async, Streams & UI Lifecycle**:
   - **Cancel-safety in `select!` / multiplexers**: inspect Rust `tokio::select!` (and equivalent Go/Node async races) for non-cancel-safe reads/writes (e.g., framed/PTY reads where cancellation drops a half-frame and desynchronizes the stream).
   - **ID & Re-entry Races**: check whether run/task/session IDs (`TaskSpecRun.id`, idempotency keys) can diverge between producer and consumer or collide under rapid double-triggers.
   - **Component Unmount / Stale Closures**: check React/Vue/Svelte async handlers that write state after unmount or after switching active workspace/session without generation/abort guards.
3. **Cold Start, Empty State & Protocol Drift**:
   - **Empty Config / Empty DB / Empty Gateway**: test first-launch with zero rows, empty route tables (e.g., `is_model_routable` must return `false`, never `true`, when zero gateways are configured), and missing optional env vars.
   - **Offline Remote & Cross-Version Peers**: verify graceful degradation when a remote host/sidecar is unreachable or runs an older/newer protocol version.
4. **Network, Host Validation & Clean-Tree Packaging**:
   - **Host/IP Allowlists & SSRF Guards**: test loopback (`127.0.0.1`, `::1`), valid LAN IPs (`192.168.x.x`, `10.x.x.x`—guard against false positives like `isValidClientHost` rejecting valid local devices), CGNAT (`100.64.0.0/10`), and IPv6-mapped IPv4 (`::ffff:127.0.0.1`).
   - **Clean-Tree CI Parity**: run `rsi_loop.py preflight` on `git archive HEAD` to catch uncommitted dependencies, missing lockfiles, forgotten icons/modules, or missing release notes (`whats-new/*.json`) that pass locally only because the working tree is dirty.

## Coupled Joint-Block Moves

When single-dimension optimizations deadlock (`NV <= 0` individually):

- Example 1 (`perf`): switching from row-wise to columnar layout alone adds conversion overhead, while vectorizing alone hits cache misses—bundle `(layout change + batch size)` in one `pivot` proposal.
- Example 2 (`heal`): adding retries without idempotency keys causes duplicate writes—bundle `(idempotency key + bounded retry)` together.

## Promoting Active Cuts

When an adversarial probe reproduces a real defect or tail regression:

1. Save the minimal deterministic test into a dedicated file (e.g., `tests/test_rsi_cut_r01.py`).
2. Lock it permanently into the exogenous gate:
   ```bash
   python3 <skill-dir>/scripts/rsi_loop.py promote-cut <run-dir> --path tests/test_rsi_cut_r01.py --cmd "pytest tests/test_rsi_cut_r01.py"
   ```
3. Every subsequent round must pass this cut at Tier 1.
