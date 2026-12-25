# The first native host-read slice: `env_args` and `fs_read_text` (contract)

This is a contract, not an implementation. It pins what the two builtins mean,
records what the released tools answer, commits the acceptance rows red, and
states what fenrir needs published before any native code for them is
written. It changes no compiler source. It covers `env_args` and
`fs_read_text` only: `fs_read_bytes`, `fs_read_dir` and every other host
builtin stay out, and nothing here is a bootstrap or self-hosting claim.

## Where fenrir stands

Both builtins are in the core and lower to FIR edition 9's `host` (datum 1
`env_args`, datum 2 `fs_read_text`; docs/FIR.md). `fenrir interpret` answers
them through the runtime its own build links. `build`, `run` and `--emit=asm`
refuse a program that calls either one, at the first call, exit 4:
`error[F0001]: not yet in fenrir: host builtin `NAME` on the native backend
(wolf-lang#1273)` (docs/DRIVER.md). tests/host_read.py holds the interpreter
rows against both references and the native refusal rows.

The route to native code is fixed: call the released runtime's entries for the
builtins, under a published, versioned contract, rather than reimplement them
over system calls. No such contract is published, so native work does not
start here.

## The published meaning

Read from the specification at the pinned reference revision `95e4053f`
(`spec/11-os.md`, `spec/04-abi.md`, `spec/02-memory-model.md`) and checked at
wolf-lang trunk `8aaf1e74`, where `[os.env.argv]` differs only in its
history references and `fs_read_text`'s signature line is unchanged.

`env_args() -> List[str]` (`[os.host.sigs]`, `[os.env.argv]`):

- answers argv[1..] in order; argv[0] is not decoded, and an absent argv is the
  empty list;
- decodes nothing lossily: the first argument that is not UTF-8 makes the
  outcome `trap(argument-utf8)`, exit 134 at the native process boundary, with
  the message `argument N is not UTF-8; read it with env_args_bytes()`, N the
  OS argv index;
- reads the arguments the C entry was started with: the emitted `main(argc,
  argv, envp)` hands them to `__wolf_rt_main_start` before anything else runs
  (`[abi.target.main]`), so a static musl link reads what a glibc link reads.
  fenrir's native `main` already does this (docs/ABI.md);
- places its bytes in the process root, not as a region site; the checked
  machine charges the read to the ambient region's ledger as the native tiers
  do, so a `cap:` breach on it traps on every machine (`spec/02-memory-model.md`,
  the host producers paragraph).

`fs_read_text(str) -> str ! {denied, io, not_found, utf8}` (`[os.host.sigs]`):

- the row is exactly these four payload-less tags; the table fixes the set,
  and which tag a given failure raises is a call's own clause, which
  `fs_read_text` does not have. Which cause gives which tag is therefore
  measured below, not specified;
- the path is the program's `str`, handed to the host verbatim as a pointer
  and a length, relative to the working directory, with no allocation or system
  call added (`[os.fs.path]`);
- it sets the task's error word that `os_error()` reads: the host's number on
  a host refusal, 0 on success and for `utf8`, decided before the host is
  asked (`[os.fs.error]`). fenrir's core has no `os_error`, so no row reads it
  yet, but the native call must leave the word as the reference does;
- its bytes, like `env_args`'s, are in the process root and charged to the
  ambient ledger.

## Prediction

Before measuring, the released tools (wolf 0.2.42 `wolf run`, lupin 0.1.63
`conform-run`) are predicted to answer every row in tests/host_read_native.py
as that file states: a 12-byte read of `data.txt`, `0 []` for an empty file,
`not_found` for a missing file, `utf8` for the bytes ff fe 41 0a, `io` for a
directory, and for the arguments `one`, `two words`, the empty argument and
`é` themselves. A first non-UTF-8 argument at argv index 1 (and, after a good
one, at index 2) traps `argument-utf8` with status 134, the message naming
that index, after `start` has been written. The same answers hold on macOS
arm64 and Linux x86-64, and at wolf 0.2.46.

On fenrir trunk `fc72db7`, the `fir` engine is predicted green on all eleven
rows, the argument rows trapping at fenrir's own argv index as docs/DRIVER.md
says. The `native` engine is predicted red on all eleven, each build refused
F0001 naming its builtin, plus `entries` red (refused, and the table is
empty) and `still-refused` green.

## Measured

On macOS arm64 (Apple M2, macOS 15.5), 2026-12-13, with the pinned wolf
0.2.42 and lupin 0.1.63 and, for drift, the released wolf 0.2.46, each row's
program run four ways: `wolf run`, `wolf build` then the program itself,
`lupin conform-run --json`, and wolf 0.2.46's `wolf run`. Log digests:
measurement and first rows take `3aa9c0b084c4036f`, outcomes
`e22046df1c503b1f`, rows at the head `9e388803287d7941`.

| Case | wolf 0.2.42 run and built | lupin 0.1.63 | wolf 0.2.46 |
|---|---|---|---|
| `data.txt` | 0, `12 [héllo\nwolf\n]` | `exit(0)`, same | same |
| `empty.txt` | 0, `0 []` | same | same |
| `missing.txt` | 0, `error not_found` | same | same |
| `bad.txt` (ff fe 41 0a) | 0, `error utf8` | same | same |
| `tree` (a directory) | 0, `error io` | same | same |
| mode 000 file (not a row) | 0, `error denied` | same | same |
| `data.txt\0x` (a NUL in the path; not a row) | 0, `error io` | same | same |
| `data.txt/x` (through a file; not a row) | 0, `error io` | same | same |
| `one`, `two words` | 0, `start 2 [one] [two words]` | same | same |
| no arguments | 0, `start 0` | same | same |
| ``, `é` | 0, `start 2 [] [é]` | same | same |
| ff | 134, `start`, then the trap | `trap(argument-utf8)`, `start` | same |
| `ok`, 61 ff 62 | 134, `start`, the trap naming argument 2 | same | same |

Every row with an exit 0 writes nothing to standard error. The argument
trap's whole standard error, run or built, both wolf releases, is two lines
and no site line:

```
wolf-trap: argument-utf8
  argument 1 is not UTF-8; read it with env_args_bytes()
```

lupin's record carries the same message in `trap_message`, the clause
`os.env.argv`, and the call's span. The denied, NUL and not-a-directory
cases are not rows: a run as root reads a mode 000 file, and the other two
are recorded for wolf-lang#1273's item 5 below.

fenrir at the contract's head, built from it on the same machine, answers all
eleven rows on the `fir` engine. The two trap rows there write the same two
lines naming fenrir's own index (10 for `interpret main.fir --steps N --bytes
N --report FILE -- ARG`), with no program output and no outcome report. On the
`native` engine all eleven rows fail at the build, each with
`error[F0001]: not yet in fenrir: host builtin `NAME` on the native backend
(wolf-lang#1273)` at the call, `entries` fails (refused, and the table is
empty), and `still-refused` passes. tests/host_read.py's interpreter, reference
and native-refusal rows stay green.

**One prediction missed, in the rows.** The first take checked for the trap's
message on the trap's first standard error line; it is on the second, two
spaces in. The two reference trap rows and the two `fir` trap rows read red
for that reason alone (the first take's log, above). The rows now compare the
whole standard error with the measured two lines and lupin's `trap_message`;
every other prediction held, wolf 0.2.46 included. Linux x86-64 was not
measured here: the overlapping cases are tests/host_read.py's, green on Linux
in the hosted gate, and the empty file and the two trap rows wait for the
first Linux take.

## The acceptance rows

tests/host_read_native.py, eleven rows, two engines:

| Row | Builtin | Arguments or path | Answer (status, output, trap) |
|---|---|---|---|
| text-ok | fs_read_text | data.txt | 0, `12 [héllo\nwolf\n]` |
| text-empty | fs_read_text | empty.txt | 0, `0 []` |
| text-missing | fs_read_text | missing.txt | 0, `error not_found` |
| text-utf8 | fs_read_text | bad.txt (ff fe 41 0a) | 0, `error utf8` |
| text-dir | fs_read_text | tree/ | 0, `error io` |
| text-propagated | fs_read_text | `?` under an inferred row | 0, `12 none` |
| args | env_args | `one`, `two words` | 0, `start 2 [one] [two words]` |
| args-none | env_args | none | 0, `start 0` |
| args-empty | env_args | ``, `é` | 0, `start 2 [] [é]` |
| args-utf8 | env_args | ff | 134, `start`, argument 1 |
| args-utf8-second | env_args | `ok`, 61 ff 62 | 134, `start`, argument 2 |

- **`--reference`:** wolf (`wolf run --no-cache`) and lupin (`conform-run
  --json`, argv by `--argv-hex`) both give each answer.
- **`--engine fir`, any host:** `--emit=fir`, then `interpret … --`. Green
  today. On the two trap rows the interpreter's answer differs by design:
  fenrir's own `env_args` traps before the program runs, naming the argument's
  index in fenrir's own argv, and the program writes nothing. The row checks
  that answer, not the reference's.
- **`--engine native`, Linux x86-64:** `fenrir build` (clef, then ligature
  with `libwolf_rt.a` and the musl bundle), then the program, whose status,
  output and first trap line must equal the reference's, the argv index
  included. Red today: F0001 at the build. Two more rows run on this engine:
  - `still-refused`: a program calling `fs_read_bytes` then `fs_read_dir`
    stays refused, F0001 naming `fs_read_bytes`, with no output left. Green
    today; it must stay green after the slice, so the slice claims two
    builtins and no more.
  - `entries`: `--emit=asm` of every row calls only host-read entries that
    tests/host_read_entries.json lists, each with the published anchor and
    revision that give its prototype, and the table lists exactly the two
    builtins. Red today: refused, and the table is empty. An entry is added
    only from a published contract, never from a symbol table, disassembly or
    probe.

The rows are committed red and not wired into `ci/check` or
`tests/backend/run-linux`, so trunk's gate does not go red on a contract. The
implementing change wires the `fir` leg into `ci/check` and the `native` leg
into run-linux's `lower` part beside `host-read-native`, and moves
tests/host_read.py's `--native` rows for `env_args` and `fs_read_text`
(`args`, `args-none`, `args-empty`, `text`, `propagated`) from "refused" to
"runs", leaving `bytes`, `dir` and `empty` refused.

## What wolf-lang#1273 must publish first

For each of the two entries, in the specification (or a versioned document it
names), at a released runtime whose archive fenrir pins by digest:

1. **The symbol and its version.** The entry's name, the ABI version it
   belongs to (`wolf-abi-N`), and the first runtime release that defines it
   under that contract, so a contract change is a rename
   (`[abi.native.unstable]`).
2. **The C prototype.** Every parameter's type and order and the return type,
   under SysV AMD64 on Linux x86-64. For `fs_read_text`: the path as a
   pointer and a byte length with no terminator, and how long the pointer
   must stay valid.
3. **The success layout.** How the answer reaches the caller: for `env_args`
   a `List[str]` (a list handle the published list entries accept, its element
   a 16-byte pointer and length pair, or another stated shape); for
   `fs_read_text` the `str` pair (returned, or written through a caller's
   16-byte output, and which).
4. **The failure convention.** How failure and its tag come back: the return
   value or out-word that says ok or failed, and a fixed numbering of the
   four tags `denied`, `io`, `not_found`, `utf8` that does not depend on the
   caller's module (`[abi.native.enum]` makes a row's tag the module's own
   interned id, which the runtime cannot know).
5. **Which cause gives which tag** for `fs_read_text`: at least a missing
   path, a permission refusal, a directory, bytes that are not UTF-8, a path
   holding a NUL byte and a path through a file; and the error word
   `os_error()` reads after each. The released tools answer `not_found`,
   `denied`, `io`, `utf8`, `io` and `io` (measured above); the contract must
   say whether those are the entry's or a caller's mapping.
6. **Ownership and memory.** Where the answer's bytes and list storage live
   (process root or the ambient region), who frees them and when, whether a
   second call answers fresh storage, whether the entry charges the ambient
   ledger itself, and what a `cap:` breach inside the entry does (trap kind,
   site).
7. **The argument trap.** That `env_args`'s entry raises
   `trap(argument-utf8)` itself, with status 134 and the message above, and
   what site, if any, it reports and whether the caller passes one (the
   released tools print no site line).
8. **Preconditions.** That `__wolf_rt_main_start` must have run, and any
   other start-up, task or thread state the entries need in a program
   fenrir emits.

Until all eight are published for both entries, `entries` stays red and the
native rows stay red; fenrir keeps its F0001.

**The issue's own state.** wolf-lang#1273 is open, and its 2026-12-09
comment decides, for now, that the runtime archive is internal and a second
implementation brings its own runtime, to be revisited at v1. Closing the
issue under that decision does not meet this contract's precondition: it
publishes none of the eight. The native slice then waits on a revisit of that
decision for these two entries, or on a different route chosen for fenrir.
This contract does not choose one.

## Not in this contract

No change to the lowering, the emitter, the driver's refusal, the runtime pin
or the gate. No row for `fs_read_bytes`, `fs_read_dir` or any other host
builtin beyond `still-refused`. No bootstrap or self-hosting claim: the
self-census still stubs the host names it stubs today.

## Implemented

The eight items above are published for both entries in `[abi.native.host]`,
`[abi.native.host.env_args]` and `[abi.native.host.fs_read_text]` of
`spec/04-abi.md` (wolf-lang#1400), read at the v0.2.48 release, `0962f61a`. Both
entries are first defined by the 0.2.47 runtime archive. The sections above are
the contract as it stood before that and are left as written.

- `src/x86/host.lu` emits the two calls. tests/host_read_entries.json lists each
  entry with its anchor, revision and prototype.
- The linked runtime archive moves from 0.2.42 to 0.2.48 on its own. The
  reference tools, specification and corpus do not move.
- Three rows join the eleven. `text-denied` (Linux only) answers the one tag no
  row covered. `text-outward` and `args-outward` read inside a region and use the
  answer after it. lupin 0.1.63 traps `region-fault` on `text-outward`, where the
  specification and wolf keep the text's bytes in the process root; the row
  records its answer.
- The rows are in the gate: `host-read-fir` and `host-read-entries` in `ci/check`,
  and `host-entries-native` in `run-linux lower`.

One point is open between two chapters. `[mem.region.create.3]`'s record says a
host read is charged to the ambient region's ledger on every tier, and the
published clause says `fs_read_text` charges no region. wolf 0.2.42 charges none
and lupin 0.1.63 charges the region. Native code follows the published entry;
fenrir's interpreter still charges, so a `cap:` can trap there alone.
