## Unreleased

- `fenrir --version` prints `fenrir 0.1.0`, what `version()` in `src/main.lu`
  returns, and exits 0; the driver row holds the printed line to that
  constant. Any other use of `--version` is a usage error, as before.

- Store byte lists at width 1 through the explicit FIR edition-8 `bytes` shape;
  preserve legacy word lists, zero-extend reads and retain canonical-word
  interpreter resource charges. Restore the byte-ledger row after fresh
  matching 424-row native/interpreter measurements, with separate closure
  accounting that preserves the original F3c record.

- Copy active enum, result and row payloads deeply, including outward string
  materialization, without reading inactive payload storage.

- Add the refusal-only driver and stable front-end/backend dispatch interfaces.
- Pin stage 0, the specification and corpus, assembler, linker and musl inputs.
- Record both complete black-box oracle captures, explicit phase observations,
  scope gaps and specification-grounded issue drafts.
- Add subset inventory, diagnostics, determinism and strict-skip gates, with
  planted negative controls and Linux/macOS continuous integration.
