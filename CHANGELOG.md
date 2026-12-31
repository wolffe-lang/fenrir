## Unreleased

- A `match` arm can test a range of `char`s: `'a'..='z'` matches by scalar
  value, inside any pattern an integer range can stand in. It was E0808
  (fenrir#40). An end of another type is E0401 at that end, and an empty range
  E0815. The core is now 523 rows, and no row is held as a named refusal.

- `for x in a..=b` runs the last value of its type and stops there: `0..=hi`
  with `hi: u8 = 255` runs 256 times. It trapped `overflow` before the first
  pass. The literals of a `for` header take the type the loop's body decides,
  so `0..=9223372036854775807` is an `int` range where an `int` is wanted; it
  was E0415 (fenrir#41). fenrir no longer traps itself on such a literal end
  when the body lends two elements of one list. The core is now 522 rows.

- A `!T` function's row holds the tags of every value it returns, not only of the
  plain calls it takes under `?`: a returned call, variable, parameter or map
  read, in any branch or arm, and a call of an imported function with or without
  `?`. These were E0602. Where fenrir cannot read a value's tags before typing,
  a struct field's for one, the refusal is F0001 now.

- A tag the expected row lacks is refused where it comes from: E0602, or E0606
  for another payload, at the call inside the `if` branch, `match` arm, block or
  group, not at the whole expression. A fallible value bound, passed or stored
  under a narrower row gets the same codes; it was E0401. An `if` can have
  branches with different rows where the expected row holds both.

- A bare tag raises wherever an expected row reaches it: as a `match` arm's
  value (`0 => io`), in an assignment to a variable of a row type, and in the
  branches and arms of a `!T` function's returned value. A plain arm can stand
  beside a fallible one, and arms can have different rows, where the expected
  row holds them all. A tag also wins over a function, a type or a prelude name
  of its spelling in every such place, not only in a `return` operand and a tail.

- Inside an arm, the name its pattern tests means what it means outside the
  `match` (fenrir#72): `io => { return io }` raises `io` where the function's row
  declares it, `io()` calls a function of that name, and a `!T` function's row
  takes a capitalized tag raised there. fenrir refused these. Newly refused, by
  name: a pattern that binds a capitalized name also spelled as a tag, returned
  from a `!T` function.

- Two corpus rows that call `env_args` or `fs_read_text` join the core, which is
  now 521 rows, all `same` natively and through the interpreter. The census knows
  both calls and their result types. `corpus/faults/stack_overflow.lu` is a named
  difference: fenrir's run equals the reference's native run, but the comparison
  reads the row's declared phase, which records no trap site.

- fenrir types and lowers its whole own source as it stands. Thirteen more host
  builtins are in the core, the ones its drivers call: `env_get`, `env_set`,
  `fs_open`, `fs_read_chunk`, `fs_close`, `fs_create`, `fs_write_bytes`,
  `fs_create_dir`, `fs_remove`, `fs_remove_dir`, `fs_rename`, `os_spawn_fds`
  and `os_wait_status`. They lower to FIR edition 10's `host`, and the
  interpreter answers them, so `fenrir interpret` can now change files, the
  environment and start programs. Native commands refuse them by name (F0001)
  until their runtime entries are published (wolf-lang#1273). The self-census
  compiles `src/` with nothing stubbed, and fenrir's interpreted self builds a
  program into the same executable the real one does.

- fenrir's own drivers call 14 unpublished host builtins, not 18. Files are read
  as bytes through a handle, `fenrir run` starts its program with
  `os_spawn_fds` and names its directory by the first free number, and it stops
  at once when that directory cannot be made for another reason than its name
  being taken.

- fenrir's source no longer lends a value to a call whose later argument writes
  it, which wolf 0.2.48 refuses (E1002, wolf-lang#1275). fenrir kept a copy of
  the lent value there, in its own source the whole type checker, so a
  self-compiled fenrir's memory grew with the square of the program: typing 40
  functions was charged 775 MB and is now charged 117 MB. A self-census smoke
  bounds it.

- Native code calls `env_args` and `fs_read_text`, through the two runtime
  entries the specification publishes for a second implementation
  (`[abi.native.host]`, wolf-lang#1273). A failed read's published number is
  renumbered to the row's own variant, and a non-UTF-8 argument traps
  `argument-utf8` when the program calls `env_args`. A program that calls any
  other host builtin is still refused by name (F0001). The linked runtime
  archive moves alone to 0.2.48, which defines both entries
  (`tools/pin-toolchain --runtime`); the reference wolf, lupin, specification
  and corpus stay, and with them every recorded verdict's identity. The native
  self-census now builds fenrir once, with its arguments and text reads real,
  and that one executable runs every smoke, the tokens of fenrir's own type
  checker read from disk included.

- The bounded interpreter keeps the bytes `fs_read_text` answers in the process
  root, as the specification places them, so a text read inside a `region`
  block can leave it. It trapped `region-fault` there.

- Lowering follows simple immutable path aliases through their declarations.
  A binding used only for reads, including read-only alias chains, no longer
  forces a parameter, loop element or match payload to be copied earlier.
  Writes, returns, mutable or consuming hand-on and unknown uses preserve
  that copy. A new exact emission record names the two changed core rows;
  all earlier records and every other core row's FIR and assembly stay
  unchanged. Alias cost, escape and analysis-scaling rows guard the rule.
  The self-compilation checks still use host stubs and do not establish the
  full bootstrap fixpoint.

- fenrir's FIR verifier reads its module through paths instead of binding a
  field list and a function out of it, so lowering no longer copies the whole
  module at the entry of each instruction's check. Compiled by fenrir itself,
  that copy made verification quadratic: the interpreted self-compiled fenrir
  spent 29.5 million of its 34.6 million steps on it for the self-census's
  sixth smoke, and the native one ran out of memory on a 9,364-line program.
  `last_type` reads the lowering state the same way. The FIR and assembly of
  every program are unchanged. `FENRIR_ENTRY_REPORT=1` names each copy made at
  a function's entry. The self-census pins fenrir's own three and bounds the
  sixth smoke at 6,000,000 steps, and its native leg lowers a 20 by 40
  version of that program.

- Lowering asks whether a plain parameter is only read just where the answer can
  matter: for a parameter whose type owns a list or map. Any other parameter
  needs no copy, and the question walked its whole function body. The FIR and
  assembly are unchanged. A sixth self-census smoke, `--emit=fir` of a pinned
  program whose functions take four `int` parameters and one `List[int]`,
  bounds the interpreter's steps for it.

- The host read builtins `env_args`, `fs_read_text`, `fs_read_bytes` and
  `fs_read_dir` (`[os.host.sigs]`) are in the core, typed with their rows, and
  lower to FIR edition 9's `host`, which the interpreter answers through its
  own runtime: `interpret … -- ARG...` passes the program's arguments. Native
  commands refuse a program that calls one by name (F0001) until the runtime's
  entries have a published contract (wolf-lang#1273). The self-census's
  interpreted fenrir now reads its arguments and its input for real, stubbing
  16 host names instead of 20, and a fifth smoke reads fenrir's own type
  checker from disk, pinned by its digest, under a charge bound.

- A program whose assembly is longer than 10,000 lines is built as several
  assembly units of whole functions, each assembled alone, and linked as one:
  the pinned assembler refuses a source over 100,000 lines (clef#39). A
  function longer than the target is a unit of its own, never split.
  `--emit=asm` and every program under the target are unchanged.
  `FENRIR_UNIT_LINES=N` sets the target and `FENRIR_UNIT_REPORT=1` writes the
  grouping to standard error. fenrir now builds itself natively from the
  self-census's stubbed copies, and the four smokes run as executables in a
  backend job of their own, `self-native`.

- A plain argument is passed as it is, without the deep copy every call made of
  it: the callee copies a `read` parameter once, at entry, only where its body
  moves it out or stores it (`[mem.tier0.mode.read]`). On the interpreter,
  fenrir's own front end over a 2,850-byte input is charged 13 MB, where it was
  4.55 GB: a fixed base of about 8.2 MB and about 1,710 bytes an input byte.
  `interpret --costs OUTPUT` writes the run's consumed steps and charged bytes.
  A place passed `read` whose place a later argument of the same call writes,
  the two conflicting by the path rule of one call's claims, keeps its copy
  until wolf-lang#1275 is answered. 62 core rows change their emitted text,
  listed with a classification in records of their own.

- The outer-write plan (which locals are made where they are declared, and
  which functions are fresh) is computed once a unit and handed to lowering,
  which computed it a second time before. `FENRIR_PLAN_WALKS=1` writes each
  plan's rounds to standard error, and a row holds a unit to one plan. The
  emitted FIR and assembly do not change.

- One call's claims are exclusive (`[mem.tier0.excl]`): two claims whose places
  conflict (`mut` arguments, a `mut` receiver, a `mut` inside a later argument),
  or a claim beside a conflicting non-`Copy` place passed `read`, are E1002 at
  the reference's site. Paths conflict by prefix; index steps follow
  `[mem.model.place.elem]`, with R1's offsets and R2's literal induction for one
  call's claims. 21 corpus rows the reference refuses with E1002 are now refused
  as it refuses them; a write or a move inside a later argument and a `read`
  parameter's escape stay named differences.

- A call's result counts as made where the call is when its callee is proven
  fresh: every result it gives is made in its own current region (outside any
  `region` or `in` block, never a parameter), found as a least fixpoint over the
  program's functions. `born-by-call` and four more call shapes are placed;
  callees that are not fresh (one that writes `in r`, hands back a parameter,
  calls one that is not, or is mutually recursive) stay refused. fenrir lowers
  its own source without the resolver's `copy`.

- A bare `return` from a function whose result is `()` with an error row lowers
  as the ok half; it was an internal error (FIR_ARITY) in the FIR verifier. The
  resolver's scopes are made where they are declared. With these, fenrir types,
  lowers and assembles its whole own source once the host I/O builtins its
  drivers call are stubbed in a copy, and a gate step (`tests/self_census.py`)
  holds it there, running the self-compiled FIR on fenrir's interpreter.

- An error row may name an imported module's `error` alias, `T ! name.Alias`,
  also inside a braced row (fenrir#44). A private alias is E0304 at the start of
  the path, as both released tools report it, so `rows/negative/error_alias_private`
  now refuses as the oracle does. fenrir now stops on its own source at
  resolution, at the prelude's `env_args`.

- A type of an imported module is a type argument too (fenrir#44):
  `List[name.Type]()`, `Map[str, name.Type]()`, nested, in a tuple, through an
  alias, and as a field's type. One corpus row joins the core through a record
  frozen before the change: 519 core rows, 513 of 863 run rows. fenrir now stops
  later on its own source, at a module-qualified error row alias.

- The census reads a program's modules as fenrir loads them (fenrir#44): an
  entry's tree holds every module it imports, a `use` of a directory module is
  no blocker, and `name.item` resolves through the import. Eleven rows that use
  a directory module join the core through a record frozen before this change,
  and the twelve rows held by name are released: 518 core rows, 512 of 863 run
  rows. Five refuse as the oracle refuses them, among them
  `memory/region_kept_arg_module`, which reaches E1010 across modules: E1010 is
  a check fenrir does not implement. One row of F3's frozen membership record is
  listed outside it, because it reaches an F3 construct only through a module.

- A module imports a directory module with `use a.b` or `use a.b as c`
  (fenrir#44): fenrir loads every imported module, gives each module its own
  namespace, binds each import for its own file, and reaches a `pub` function or
  struct as `name.item`, also as a type. A private item is E0304, an unused import E0305, an
  import cycle E0303, and a missing module E0301; `use std.…`, `use a.{…}` and a
  `use` of an item stay F0001. These behaviours rest on both released tools
  agreeing; where they disagree (an import used from another file of its module,
  a private field read across modules) nothing is pinned. No corpus row enters
  the core through this change: twelve rows fenrir now compiles are held by name
  for a later stage, because the corpus prediction for imports was not written
  before the change.

- A program whose entry has member files beside it in its directory is no
  longer refused with F0001 ("a module of several files"): fenrir reads the
  entry's module, every sibling `.lu` file that is not a standalone entry, and
  parses its files as one unit in name order (fenrir#44). The files share one
  namespace; a name declared in two of them is E0302 in the file that sorts
  later, naming the first declaration's file, and a member's own errors name that member's file, line and column. The
  specification has no modules chapter yet (wolf-lang#1262), so each of these
  behaviours is the one answer wolf and lupin both give. Two corpus rows join the
  core through a record frozen before the change, and three are refused as the
  oracle refuses them: 507 core rows, 501 of 863 run rows. `use` of another
  directory stays outside the core.

- A `.lu` file that begins with a byte order mark, or with a `#!` line, or
  whose name ends `_test.lu`, is a standalone entry beside another entry, as
  `[conf.directive.standalone]` says; fenrir and its corpus reader had read two
  such `corpus/grammar/` files as module members, so every entry beside them was
  refused as a module of several files. The oracle records both as entries, and
  46 grammar rows join the core through a correction frozen before the fix: 505
  core rows, 499 of 863 run rows. Two more are named refusals (fenrir#40,
  fenrir#41). A computed format spec (`{x:>{w}}`) is now a census construct of
  its own (fenrir#42).

- A plain value assigned to a row-typed variable or `mut` parameter
  (`r = 7` where `r` is `int ! {none}`) converts to the result's ok half, as
  the same value does as a declaration's initialiser (fenrir#38); it was
  refused with E0401.

- A `for` binding, a match arm binding and a `get`/`first`/`last` answer hold
  their own value (fenrir#31): an element store through such a binding is
  accepted and writes only that value, a binding that only reads costs no copy,
  and a list read copies an element that holds a list or map. An arm binding of
  a `read` parameter's value is lent, so a store through it is E1014. The
  fifteen rows held for this join the core: 459 of 861 run rows.
  `own-value-delta` seals the 444 earlier core rows' emitted text and allows a
  change only on six rows listed before the change; `abi3-assembly-delta`,
  which sealed 424 of them and could not allow this one, is retired with its
  record kept.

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
