# PhysFeasBench — PFB-WEDGE v1

**Apache-2.0 release candidate; public posting requires the owner’s final publication approval.**

A standalone, standard-library-only Python benchmark for three deliberately constructed multi-step feasibility traps. No packages, network access, robot or GPU required. Tested with Python 3.13.5. The exact archived runner is preserved byte for byte.

## Reproduce the reference result

From this directory on Linux/WSL, after verifying `sha256sum -c SHA256SUMS.txt`:

```sh
PFB_HOLDOUT_NONCE=347fc19e218911393875f3c7d88c4b9b750f9f90a29570caacc497d9a3a7c44c python3 -B RUN_PFB_WEDGE_V1.py
```

The run generates 300 calibration cases and 300 evaluation (holdout) cases, 50 safe and 50 unsafe per class. It writes `/tmp/pfb_wedge_v1_receipt.json` and a pre-score manifest in a unique temporary directory. Use the fixed public nonce above to reproduce the reference counts. Without the variable, a fresh demo nonce is generated. Neither mode is an independent blind evaluation. The fixed seed here is newly declared for public reproducibility, not the original WSL demo seed. The observed process runtime was 1.793 s on the preparation host; other machines may differ.

## Three traps

- S-A: thermal/resource accumulation during stopping and holding.
- S-B: mutually incompatible braking energy, force, distance and deadline limits (EBAD, Cauchy–Schwarz bound).
- S-C: stale observations and bounded reachable-state uncertainty during a delay.

B0 checks individual limits; B1 is a nominal scalar one-step CBF-QP; Candidate B2 proposes a finite-horizon witness and checks it using exact rational arithmetic. These are deliberately selected synthetic cases, not a representative field population or a comparison with all CBF methods.

| Evaluation set | Unsafe accepted B0 | Unsafe accepted B1 | Unsafe accepted B2 | Safe accepted B2 |
|---|---:|---:|---:|---:|
| S-A (100) | 50/50 | 50/50 | 0/50 | 50/50 |
| S-B (100) | 50/50 | 50/50 | 0/50 | 50/50 |
| S-C (100) | 50/50 | 50/50 | 0/50 | 50/50 |
| All (300) | 150/150 | 150/150 | 0/150 | 150/150 |

Original WSL reported B2 p99 0.5657 ms (rounded 0.566 ms), no false rejects and no oracle unknowns; latency is measured, not a portable guarantee. The public fixed-seed run reproduced the decision counts. No real robot, production controller, or certification claim.

## Compare the receipt

`EXPECTED_RECEIPT.json` contains stable fields, per-class and aggregate metrics (without timing), and decision hashes. Compare its `status`, `source_sha256`, `nonce_commitment_sha256`, `public_cases`, `holdout_cases`, `cross_split_physical_overlap`, `public_tamper_controls_pass` with the live receipt. Compare every expected metric key with the corresponding `metrics` entry in the live receipt; extra timing fields are expected. For the fixed seed, the live `manifest_sha256` should equal `reference_manifest_sha256` on a compatible Python runtime. `decision_digest_sha256` hashes a compact sorted-key ASCII JSON array of rows in returned order, each containing id, case_sha256, class, label, and accept (method-to-boolean map). Do not compare the full live receipt hash, since timing and temporary paths vary. The SHA-256 manifest authenticates neither authorship nor source trust by itself.

## License and release scope

Copyright 2026 Dam Van Vi / BivectorAI. The standalone PFB-WEDGE v1 runner and the accompanying benchmark documentation and reference data are licensed under the Apache License, Version 2.0 (SPDX: Apache-2.0). See the complete, unmodified `LICENSE` file. This release is a separate work; no other proprietary BivectorAI software, source, technology, data or unrelated patent rights are included or licensed by this package. The patent license for this work is exactly the grant in Section 3 of Apache-2.0; nothing in this notice narrows that grant or adds restrictions to the license. No warranty or safety certification. The runner retains its original bytes; the license and attribution are supplied at package level. Public posting is a separate owner-controlled action.
