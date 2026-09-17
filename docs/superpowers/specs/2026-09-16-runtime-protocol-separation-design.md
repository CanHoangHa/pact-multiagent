# Runtime Protocol Separation Design

## Goal

Separate construction provenance from runtime experiment control without changing any byte of the existing 1,029 primary confirmatory manifests or their upstream scientific inputs.

## Constraints

- Existing task pool, episodes, H, G, D_i/A_i, manifests, manifest index, and `parameters.yaml` are read-only inputs.
- Existing manifest `seed` and `activation_order` fields remain serialized and checksum-bearing.
- Under the new protocol those fields are legacy construction/canonical provenance, not runtime controls.
- Runtime controls are carried by a new immutable `RuntimeRunSpec`.
- No silent fallback to manifest seed/order exists in the new protocol.
- Confirmatory manifests are rejected by the pilot path.
- Runtime seed derivation uses canonical UTF-8 encoding and SHA-256 domain separation.
- Scientific choices such as seed count, final order policy, gamma execution set, and ILP settings remain unset until a later protocol freeze.

## Architecture

`RuntimeRunSpec` is an immutable runtime-only contract. It contains protocol version, seed namespace, slot, explicit effective seed, activation order, method identity, selected gamma, and solver settings. A stable helper derives purpose- and method-separated seeds when the caller does not supply a pre-derived value.

The adapter validates the manifest's structural fields but receives runtime activation order from the runtime spec. The runner receives runtime seed and identity from the runtime spec. The manifest seed/order are exposed only through explicitly named legacy provenance accessors (`legacy_construction_seed`, `legacy_canonical_order`) and are never used by the new path.

Trace identity is extended in a backward-compatible way where possible. New runtime metadata records namespace, slot, effective seed, activation-order checksum, runtime protocol version, and construction seed/order separately. Existing manifest and parameter checksums remain authoritative input checksums.

## Validation and pilot

A separate read-only validator checks all 1,029 primary manifests against their index and upstream H/G/D/A artifacts. It emits a new report and never writes to the source artifacts. A pilot guard refuses any manifest whose checksum or ID is in the current confirmatory index; synthetic fixtures and explicitly non-confirmatory candidate manifests remain allowed.

## Non-goals

This change does not regenerate data, choose final scientific runtime values, execute confirmatory methods, or change ILP defaults, gamma policy, or `parameters.yaml`.
