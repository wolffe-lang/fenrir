# Driver interfaces

`src/main.lu` owns command-line dispatch. Front-end token/AST views accept valid
source and return 2 for syntax or I/O errors. The typed view returns 2 for a
syntax, resolution or type rejection and 4 for a program outside the core.
Every command that compiles source enters through `types.load`, which reads,
parses and checks the source modules, and returns the status
those refusals carry. The backend implements `fir`, `asm` and `link FILE.fir -o
OUTPUT`. A source file inside the core is compiled by `build`, `run` and
`--emit=fir|asm`: `types.load`, then lower, verify, emit, and for `build` and
`run` clef and ligature (`docs/LOWERING.md`); a program longer than 10,000
lines of assembly is assembled as several units and linked as one
(`docs/ABI.md`, link boundary, with its `FENRIR_UNIT_LINES` and
`FENRIR_UNIT_REPORT` knobs). A command reports a refusal rather
than silently selecting another compiler.

| Invocation | Module entry |
|---|---|
| `fenrir --emit=tokens FILE.lu` | `front.emit(path: str, mode: str) -> int`, mode `tokens` |
| `fenrir --emit=ast FILE.lu` | `front.emit(path: str, mode: str) -> int`, mode `ast` |
| `fenrir --emit=typed FILE.lu` | `types.emit(path: str) -> int`, over `types.load(path: str) -> Source` |
| `fenrir asm FILE.fir -o OUT.s` | `x86.assemble(path: str, output: str) -> int` |
| `fenrir fir FILE.fir -o OUT.fir` | `x86.canonical(path: str, output: str) -> int` |
| `fenrir link ARGS...` | `x86.link(args: List[str]) -> int` |
| `fenrir interpret FILE.fir --steps N --bytes N --report OUT [--costs COSTS] [-- ARG...]` | `interp.command(args: List[str]) -> int`; verified, bounded FIR execution; the program's arguments after `--` |
| `fenrir build FILE.lu -o OUT` | `lower.build(path: str, output: str) -> int` |
| `fenrir run FILE.lu` | `lower.run(path: str) -> int` |
| `fenrir --emit=fir FILE.lu` | `lower.emit(path: str, mode: str) -> int`, mode `fir` |
| `fenrir --emit=asm FILE.lu` | `lower.emit(path: str, mode: str) -> int`, mode `asm` |
| `fenrir --version` | `main` itself: prints `fenrir VERSION` (what `version()` in `src/main.lu` returns) and exits 0 |

Replace the implementation of a module entry without changing main's dispatch.
`src/front/` owns lexing, parsing and AST text. `src/resolve/` owns the F1
core's scope check, declarations and name resolution, and `src/types/` the type
checker and the typed text form (`docs/TYPED.md`). `src/fir/` owns FIR and its
always-on verifier; `src/x86/` owns assembly emission and backend driver entries.
`src/lower/` owns the lowering and the source commands. `src/interp/` owns
bounded FIR execution and its outcome protocol. `src/sem/` defines the shared
integer kinds (width, signedness, range), literal rules, string decoding,
checked evaluation and integer-operation classification. The [FIR optimizer](OPTIMIZER.md) runs only when requested (`FENRIR_OPT=on`,
`verify` or `fresh`); `FENRIR_OPT_STATS=1` prints its counters to stderr. `build` writes a
static Linux x86-64 executable and preserves an existing output on any failure;
`run` builds into a private directory under `TMPDIR`, runs the program with
fenrir's stdout and stderr, removes the directory, and exits with the program's
status (128 + N for a signal N). A successful build prints nothing, so under
`run` both streams carry only the program's bytes. `--emit=fir` and `--emit=asm` print the
verified FIR text and the assembly, each byte-identical across runs. AST, FIR
and ABI details belong in their respective interface documents.

| Status | Meaning |
|---|---|
| 0 | Success |
| 2 | Rejection: a syntax, resolution, type or I/O diagnostic (`[conf.exit.static]`), or a tool that could not do the job (a link failure) |
| 4 | Refusal: the program is outside what fenrir implements, F0001, F0002, or F0003 for a build with no `main` (`[conf.exit.refused]`) |
| 70 | Internal compiler error |
| 77 | Test environment cannot run a row; never a compiler refusal |

The differential harness treats 70 and signals as `fenrir-crashes`, 2 and 4 as
`fenrir-refuses`. Strict mode prints every skip to stdout and fails on it;
none of 2, 4 or 70 can be skipped. Under `interpret`, `FIR_STEP_BUDGET` and
`FIR_MEMORY_BUDGET` return 4; `FIR_INTERNAL` returns 70. Its separate outcome
file (`docs/FIR.md`) distinguishes a normal program exit 4 or 70 from a tool
refusal or failure. The interpreter never chooses another backend when a
budget is exhausted.

The host builtins fenrir's own source calls are in the core and lower to FIR's
`host`: the four reads below, and `env_get`, `env_set`, `fs_open`,
`fs_read_chunk`, `fs_close`, `fs_create`, `fs_write_bytes`, `fs_create_dir`,
`fs_remove`, `fs_remove_dir`, `fs_rename`, `os_spawn_fds` and `os_wait_status`
(edition 10). `interpret` answers every one, with fenrir's own working
directory, environment and children. The host read builtins `env_args`, `fs_read_text`, `fs_read_bytes` and
`fs_read_dir` (`[os.host.sigs]`) are in the core and lower to FIR's `host`
(edition 9), which `interpret` answers: `env_args` with the arguments after
`--` (none without it). Native code calls `env_args` and `fs_read_text`, whose
runtime entries are published (`[abi.native.host]`, docs/ABI.md). `build`, `run`
and `--emit=asm` refuse a program that calls any other host builtin, at the first
such call, exit 4: `error[F0001]: not yet in fenrir: host builtin `NAME` on the
native backend (wolf-lang#1273)`. A program argument that is not UTF-8 never
reaches the interpreted program: fenrir's own `env_args` traps first
(`trap(argument-utf8)`, naming fenrir's own argv index); a native program's
`env_args` traps when it is called, naming the program's.

## Build and staging

Python 3.11+, curl and a native C toolchain are needed. `tools/fetch-toolchain`
stages immutable, twice-digest-checked inputs under `.wolf-bin/`: `wolf`,
`lupin`, `std`, `reference/{spec,corpus}`, `clef/`, `ligature/`, `bundle/`
and `musl/libwolf_rt.a`. The assembler and linker paths contain pinned source;
`tools/build-tools` compiles their executables as `.wolf-bin/bin/{clef,ligature}`
on the development host (Linux x86-64 or macOS arm64). Runtime bytes are the musl release archive the manifest pins.
`tools/build [-o OUTPUT]` uses only `.wolf-bin/wolf` and the bundled std;
the default output is `target/fenrir`. It does not accept a PATH compiler.
Nothing is installed globally. macOS builds the front end with stage 0; fenrir's
output target is Linux x86-64 and PAX, not Mach-O.
