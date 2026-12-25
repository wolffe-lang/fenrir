# FIR 1

FIR is a typed, deterministic, block-argument intermediate representation. It
is independent of any other compiler IR. Its authority is the Wolf specification
at `3fc86f77`, especially `[mem.model.order]`, `[abi.native]`, `[conf.trap]`,
`[type.numlit.cast]`, `[type.wrap.div]` and `[type.interp]`. The backend
implements the integer kinds, booleans, strings, aggregates of those, enums,
lists of any element type, maps, typed stack slots and string rendering. It is not yet the full Wolf
language. The change record at the end lists what each edition added.

## Representation

Module tables are ordered and indexed by dense zero-based integers. The fixed
types are:

| id | type | words | canonical word |
|---:|---|---:|---|
| 0 | `unit` | 0 | none; a unit value cannot be used |
| 1 | `int` | 1 | signed 64-bit |
| 2 | `bool` | 1 | exactly 0 or 1 |
| 3 | `str` | 2 | pointer, then byte length |
| 4 | `List[int]` | 1 | an opaque runtime handle |
| 5 | `i32` | 1 | signed 32-bit, sign-extended |
| 6 | `i64` | 1 | signed 64-bit, distinct from `int` |
| 7 | `u8` | 1 | unsigned 8-bit, zero-extended |
| 8 | `u64` | 1 | unsigned 64-bit |
| 9 | `uint` | 1 | unsigned 64-bit, distinct from `u64` |

Ids 1 and 5–9 are the **integer kinds**; they are the same ids the typed tree
gives them (`docs/TYPED.md`). Their width, signedness and range are defined once,
in `src/sem/`, keyed by the kind's name (`fir.kind` maps an id to it); the
verifier's constant check, the emitter's checks and the typed tree's checker
read that table and no other. Types from 10 on are structs, one per `struct`
record in order. A struct's fields name earlier types: an integer kind, `bool`,
`str` or an earlier struct, never `unit` or the list handle. A struct may have
no fields; its width is then zero words, and its values may still be used.
Fields occupy whole words in declaration order without padding; a struct's
width is the sum of its fields'.

A module holds UTF-8 blobs, source sites, struct types and functions. A site
names a nonempty file blob and positive, one-based line and column. Blob 0 is the
entry's path; a member file of the entry's module gets a blob the first time one
of its sites is lowered, so a one-file program's blobs are unchanged. Function 0
is the entry, takes no parameters and returns int (the process status).
Functions have declared parameter and result types, typed stack slots and
ordered blocks. Block 0's parameters exactly match the function's parameters.

**Values are block-local SSA.** Parameters are numbered first, then every
instruction receives the next value number, including unit instructions (which
cannot be used). An operand must name an earlier non-unit value in this same
block. Every cross-block value travels through explicit branch operands and
becomes a parameter at the destination. This is an intentionally stricter,
sealed-block dominance discipline, not a claim to accept arbitrary global SSA.
It makes dominance verification linear without a dominator fixed-point pass.
Loops carry values through their header's parameters. All branches perform
parallel copies: sources are staged before any destination parameter is written.

**Stack slots are function-wide places.** A slot has a non-unit type and is
named by its index. `load` copies a slot, or a field path inside it, into a new
value; `store` copies a value into a slot or a field path. Slots carry locals
and `var` places across blocks, so a lowering need not thread every local
through block parameters. Loads and stores run in instruction order. The
verifier checks every slot index and path statically; reading a slot before
any store is the producer's error, not a verifier rule.

Every block ends in exactly one terminator. No instruction follows it. There
are no implicit fallthroughs. Calls may have arbitrary arity; they name a
function index, with arguments and result checked against its declaration.

## Text grammar

ASCII whitespace separates tokens. Decimal integers are signed 64-bit values;
counts and references must be nonnegative and fit the corresponding table.
Blobs use lowercase hexadecimal UTF-8 bytes (`-` means empty). There are no
comments, quoted strings, implicit names, escapes or discarded trailing tokens.
The printer emits one record per line and a final newline. Noncanonical decimal
spellings are accepted but normalize on printing. Printing, parsing and printing
again is a byte fixed point. Editions 1 through 5 are read: a `fir 0` module is
refused by name rather than having its struct ids silently reinterpreted.

```text
fir 1
blobs COUNT
blob HEX
... COUNT records
sites COUNT
site FILE_BLOB LINE COLUMN
... COUNT records
structs COUNT
struct FIELD_COUNT TYPE...
... COUNT records (type IDs start at 10)
functions COUNT
function RESULT_TYPE PARAM_COUNT TYPE... SLOT_COUNT TYPE... BLOCK_COUNT
block PARAM_COUNT TYPE... INSTRUCTION_COUNT
OP RESULT_TYPE SITE DATA_COUNT INTEGER... USE_COUNT VALUE...
... records according to counts
end
```

Every instruction carries a valid site, including constants and terminators.
`DATA` holds immediate integers, never SSA uses. Every `USE` is a block-local
value reference. The op table defines the exact data and use arities. `K`
below is one integer kind, the same kind for every operand and the result.

| Op | Result | Data | Uses | Effect / trap |
|---|---|---|---|---|
| `const` | an integer kind or bool | one literal | none | the literal's 64-bit pattern must be a canonical value of its kind (`u64` 2^64 − 1 is −1); a bool is 0 or 1 |
| `string` | str | blob index | none | immutable static UTF-8 view |
| `add`, `sub`, `mul` | K | none | K, K | checked in K: a result outside K traps overflow |
| `div`, `rem` | K | none | K, K | zero divisor traps div-zero; signed MIN / −1 and MIN % −1 trap overflow; unsigned kinds divide unsigned, truncating |
| `eq` | bool | none | two of one type: K, bool or str | value equality; str bytewise |
| `lt` | bool | none | two of one type: K or str | signed or unsigned by K; str byte order |
| `not` | bool or K | none | the same type | logical negation on bool; bitwise complement within K's width, never a trap |
| `struct` | struct type | none | one value per field | whole-value construction |
| `field` | field type | field index | struct | whole-field copy |
| `load` | the place's type | slot, field index... | none | whole-value copy out of the slot or field path |
| `store` | unit | slot, field index... | the place's type | whole-value copy into the slot or field path |
| `call` | callee result | function index | declared arguments | ordered call; callee retains its sites |
| `concat` | str | none | str, str | runtime string buffer, ambient allocation |
| `format` | str | none | one or more of K, bool, str | one runtime string buffer renders each part in order: an integer in decimal, with `-` only on a negative value (unsigned kinds never negative); `true`/`false`; a str as its bytes |
| `list` | List[int] | none | none | fresh ambient runtime list |
| `push` | unit | none | List[int], int | append through runtime; no retained element pointer |
| `get` | int | none | List[int], int | bounds at this instruction's site |
| `len` | int | none | List[int] | runtime length |
| `print` | unit | none | int, bool or str | one line on stdout |
| `jump` | unit | target block | target's arguments | terminator |
| `branch` | unit | true block, false block, true argument count | bool, true arguments, false arguments | terminator |
| `return` | unit | none | result, or none for unit | terminator |
| `trap` | unit | trap kind number | none; for assert, optionally its str message | terminator; source site required |

Negation has no instruction: `-x` in a kind is `sub` from a `const 0` of that
kind, which traps overflow exactly where `[type.wrap.div]` and the typed tree
say it does (a signed MIN, any nonzero unsigned value). A struct hole, `()` and
literal text are rendered by the producer as `format` parts and `string`
constants, so the backend renders only scalars.

Trap numbers exposed here are 1 overflow, 2 div-zero, 3 bounds and 4 assert,
the numbers the runtime's trap entry reads (`docs/ABI.md`). Other kinds are rejected until a backend
implementation and runtime-interface evidence are added. An `assert` trap may
carry its message, already evaluated on the failing path as `[conf.trap.assert]`
requires; only `assert` may carry one. The pinned runtime's ordinary build prints
no assertion message, and neither does this backend, so the trap report equals
the reference's; the message stays in the FIR for a later rendering.
Arithmetic has no unchecked/profile-dependent variant. Runtime allocation
failure is runtime-owned; FIR does not invent an allocation-site report that the
runtime API does not expose. List push is an explicit mutable effect on its
handle; earlier lowering must enforce Wolf ownership and exclusivity. FIR does
not claim to implement the memory checker or deep copying of owning values.

## Numeric domains (edition 5)

Edition 5 adds `numeric RESULT SITE 3 MODE SOURCE TARGET USE_COUNT VALUE...`.
The fixed type ids and all earlier instruction meanings stay unchanged.
A domain is explicit even when its values use a wider FIR word carrier:

| Domain code | Source-language type | FIR carrier |
|---:|---|---:|
| 0 | `int` | 1 |
| 1 | `uint` | 9 |
| 2, 3 | `i8`, `i16` | 1 |
| 4, 5 | `i32`, `i64` | 5, 6 |
| 6 | `u8` | 7 |
| 7, 8, 9 | `u16`, `u32`, `u64` | 8 |
| 10–19 | `wrapping[T]`, in the same order as codes 0–9 | 1 if signed, 8 if unsigned |
| 20, 21 | `char`, `byte` | 1 |

Narrow signed values are sign-extended; narrow unsigned values are
zero-extended. Width, signedness, bounds, normalization and the interpreter's
numeric answers come from `src/sem/`. A carrier does not introduce a source
conversion: only this instruction's explicitly recorded operation does.

| Mode | Meaning | Uses |
|---:|---|---:|
| 0 | cast from SOURCE to TARGET | 1 |
| 1–5 | addition, subtraction, multiplication, division, remainder | 2 |
| 6–8 | bitwise and, or, xor | 2 |
| 9, 10 | left shift, right shift | 2 |
| 11, 12 | negation, bitwise complement | 1 |

The verifier checks all three data words, mode/domain bounds, use arity,
source carriers and the target result carrier. Arithmetic has equal SOURCE
and TARGET integer domains; `char` and `byte` occur only in explicit
conversions. Producers must supply canonical source-domain words, just as
they must initialize stack slots before loading them. Hand-written FIR is
not a source-language type checker: its explicit numeric conversions do not
broaden the set of source casts the front end admits.

A plain cast preserves the source value or traps `overflow`. A wrapping
integer target truncates to its own width; leaving that domain preserves the
held value or traps. `int` to `byte` truncates to eight bits. `int` to `char`
traps for negative values, values above `0x10FFFF` or the surrogate gap;
`char`/`byte` to `int` is total. The source checker admits these bridges and
identity conversions, not implicit conversions between distinct scalars.

Plain arithmetic is checked in the target domain. Wrapping arithmetic
normalizes after every operation; signed MIN divided by -1 yields MIN and
its remainder is zero. A zero divisor always traps `div-zero`. Complement
is total and remains in its domain. Plain shifts require a nonnegative
count: left shift is multiplication by the corresponding power of two,
with overflow checked; right shift is floor division. A count at or past
the width yields zero (or -1 for a negative right-shift operand); a nonzero
left-shift operand then overflows. Wrapping counts are modulo the width.
The engines implement these rules without a loop proportional to the count.
All traps retain this instruction's site. Execution costs constant work per
numeric instruction and requires no extra retained per-step storage.

The text printer chooses edition 5 only for modules containing `numeric`;
earlier modules keep their existing canonical edition and bytes.

## Verifier and complexity

`fir.verify` validates table references and sizes, instruction schemas, value
types, constant ranges, slot indices and field paths, block-local dominance,
branch signatures, call signatures, terminators and sites. Parsing calls it
before returning; formatting and assembly generation call it again before
producing output. There is no disable switch. Every transform, the lowering
included, must call it before returning its module.

The parser and printer are O(input/output bytes). Verification is O(types +
fields + sites + slots + blocks + instructions + operands + path lengths),
using dense indexed tables, never the runtime Map. Layout and stack assignment
are O(values + slots + aggregate words). Emission is O(emitted bytes + copied
words). Aggregate word count is included in the size metric; a nested type that
doubles its width is not a constant-size backend input. Scaling tests must
report both work and bytes at N, 10N and 100N. There is no whole-function
search per use or instruction.

## Module interfaces

```text
fir.parse(source: str) -> Module ! {Bad(str)}
fir.verify(module: Module) -> () ! {Bad(str)}
fir.format(module: Module) -> str ! {Bad(str)}
x86.emit(module: fir.Module) -> str ! {Bad(str)}
x86.assemble(path: str, output: str) -> int
x86.canonical(path: str, output: str) -> int
x86.link(args: List[str]) -> int
```

`parse` verifies before returning. `format` and `emit` verify their inputs again.
The driver treats parse failures as input refusals (2), and subsequent invariant
failures as internal errors (70). It writes no assembly for an invalid module.
`fenrir fir INPUT -o OUTPUT` is the canonical text command; `asm` emits assembly.
The parser limits a struct to 1,048,576 words, rejecting larger structs by name
rather than overflowing layout arithmetic. Cached field offsets and widths are
verified, not trusted, and rebuilt by the text parser.

## Bounded interpreter

The interpreter executes FIR 1 without changing its text or instruction
semantics. Interpreting FIR does not broaden source-language acceptance.

```text
interp.run(module: fir.Module, max_steps: int, max_bytes: int) -> Outcome ! Failure
fenrir interpret INPUT.fir --steps N --bytes N --report OUTCOME
```

`Outcome` exposes `kind`, `status` and `code`: `kind` is `exit`, `trap` or
`refused`; `status` is the process status, and `code` is empty except for a
budget refusal. The in-memory entry verifies the module, writes only executed
program output, and returns its outcome without printing tool diagnostics.
The CLI parses FIR text and invokes the same entry. Invalid input remains a
named FIR rejection (2), not a program trap, and preserves an existing outcome
file. `Failure` names `Bad(str)` for invalid input and `Internal(str)` for an
interpreter invariant failure; the latter returns 70 and publishes no outcome.
Budgets are explicit nonnegative integers, not host-dependent defaults. The
text reader stops one byte past the byte ceiling whatever it reads, a growing
file or a pipe. `Outcome` also exposes the consumed `steps` and logical `bytes`, and a
trap's kind number and site index.

Plans are built once per run, in O(module size plus operands). Execution costs
its instructions plus the words copied and bytes rendered or compared. Frames
reuse a geometrically grown high-water stack; literal strings are views, not
copies. The monotone ledger charges layout tables, 16 logical bytes per new
stack-capacity word, list capacity in 8-byte elements, container metadata and
string-building storage. These are accounting bytes, not an RSS claim; the
fixed input representation and allocator overhead remain separate. Linux rows
measure the direct child's RSS at N, 10N and 100N nonallocating loop steps.

One step is charged before executing each FIR instruction, including a
terminator. Exhaustion returns 4 with `FIR_STEP_BUDGET`, without executing the
next instruction. The memory ledger counts bytes of retained execution
storage, including its tables, frames, values, lists and constructed strings,
before growth occurs. Its charge is monotone; storage reuse creates no new
allocation. Exhaustion returns 4 with `FIR_MEMORY_BUDGET`, never `alloc-contract`
or a native allocation failure. Input/module storage is fixed in input size;
execution must retain nothing per step outside the charged storage. Calls use
an explicit bounded frame stack rather than relying on host stack overflow.

A program's output before refusal or a trap is preserved. Traps use the native
backend's kind, source site, report bytes and status 134. A cap breach,
`alloc-contract`, prints no site: the runtime raises it inside its allocator
and reports none, so the interpreter reports none either. There is no folding,
reordering or alternate arithmetic profile. Resource refusals print their named
tag on stderr, never a `wolf-trap:` line.

With `--costs COSTS` after the report, the run also writes COSTS as exactly two lines, `steps S` and `bytes B`: the
steps it consumed and the logical bytes its ledger charged (the `Outcome`'s `steps` and `bytes`), after the outcome
file. It is written for a run that executes; an input refused before execution writes none. COSTS may not name the
input or the outcome file, and may not be empty (FIR_LIMIT usage). The outcome file is unchanged by it.

Everything after a `--` that follows the outcome file (or the costs file) is the program's arguments, which
edition 9's `env_args` answers in order; without `--` it answers none.

The outcome file is a separate, closed one-line protocol: `exit N`, `trap KIND`,
or `refused CODE`, followed by a newline. A normal program returning 4 writes
`exit 4`; budget exhaustion writes `refused FIR_STEP_BUDGET` or
`refused FIR_MEMORY_BUDGET`. Harnesses read this record rather than guessing
from a colliding status or from program output.

`tests/backend/interpreter.py --mode smoke` uses only finite, small executable
FIR fixtures, verifier rejection rows and boundary budgets. Its `linux` mode
adds endless control flow, recursion and allocating loops under independent
hard process limits. `tests/backend/interpreter_api.py` compiles a consumer
that constructs FIR in memory and distinguishes exit 4 from both refusals.
The native differential and the core corpus comparison remain required proof;
fixture expectations alone are not equivalence evidence.

## Enum extension contract (edition 2)

This interface preceded its implementation, which the verifier, the text form,
the interpreter and the x86-64 backend now carry (`tests/backend/enums.py`
and its in-memory consumer `tests/backend/enum_api.lu`), and the lowering emits
it for enums and `match`. The fixed ids and all existing instruction meanings
are unchanged.

`Shape` gains `kind: str`, exactly `struct` or `enum`. All aggregates continue
in the single ordered `Module.shapes` table at ids 10 and above. For a struct,
`fields`, `offsets` and `words` retain their current meanings, and a field may
also name an earlier enum. For an enum, `fields` is its nonempty source-order
list of **earlier struct types**, one payload-record type per variant.
`offsets` has one entry per variant, each exactly 1. `words` is one tag word
plus the maximum payload-record width, checked against the existing 1,048,576
word ceiling. A nullary variant uses a zero-field, zero-word payload struct.
The producer erases unit payload fields but preserves their source positions
in its typed-to-FIR mapping. There is no recursively sized aggregate layout.

An enum value contains its zero-based tag followed by the active payload's
words. Its unused tail words are canonical zero padding, not typed values.
Whole enum copies may copy those raw words; they never interpret padding as a
string, list, nested enum or other inactive payload. Enum fields cannot be
read with `field` or by a slot path: the only payload elimination is the
checked `case` terminator below. Whole enum slot loads/stores remain legal.

| Op | Result | Data | Uses | Effect |
|---|---|---|---|---|
| `enum` | enum type | variant index | one value of that variant's payload-record type | write tag and active payload; zero unused padding |
| `case` | unit | variant index, yes block, no block, explicit yes-argument count | enum value, explicit yes arguments, no arguments | compare tag; only on equality extract the matching payload and enter yes, otherwise enter no |

`case` is a terminator. The yes destination's **first parameter** must have
that variant's payload-record type, even when its width is zero. Its remaining
parameters match the explicit yes arguments. The no destination has only its
explicit arguments. Both targets, the variant, every use and every parameter
type are verified. Copies are parallel as for `branch`. Crucially, the tag
comparison precedes every active-payload load or copy: the interpreter and
native backend may not prepare the yes payload unconditionally before the
branch. There is no unchecked payload-projection instruction.

A `case` costs one interpreter step, just like `branch`; its copy/layout space
uses the same existing memory ledger. It introduces no new program trap and
changes no source evaluation order. The lowering evaluates the scrutinee once,
tries patterns and guards in arm order, and uses nested `case` operations for
nested enum patterns and enum rendering. Only the selected guard/body executes.

Edition 2 changes the aggregate-table grammar to:

```text
fir 2
... blobs and sites as in edition 1 ...
shapes COUNT
struct FIELD_COUNT TYPE...
enum VARIANT_COUNT PAYLOAD_STRUCT_TYPE...
... COUNT mixed records, ids starting at 10 ...
... functions and instructions as in edition 1 ...
```

The reader accepts editions 1 and 2, still never edition 0. Edition 1's
`structs` records create `kind = "struct"`; enums and `case` cannot be smuggled
into that edition. The canonical printer uses edition 1 for enum-free modules
and edition 2 when an enum is present, preserving existing fixture bytes while
making every new capability explicit. Printing reaches a byte fixed point.
The in-memory verifier checks kinds and cached widths/offsets independently of
text parsing. Unknown kinds, invalid payload types/tags and unguarded field
paths through enums are named FIR rejections, not compiler crashes.

## Collections extension (edition 3)

Edition 3 adds lists of any element type and maps, each one opaque runtime
handle word, and the instructions that read and change them. The fixed type 4
stays `List[int]`, and every edition-1 meaning of `list`, `push`, `get` and
`len` on it is unchanged.

`Shape.kind` gains `list` and `map`. A `list` shape has one field, its
element type; a `map` shape has two, its key and value types. Both are one
word wide, and `offsets` holds a zero per field. Each component is an earlier
non-unit type (an integer kind, `bool`, `str`, the list handle or an earlier
shape; from edition 6 any shape in the table, see below). A list of `int` is the fixed type 4, so a `list 1 1` shape is refused,
and an element or value of no words is refused: the runtime copies elements
through caller words, and an empty record has none. A map key is `str`,
`bool` or an integer kind, the keys the runtime compares by bytes or as
strings. Struct fields may now name type 4 and list and map shapes.

An **option** of `T` is an enum of exactly two variants, in this order: a
one-field record of `T`, and the empty record. The recoverable reads answer
one: the first variant on a hit, the second (tag 1, zero padding) on a miss.

| Op | Result | Data | Uses | Effect / trap |
|---|---|---|---|---|
| `list` | any list type | none | none | a fresh empty list |
| `push` | unit | none | list of E, E | append a copy of the element's words |
| `get` | E | none | list of E, int | the element; outside `0 <= i < len` traps bounds at this site |
| `set` | unit | none | list of E, int, E | replace the element whole; out of range traps bounds |
| `read` | option of E | none | list of E, int | the element, or the empty variant out of range |
| `pop` | option of E | none | list of E | remove and answer the last element, or the empty variant |
| `slice` | the list type | none | list, int, int | a fresh list of elements `lo .. hi`; traps bounds unless `0 <= lo <= hi <= len` |
| `len` | int | none | list or map | element or entry count |
| `clear` | unit | none | list or map | drop every element or entry; storage is kept |
| `map` | any map type | none | none | a fresh empty map |
| `insert` | unit | none | map, K, V | bind the key: replace a bound value in place, or append a new entry |
| `lookup` | option of V | none | map, K | the bound value, or the empty variant |
| `remove` | option of V | none | map, K | unbind the key and answer its value, or the empty variant |
| `pairs` | list of `struct(K, V)` | none | map | a fresh list of every entry as a key-and-value record |

A map keeps its entries in insertion order: `pairs` reports them in that
order, rebinding a key keeps its place, and `remove` closes the gap. Key
equality is bytewise for `str` and by value for the other key types. No
instruction retains a pointer into a list or map: reads copy out, writes
copy in, and the handle is the only reference.

Copying a handle copies the reference, not the elements. The lowering makes
every deep copy that Wolf's value semantics requires (`docs/LOWERING.md`), so
FIR itself never copies a container's contents implicitly.

Edition 3 changes the shape grammar to admit two more records, still in the
one ordered table:

```text
fir 3
... blobs and sites as in edition 1 ...
shapes COUNT
struct FIELD_COUNT TYPE...
enum VARIANT_COUNT PAYLOAD_STRUCT_TYPE...
list 1 ELEMENT_TYPE
map 2 KEY_TYPE VALUE_TYPE
... COUNT mixed records, ids starting at 10 ...
... functions and instructions as in edition 1 ...
```

A `list` or `map` shape, or any of `set`, `read`, `pop`, `slice`, `clear`,
`map`, `insert`, `lookup`, `remove` and `pairs`, in an edition-1 or edition-2
module is a `FIR_SYNTAX` refusal, and a struct field of type 4 in those
editions is `FIR_TYPE`. The printer emits the lowest edition that carries the
module, so every enum-free, collection-free fixture keeps its edition-1 bytes
and every collection-free enum fixture its edition-2 bytes.

In the bounded interpreter a list is a flat run of element words with a
length and a capacity; a map is its entries' words in insertion order and an
open-addressed index over them. A list's capacity grows geometrically from
four elements, and each new capacity's bytes are charged to the memory ledger
before it exists; a map charges its entry storage the same way and its index
at eight bytes a slot. Containers are never freed during a run, so the charge
stays monotone. A `remove` or `clear` rebuilds the map's index, so it costs
the map's entries for that instruction; every other collection instruction
costs the words it copies. `tests/backend/collections.py` measures the
least budget that lets a filled list or map run, and holds each element's
charge between 8 and 64 bytes a word at N, 10N and 100N.

## Strings extension contract (edition 4)

This contract precedes its consumers. Edition 4 adds `text`; fixed type ids,
word layouts, all older instructions and older fixture bytes are unchanged.
The canonical printer selects edition 4 only when `text` occurs.

Every `text` instruction has immediate data `[operation, mode]`, except
rendering, whose data is `[4, packed_spec, flavor]`. All operands are evaluated
before the instruction. Strings are valid UTF-8; offsets and lengths are
bytes, and checked slices reject a split code point (`[mem.str.get]`). An
option is the edition-3 two-variant convention, with canonical zero padding
on a miss.

| Operation | Result | Operands | Mode and behavior |
|---:|---|---|---|
| 0 | int | str | mode 0; byte length |
| 1 | str | str, int, int | endpoint flags below; checked slice, `bounds` on invalid bounds or boundary |
| 2 | option of str | str, int, int | endpoint flags below; recoverable slice, never a program trap |
| 3 | int | str, int | mode 0; unsigned byte as 0..255, `bounds` outside the bytes |
| 4 | str | one scalar | packed primitive format; flavors 0 str, 1 signed integer, 2 unsigned integer, 3 bool, 4 Unicode scalar held in int |
| 5 | option of int | str, str | mode 0 find, 1 reverse find; byte offset or miss |
| 6 | bool | str, str | mode 0 starts-with, 1 ends-with, 2 contains |
| 7 | int | str, str | mode 0; non-overlapping count, empty needle gives zero |
| 8 | str | str, int | mode 0; repeat, negative count traps `assert` at this site |
| 9 | str | str, str, str | mode 0; replace; empty needle is identity |
| 10 | list of str | str, str | mode 0 split, 1 words, 2 lines; unused separator is still a str operand |
| 11 | option of int | str | mode 0; decimal `to_int`, parse failure is a miss |
| 12 | str | str | mode 0 trim, 1 trim-start, 2 trim-end |
| 13 | List[int] | str, int, int | materialize a byte window (mode 0) or decoded scalar window (mode 1); invalid bounds trap, and scalar windows also require UTF-8 boundaries |
| 14 | int | str, int | mode 0; at a scalar boundary before the end, return UTF-8 width (1–4) for frozen White_Space, negative width otherwise; invalid index/boundary traps `bounds` |
| 15 | str | str | mode 0 lowercase, 1 uppercase; the public runtime's full case mapping into a fresh str, whose byte length may differ |
| 16 | option of str | List[int] | mode 0; each word's low eight bits are one byte; valid UTF-8 is copied into a fresh str, anything else is the empty option |
| 17 | unit | str | mode 0 writes the bytes to standard output, 1 to standard error followed by a newline, 2 to standard error |
| 18 | option of int | List[int], int, int | mode 0; the first index at or after the third operand whose word equals the second, the empty option when there is none or the start is outside `0..len` |
| 19 | int | List[int], int | mode 0; how many words equal the second operand |

Operation 14 retains no storage and examines at most four input bytes. Zero is
never a valid result. It is the bounded scalar step for generated word cursors,
not a locale-dependent host predicate. The native backend shares one private
leaf across all such instructions instead of expanding a scalar decoder and
25-scalar membership graph into stack-everything code at each helper. This is a
primitive implementation choice, not an IR optimization pass or a raised tool
memory limit.

Operation 1 and 2 modes are endpoint flags: bit 0 makes the lower endpoint
end-relative, bit 1 the upper endpoint end-relative, and bit 2 makes the upper
endpoint inclusive. Producers replace absent lower/upper endpoints with 0/byte
length. Normalization checks each relative distance before subtraction and the
inclusive endpoint before adding one; an invalid domain never overflows.
Operation 1 traps `bounds` and operation 2 returns the empty option for that
same domain, including extreme signed offsets.

Operation 15 maps whole strings (`ß` uppercases to `SS`), never one scalar at
a time, and follows the public runtime's Unicode case tables: no case table
is part of FIR. Operation 16 is `str_from_utf8`'s construction: the result
never shares the list's storage, so a later write to the list leaves the str
unchanged. Its miss is the source row's `utf8` tag, carried as the option's
empty variant like every other recoverable text result.

Operation 17 is `print_raw`, `eprint` and `eprint_raw`; `print` keeps its own
instruction. Each write is flushed in program order with every other write to
the same stream. Operations 18 and 19 are `bytes_find` and `bytes_count`
(`[mem.list.bytes]`) over a byte list's canonical words: they never trap,
allocate nothing and cost one step for the whole scan.

Operation 3 additionally admits mode 1 with an int-option result: a
recoverable byte read, with an empty option outside the bytes. Operation 13
uses canonical word elements regardless of the public runtime's native byte
or character stride. A source byte view consumed by length, indexing or
iteration lowers to reads of the str pair, not to operation 13; a binding,
return or unclassified call argument materializes. Scalar lists always
materialize. The native character-list adapter reads the runtime's 4-byte
cells into zeroed canonical words; it does not guess a container header.

A scalar's source-language distinction may be erased to its canonical word:
`byte` and `char` use int words, while a source character's rendering uses
flavor 4 rather than numeric rendering. Producers retain source types in the
typed tree, enforce source operator rules there, and choose the rendering
flavor before erasure. Flavor 4 follows the public runtime entry's rule for
an invalid scalar word: U+FFFD, never undefined behavior. Ordinary source
characters always satisfy the scalar invariant.

Operation 4 carries a parsed constant spec, never a runtime grammar string.
Bits 0–7 are an ASCII fill byte (zero selects space), 8–9 alignment (0 default,
1 left, 2 center, 3 right), 10 plus, 11 sign-aware zero padding, 12 width present,
13 precision present, 16–31 width, 32–47 precision, and 48–50 radix (0 decimal,
1 binary, 2 octal, 3 lowercase hex, 4 uppercase hex). Unlisted bits are zero;
width and precision are at most 65535. Unsignedness remains flavor 2, not a
source-supplied spec bit. The verifier rejects invalid bit plans and fields
inapplicable to the flavor. Precision applies only to str/scalar text and
never splits a UTF-8 code point; bool permits padding only, and integers forbid
precision. Zero padding cannot combine with explicit alignment. Rendering costs
its scalar digits plus input/output bytes; the interpreter precharges the
bounded output and temporary storage before construction.

The verifier checks operation, mode, arity, operand/result types and option
shapes. Edition 1, 2 or 3 text cannot contain `text`. The interpreter charges
retained string views and constructed storage before growth; exhaustion is
its existing named memory refusal, not a string trap. New scans are linear
in input bytes plus output size, apart from the searched needle's documented
cost. There is no transformation or trap folding.

## Float domain and recursive handles (edition 6)

Edition 6 adds two things; the fixed type ids and every earlier instruction
meaning stay unchanged, and the printer picks edition 6 only for a module
that needs one of them.

**The `f64` domain.** Numeric domain 22 is IEEE 754 binary64, carried in the
64-bit unsigned word (type 8) as its bit pattern. On domain 22, modes 1–4
(addition, subtraction, multiplication, division) and 11 (negation) apply;
remainder, the bitwise modes and the shifts do not. Modes 13–18 compare
(`==`, `!=`, `<`, `<=`, `>`, `>=`) two values of one domain, which must be
22, and their result is `bool` (type 2). Mode 0 casts between 22 and a plain
integer domain (0–9) only: integer to float rounds once to nearest, ties to
even; float to integer truncates toward zero and traps `overflow` on NaN or a
value outside the target. Float arithmetic never traps: division by zero
yields an infinity or NaN. A NaN result is the x86 rule, so the two engines
agree bit for bit: an operation with a NaN operand yields the first NaN
operand quieted, otherwise the default NaN `0xFFF8000000000000`. Every
comparison with a NaN is false except `!=`. `text` operation 4 with flavor 5
renders a domain-22 word under the packed spec: the shortest decimal that
reads back to the same double when no type or precision is given, fixed point
under `f` or a bare precision, `e`/`E` scientific (precision 6 by default);
`inf`, `-inf` and `nan` are spelled so, `+` marks every value that is not
negative and not NaN, and zero padding never touches a non-finite value.
`src/sem/float.lu` computes all of it with integer arithmetic only; the
x86-64 backend uses the SSE2 scalar-double forms and the runtime's
`__wolf_rt_strbuf_f64`. Before edition 6 a domain-22 operand, a comparison
mode and flavor 5 are refused by the reader with the edition-5 messages.

**Later list and map components.** A `list` or `map` shape's element, key or
value may name any shape in the table, including a later one or the list
itself; a struct field and an enum payload still name only earlier types.
This is what a type recursive through a handle needs: `enum Tree { Leaf(int),
Node(List[Tree]) }` lowers to a list shape whose element is the enum, placed
before the payload record that holds the list and the enum that holds the
record. It is sound because a list or map value is one opaque handle word
whatever it holds, so a shape's word width depends only on its struct
fields and enum payloads, which still form an order: every width is finite
and computed in one pass. A type that recurses with no handle in between
has no finite width; the type checker refuses it (E0404) and the verifier
refuses a struct field or payload that names a later shape at every edition.
Values stay finite trees, so walking one (rendering, copying) ends with the
value: the producer emits one render or copy function per type, and its
recursive calls descend into strictly smaller parts of the value. Before
edition 6 a later component that exists in the table is refused as
`FIR_TYPE a later list or map component needs edition 6`; one past the table
remains `FIR_TYPE invalid list element type` (or map), as before.

## Regions (edition 7)

Edition 7 adds two instructions. The fixed type ids and every earlier
instruction's meaning stay unchanged, and the printer picks edition 7 only
for a module that has one of them.

**`region`** takes one datum, the operation. A region is a handle carried in
an `i64` word (type 6):

| Datum | Operation | Uses | Result |
|---|---|---|---|
| 1 | new | none | `i64`, the region |
| 2 | cap | the region, an `int` budget | `unit` |
| 3 | enter | the region | `i64`, the region it replaces |
| 4 | leave | the replaced region | `unit` |
| 5 | free | the region | `unit` |
| 6 | bytes | the region | `int`, its ledger |
| 7 | live | none | `int`, every live region's ledger |

A `region r { }` block lowers to new, an optional cap, and enter. On every
way out of the block it then lowers to leave with enter's result, then free.
`in r { }` is enter and leave. A region value is new and an optional cap
(docs/LOWERING.md).

**`reserve`** takes a list and an `int` and grows the list's storage to hold
at least that many elements. A list's `reset` is the existing `clear`, which
keeps the storage.

**The interpreter's ledger.** Each region keeps a byte count, a cap and a
freed mark. The units are the interpreter's own; only the relations the
corpus prints are comparison surface (docs/MEMORY.md):
- A list or map is born in the ambient region, and its growth charges the new
  capacity times its element's bytes to that birth region. A `u8` or `bool`
  element is 1 byte, an `i32` 4, and anything else its words times 8.
- `reserve` charges the reserved capacity.
- A string the program makes charges its bytes to the ambient region. Making
  covers rendering, `repeat`, `replace`, case mapping and construction.
- live is the sum over every region not yet freed. An allocation outside
  every region charges none.
- A charge past a region's cap traps `alloc-contract` (kind 6) at the
  allocating instruction. A negative cap traps the same way at cap.
- Storage made in a region is poisoned when the region is freed. An
  instruction whose `str`, list or map operand is poisoned storage traps
  `region-fault` (kind 7) at that instruction. A view keeps its source's
  region. A literal and storage made outside every region are never poisoned.
  This is fenrir's own check, never a parity verdict: no correct program
  reaches it, and natively such a read sees freed memory.

Before edition 7 either instruction is refused by the reader as
`FIR_OPCODE region needs edition 7` (or `reserve`). An unknown operation is
`FIR_OPCODE`, a missing datum `FIR_ARITY`, and a handle that is not an `i64`
`FIR_TYPE`.

## Byte-list extension contract (edition 8)

This contract precedes its implementation. It corrects the storage of already
accepted `List[byte]` programs; it adds no source syntax or memory-checker
acceptance. The fixed types and every old instruction meaning remain unchanged.

FIR is fenrir's own intermediate form: its declared readers are fenrir and its
in-repository tests/API consumers; clef reads emitted assembly and ligature reads
objects, not FIR. The public CLI and Module APIs nevertheless make saved `.fir`
files a versioned format surface, not disposable serialization.

### Edition compatibility

- Valid editions 1–7 remain readable with the same semantics and canonical
  bytes; edition 0 remains refused. Unknown future editions are refused by name,
  never interpreted as the newest supported edition.
- Fixed IDs 0–9 remain fixed. In particular, type 4 is the legacy word
  `List[int]`; a `fir 8` header does not make it a packed byte list. Source `byte`
  and `char` scalar carriers remain `int` (type 1).
- Printing chooses the maximum required feature edition of the actual Module.
  A byte-list shape requires edition 8, even if no instruction uses it. A region
  in the same module cannot cause an early edition-7 result. Without a byte-list
  shape, old modules keep their previous minimal edition and canonical bytes.
  An edition-8 input containing only edition-1 features canonically prints as
  edition 1; a redundant input header is not preserved.
- Parsing, mandatory in-memory verification, formatting, lowering, interpretation,
  native emission and API consumers implement one schema. A parser-only keyword
  or different storage meanings on the two engines do not implement this edition.
- Later editions retain edition-8 behavior and older readers. New capabilities
  need explicit edition gates; an existing spelling, operand type, layout or
  operation meaning cannot silently be repurposed. A mixed module prints its
  highest required edition, not the edition of the first feature visited.
- Restoring an implementation to this documented contract is a bug fix. Changing
  the contract requires a reviewed edition/change record and compatibility tests;
  a bump alone does not authorize abandoning old readers or rewriting evidence.
- Named rejections, input exit 2, invariant exit 70, preserved output on refusal,
  source trap sites and linear module/operand accounting retain their contracts.

### Dedicated shape

The existing mixed shape table gains exactly this record:

```text
bytes 1 1
```

The first `1` is the field count; the second is type 1, the scalar carrier. A
`bytes` shape has `fields = [1]`, `offsets = [0]` and `words = 1`: one opaque list
handle, with one-byte element storage and zero-extended `0..255` read results in
canonical words. Its ID is assigned in the existing dense table from 10, not a
new fixed ID. Call such a type `B` below. Other field counts/carriers, nonzero or
inconsistent offsets and other cached widths are `FIR_TYPE` rejections.

`list 1 1` remains invalid, not an alias: the ordinary list of int is still type
4. A list containing `B` stores ordinary one-word handles, not packed nested
arrays. Source nominal distinctions remain in the typed tree. No implicit source
conversion or new scalar type is introduced.

For fully defined hand-written FIR, a write to `B` retains the low eight bits of
its int operand: `-1`, `256` and `511` store `255`, `0` and `255`. Reads return
canonical nonnegative words. Source byte operands already obey the source
conversion rules; this storage rule neither adds a source conversion nor asks
the verifier to prove runtime value ranges.

### Operation table

No instruction opcode or text operation number is added. Existing list
instructions recognize `B` with element carrier 1; `B` and type 4 are distinct
in signatures, branch arguments, slots and results. Every instruction retains
its existing site and data/use arities.

| Instruction | Result | Data | Uses | Byte-list effect |
|---|---|---|---|---|
| `list` | B | none | none | fresh width-1 list in the ambient region |
| `push` | unit | none | B, int | append low eight bits |
| `get` | int | none | B, int | zero-extended byte; bounds at this site |
| `set` | unit | none | B, int, int | replace low eight bits; bounds at this site |
| `read` | option of int | none | B, int | canonical hit or existing empty-option convention |
| `pop` | option of int | none | B | remove canonical byte or answer empty |
| `slice` | same B | none | B, int, int | fresh width-1 list; existing bounds rule |
| `len` | int | none | B | element count |
| `clear` | unit | none | B | existing clear/reset and retained-capacity behavior |
| `reserve` | unit | none | B, int | existing capacity behavior with width-1 allocation |

A handle copy still copies a reference. Source deep-copy/materialization helpers
explicitly make fresh `B` lists; FIR gains no implicit deep copy. Native
allocation-width selection is centralized, including byte-window materialization.
Slicing through the runtime preserves the source container's storage width.

The text instruction still has data `[operation, mode]`:

| Operation/mode | Additional edition-8 typing | Unchanged legacy form |
|---|---|---|
| 13/0 | result B; str, int, int materializes a byte window | result 4 remains a width-8 canonical-word list |
| 13/1 | no extension; result remains 4 | decoded scalar window and UTF-8 boundaries unchanged |
| 16/0 | input B; result option of str | type-4 input retains low-eight-bit word adaptation |
| 18/0 | B, int, int; result option of int | type-4 word-equality scan unchanged |
| 19/0 | B, int; result int | type-4 word-equality count unchanged |

These are typed overloads, not new meanings for old records. Operation 13/1
returning `B` is rejected. No arbitrary list shape substitutes for `B`.
Operations 18/19 compare the stored canonical byte to the full int needle, not a
truncated needle. Operation 16 validates UTF-8 and makes independent string
storage; later list mutation cannot change that string. Direct byte views used
only for length/indexing/iteration remain str views; materialization yields `B`.

### Reader and execution obligations

A `bytes` shape in editions 1–7 is refused with
`FIR_SYNTAX a bytes shape needs edition 8`. Invalid operation arities remain
`FIR_ARITY`; wrong types/options/results remain `FIR_TYPE`; invalid text modes
remain `FIR_LITERAL`; unknown text operations remain `FIR_OPCODE`. Older text,
numeric and region feature gates still apply. An in-memory Module needs no
serialized edition field: verification validates the shape and the formatter
infers the required feature edition.

Native creation, literals, constructors, `bytes()`, copies and slices all retain
width 1. Every byte read, recoverable read, pop and scan zeroes its destination
scratch word or explicitly unsigned-loads the byte; stale high bits and sign
extension of 128/255 are forbidden. No runtime header is inspected. No new
runtime entry point or calling convention is proposed; any ABI addition first
requires a linked Linux-musl witness using the pinned public signatures.

Program-region accounting charges byte-list capacity growth at width 1 to its
birth region, including abandoned buffers and reserve. Monotonicity, caps,
poisoning and cleanup order retain their existing rules. Only specified ledger
relations, not absolute cross-engine units, are compared. The interpreter's
separate resource budget must still charge its actual canonical-word buffers
and overhead; width-1 program accounting cannot undercharge eight-byte backing
words. Non-byte storage and accounting are unchanged.

### Copy-accounting amendment

The aggregate charge of a materializing copy is not a conformance ratio.
`[type.byte]` fixes payload layout and byte-list stride at one byte, but
`[mem.region.account.1]` leaves what allocations charge, and by how much, as
per-implementation accounting facts. `[mem.region.outer-write]` and
`[mem.region.copyout]` require the independent copy in the destination region
and cost proportional to its value, not a particular allocation recipe or
numeric byte-copy/int-copy ratio. `[mem.region.cap.1]` explicitly distinguishes
ledger units from payload arithmetic. Total copy charges alone therefore cannot
identify an incorrect payload stride rather than extra allocation/accounting
work. Neither an absolute copy-charge bound borrowed from push history nor a
sevenfold copy-charge ratio is a source-language falsifier here.

Copied values, independence and lifetime remain required. The owned FIR8
representation contract independently requires width-1 `B` allocations, checked
structurally in native output rather than by that unspecified aggregate ratio.
The official `byte_list_ledger` corpus row and its own specified expectations
remain unchanged. This amendment changes the new copy witness, not the oracle
answers, pinned versions or existing corpus evidence.

### Reference capability amendment

The byte-adapter row follows the specification's same-layout, free bidirectional
adapter-cast rule and released wolf's execution answer. The released reference
interpreter reports `unsupported` for `byte as Octet`; this capability gap is
[wolf-interp#392](https://github.com/wolffe-lang/wolf-interp/issues/392).
`tests/memory/byte-reference-gaps.json` pins its exact verdict and reason, with
zero interpreter parity credit. Fenrir must still execute the row correctly on
both engines. If the reference interpreter starts executing it, the pinned gap
row deliberately fails until reviewed; the case is neither dropped nor tuned.

### Frozen checks and expected delta

Before implementation the rows include:

- `edition7-bytes-shape`: an edition-7 file containing `bytes 1 1` must give the
  specific named edition-8 rejection above, exit 2 and preserved output. A generic
  unknown-kind rejection does not satisfy the row.
- `edition8-no-bytes-minimal`: an otherwise edition-1 file with header `fir 8`
  must parse and print canonical `fir 1` bytes. Both format rows are red first.
- Both engines: creation, constructor, materialized `bytes()`, 0/127/128/255,
  get/set/read/pop/iteration/rendering, independent copy/slice mutation, existing
  outward copies, UTF-8 construction and byte scans, reserve/reset, cap/poisoning,
  physical resource bounds and exact trap sites.
- Text and in-memory malformed-shape/type/option/mode/arity rows, mixed feature
  edition selection, fixed-point printing and unchanged old canonical FIR.
- A complete per-row assembly baseline over the old 423-row selection, with an
  explicit allowed-change set by source file and reason. Compare both key sets
  and every supposedly unchanged byte; no inherited numerical count substitutes
  for that set.
- A one-file, one-hunk native plant changes the centralized byte-allocation width
  from 1 to 8. The official byte-ledger row and the structural native allocation
  check on the outward-copy path must detect the break by name. Copied values
  remain a separate requirement, not an aggregate copy-charge ratio. A native-only
  plant is not an interpreter-failure claim.

The sole predicted corpus gain is `memory/byte_list_ledger`. Its specified
relations must all hold on both engines, and every old row must remain equal,
before the measured selection moves from 423 to 424 and the one named byte-list
difference is retired. Historical captures remain unchanged. This prerequisite
is not a new syntax or milestone-completion claim.

## Host reads (edition 9)

Edition 9 adds one instruction, **`host`**: a host builtin of `[os.host.sigs]`
that the interpreter answers through the runtime it was built with. The fixed
type ids and every earlier instruction's meaning stay unchanged, and the
printer picks edition 9 only for a module that has a `host`.

`host` takes one datum, the builtin, and its result is the call's type:

| Datum | Builtin | Uses | Result |
|---|---|---|---|
| 1 | `env_args` | none | a list of `str` |
| 2 | `fs_read_text` | the path, a `str` | its result enum, ok a `str` |
| 3 | `fs_read_bytes` | the path, a `str` | its result enum, ok a packed byte list (`bytes`) |
| 4 | `fs_read_dir` | the path, a `str` | its result enum, ok a list of `str` |

A result enum's variant 0 is a one-field record of the answer, and each other
variant an empty record, one a tag in name order: `denied`, `io`, `not_found`,
then `utf8` (four for 2 and 4, three for 3), as lowering lays out any error
row's result. The interpreter answers `env_args` with the program's arguments
(`interpret … -- ARG...`, argv[1..] by `[os.env.argv]`), reads a file or a
directory listing (sorted, `[os.fs.readdir]`) with the same builtin, charges an
answer as storage of its size to the ambient region's ledger, and answers a
failure with its tag's variant, payload words zero. An answer is made in the
ambient region, but for a text's bytes, which are the process root's
(`[mem.region.create.3]`), so they outlive the region the read stands in.

Native code calls the first two through the runtime entries the specification
publishes for them (`[abi.native.host]`, docs/ABI.md). The other two have no
published entry (wolf-lang#1273): `build`, `run` and `--emit=asm` refuse a
program that calls one by name before lowering (docs/DRIVER.md), and the
emitter refuses such a `host` as an invariant failure (`FIR_OPCODE`).

Before edition 9 the reader refuses `host` as `FIR_OPCODE host needs edition 9`.
An unknown builtin is `FIR_OPCODE`; a missing datum or a wrong operand count
`FIR_ARITY`; a path that is not a `str`, or a result that is not the builtin's
type (its variants, its ok field, an empty tag record), `FIR_TYPE`.

## Host builtins of the drivers (edition 10)

Edition 10 gives `host` thirteen more builtins, the ones fenrir's own drivers
call beside the reads. The printer picks it only for a module that uses one;
under edition 9 the reader refuses them as `FIR_OPCODE host builtin N needs
edition 10`.

| Datum | Builtin | Uses | Ok answer | Tags |
|---|---|---|---|---|
| 5 | `env_get` | `str` | `str` | `missing`, `utf8` |
| 6 | `env_set` | `str`, `str` | none | `invalid` |
| 7 | `fs_open` | `str` | `int` | `denied`, `io`, `not_found` |
| 8 | `fs_read_chunk` | `int`, `int` | `bytes` | `eof`, `io` |
| 9 | `fs_close` | `int` | none | `io` |
| 10 | `fs_create` | `str` | `int` | `denied`, `io` |
| 11 | `fs_write_bytes` | `str`, `bytes` | none | `denied`, `invalid`, `io`, `not_found` |
| 12 | `fs_create_dir` | `str` | none | `denied`, `exists`, `io`, `not_found` |
| 13 | `fs_remove` | `str` | none | `denied`, `io`, `not_found` |
| 14 | `fs_remove_dir` | `str` | none | `denied`, `io`, `not_found` |
| 15 | `fs_rename` | `str`, `str` | none | `cross_device`, `denied`, `exists`, `io`, `not_found` |
| 16 | `os_spawn_fds` | `str`, a list of `str`, a list of `int` | `int` | `denied`, `invalid`, `io`, `not_found`, `unsupported` |
| 17 | `os_wait_status` | `int` | `int` | `io` |

The result enum is laid out as edition 9's, with an empty ok record where there
is no answer. The interpreter calls the same builtin of its own runtime, so a
program it runs changes the real working directory's files, environment and
children. A program's file handles are its own: the first it opens is 3
(`[os.fs.std]`), whatever fenrir has opened. One chunk is at most what the byte
budget still holds. No native code calls any of them (docs/DRIVER.md).

## Interface change record

- **Edition 0** introduced the representation: `unit`, `int`, `bool`, `str`
  and `List[int]`, scalar structs of `int`, `bool` and earlier structs, the
  three trap kinds overflow, div-zero and bounds, and the text form `fir 0`.
- **Edition 1** (the F1 core's lowering needs these):
  - the sized integer kinds `i32`, `i64`, `u8`, `u64` and `uint` at ids 5–9, so
    struct ids now start at 10; `const`, the arithmetic, `eq`, `lt` and `not`
    take every integer kind, with width-aware checks from `src/sem/`;
  - `not` on an integer kind is the bitwise complement;
  - `eq` on bool and str, and `lt` on str;
  - struct fields of `str` and every integer kind, and structs with no fields;
  - typed stack slots on each function, read and written by `load` and `store`
    through field paths; the function record gains `SLOT_COUNT TYPE...`;
  - `format`, rendering scalar parts into one fresh str;
  - the `assert` trap, kind 4, with an optional str message;
  - the text form's header is `fir 1`, and `fir 0` is refused.
- **Edition 2** (enums and `match`): the `shapes` table of `struct` and
  `enum` records; the `enum` instruction and the `case` terminator; header
  `fir 2`, printed only for a module with an enum, so enum-free modules keep
  their edition-1 bytes.
- **Edition 3** (lists, maps and error rows): `list` and `map` shapes; lists of
  every element type; struct fields of type 4 and of list and map shapes; the
  option convention; `set`, `read`, `pop`, `slice`, `clear`, `map`, `insert`,
  `lookup`, `remove` and `pairs`, and `len` on a map; header `fir 3`, printed
  only for a module that needs it.
- **Edition 4, operations 15 and 16:** case mapping and checked construction
  from a byte list. Every earlier operation, mode and fixture byte is unchanged.
- **Edition 4, operations 17 to 19:** raw and standard-error writes, and the
  bulk byte scan. Every earlier operation, mode and fixture byte is unchanged.
- **Edition 6:** numeric domain 22 (`f64`), the float comparisons (modes
  13–18), casts between `f64` and the plain integer domains, `text` flavor 5,
  and list and map components that name a later shape. Header `fir 6`,
  printed only for a module that needs it.
- **F3b, no edition:** `mut`, `take`, `move` and `copy` lower to the
  existing struct returns, loads and stores (value-result, docs/LOWERING.md),
  and an adapter type is its base's FIR type. No instruction, type, mode or
  header changes; every earlier module prints the same bytes.
- **Edition 7** (regions): `region`, with its seven operations on an `i64`
  handle, and `reserve`. The interpreter keeps a per-region ledger and traps
  `alloc-contract` on a cap breach. Header `fir 7`, printed only for a module
  that needs it.
- **Edition 8** (packed byte lists): the explicit `bytes 1 1` shape, low-eight-bit
  writes and zero-extended reads, plus typed byte-container overloads for existing
  text operations 13/0, 16, 18 and 19. No opcode or fixed type is added; type 4
  remains word-backed. A byte shape requires `fir 8` even when unused, and mixed
  features print their maximum required edition. No runtime C signature changes.
- **Edition 9** (host reads): `host`, numbering the four host read builtins
  `env_args`, `fs_read_text`, `fs_read_bytes` and `fs_read_dir`; their results
  are the calls' own types. The interpreter answers it; native code refuses it.
  Header `fir 9`, printed only for a module that needs it.
