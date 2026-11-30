## Unreleased

- A whole assignment to a `mut` parameter reaches the caller again when the
  parameter is declared after a match that settles a bare arm name as a nullary
  variant (fenrir#35): the checker renumbered the declarations but not their
  parameter modes, so such a parameter lost its value-result write-back on both
  engines.

- `fenrir --version` prints `fenrir 0.1.0`, what `version()` in `src/main.lu`
  returns, and exits 0; the driver row holds the printed line to that
  constant. Any other use of `--version` is a usage error, as before.

- Move to wolf 0.2.42 and its native ABI `wolf-abi-3`, with lupin 0.1.63, the
  reference at its release commit and the 0.2.42 musl runtime, together: every
  list call goes to the `list32_*` entry and passes the element size the header
  no longer keeps. ligature moves to a revision 0.2.42 builds and links with the
  provenance embedded. Fifteen rows the 0.2.42 corpus adds are held outside the
  core by name until fenrir#31; checks that hashed the old pin's records leave
  the live gate with their replacements listed.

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
