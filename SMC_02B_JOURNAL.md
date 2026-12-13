# SMC-02B measurement journal (section 13)

- read_utc: NOT READ
- validation_slice_sha256: NOT READ
- harness_commit: 6afd9733eea17def41f23b871fd78bb6a58b6734
- harness_files: 7 files hashed in HARNESS_PIN.json
- engine_commit: 66c789ce47a666b393c0088e3313101c52ff112e
- engine_blobs: smc.py 146274928c5bc7f191dfd44bdf8d58669a942d52; smc_lifecycle.py 5df6dccb980e108bbe5997f3ae3a651c14e7e058
- data_manifest_sha256: 6ce49285972b667275352193c7a361808bb9ea142035be9f686ef7b363c690e0
- seed: 20261212
- declared_tests: 2 (pooled synthetic, pooled real)
- alpha_family: 0.05 ; alpha_per_test: 0.025 (Bonferroni)
- block / resamples: 20 / 10000
- intra-bar rule: stop first, gap conservative (convention, outside the freeze)
- python: 3.14.0 ; os: Windows 10
- independent_review: PENDING
- raw_output: PENDING
- final_status: PENDING
- golden: 6698 entries, canonical sha256 30f1f9bb...
- incident 2026-12-13: a detached run could have rewritten the frozen calibration file; stopped before writing, golden verified intact, output redirected, sealed files set read-only, write guard added and tested.
