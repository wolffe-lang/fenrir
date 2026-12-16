# Optimizing verified FIR

The source driver leaves optimization off by default. To see the first phase,
run `FENRIR_OPT=on FENRIR_OPT_STATS=1 target/fenrir --emit=fir main.lu`.
`build`, `run` and `--emit=asm` share that path. The optimizer consumes the
[verified module](FIR.md) that lowering returns and verifies it again before
emission. The commands that read textual FIR do not optimize it.

## Subjects and lifetimes

A phase owns a manager and a fixed function table. Function identity is the
index in `Module.functions`, including the entry and generated helpers. The
program is the module, not a source file. A new phase starts empty. Only the
manager commits changes. A function pass gets one body and its query answers,
not the module; it submits edits rather than writing into the function table.

Register each analysis under a dense integer key. Its declaration gives the
subject kind (a function or the program), whether it answers a local question,
the classes of changes it reads and the other keys it may ask for. Answers are
integers, which can also name entries in an analysis's own arena. The cache is
indexed by key and subject. A declaration says what an analysis *can* read;
reverse edges, recorded at actual reads, say what this particular answer
*did* read. On a commit:

* Drop the function's local answers except those declared preserved.
* Drop a program answer if it read this body and its sensitivity overlaps the
  changes. No change classes means all classes.
* Follow the dropped answers' reverse edges. An edge names a generation of a
  reader, so an old dependency cannot evict a newer answer.

One program analysis asks whether a particular function returns a known
boolean. It recognizes exactly two single-block, no-argument forms: a boolean
constant followed by a return of that value, or a call followed by a return of
its result where the callee has the first form. The second form asks for the
callee's local literal fact. Other shapes, including recursive wrappers, yield
unknown. This question needs neither a recursive summary nor a call index.

`FENRIR_OPT=fresh` bypasses reuse. `FENRIR_OPT=verify` checks each hit against
a fresh evaluation, including any dependencies. It also compares the content
hashes of other functions across each run, checks declared reads and writes,
recomputes cached facts claimed preserved, and checks per-run counter deltas.
A violation is an internal error (70). Verification-only work, including the
whole-program hash comparison, isn't part of ordinary optimization.

## Direct calls

`direct-calls` is one whole-program answer. The first request scans the
verified module. The statistics switch asks for it at the start of the phase;
`fold-not` itself does not. With no request there is no scan and no index to
maintain. Like any other whole-program fact it must appear in a requesting
pass's declared program reads.

`incoming` counts every call site, including repeated calls and self-calls.
`edge_target` enumerates each caller's distinct callees once, in order of
first appearance by block and instruction. For example, calls to 2, 1, 2, 3
add two to the count for 2 and one each to the counts for 1 and 3. The edge
list is 2, 1, 3. A stamp per scanned body avoids clearing a function-sized
set for each caller.

A body replacement must preserve its signature. The manager checks call
targets before publishing the replacement. If the census is live, this same
walk saves the new targets in order. A bad target leaves both the old body
and its contribution intact. At commit the manager subtracts the caller's
old sites and adds only the saved new sites, without another walk over the
instructions. It evicts readers of the previous answer before publishing the
updated result. A value-only patch costs no census work. Verification checks
incoming counts, ordered edges, saved site sequences and totals against a
fresh scan on every census hit and immediately after each update, even if
no pass asks for the result again.

For *F* functions, *N* instructions, *C* direct call sites and *E* distinct
caller-callee pairs, the first scan visits *F* bodies and *N* instructions
and stores *C* targets and *E* edges. The counters are `scans`, `bodies`,
`scanned`, `sites` and `edges`. Each full replacement checks the new body
once (`checked`). A live census update (`updates`) visits each old site once
(`subtracted`) and each staged new site once (`rescanned`, previously all new
instructions). Verification checks these bounds at each commit and allows
no index rebuild. The scaling gate replaces each generated body with a trap
and then restores it, querying after each commit without executing the
temporary code. It requires one build, 2*F* updates, *N* + *F* instructions
checked, *C* sites subtracted and *C* sites added. This replay has its own
doubling gate, separate from the compiler's counters.

## The first pass and its budget

`fold-not` runs once per function in phase 1. It asks for local size and the
returned boolean of direct boolean calls in that function. It replaces only
boolean `not` of a known literal or call result with `const`, at the same site
and value number. It never removes a call or any other producer. It preserves
instruction count and changes only values. After 4,096 replacements in one
function it leaves further candidates alone and records a cap hit.

Let *n* count instructions in the current function, including terminators.
Counting size visits at most *n* blocks. Resolving call answers and proposing
edits visit at most 2*n* instructions. There are at most 1 + *n* pass queries,
at most *n* returned-boolean computations and at most *n* leaf computations.
Each boolean computation inspects at most two instructions. There is at most
one commit and one cap hit. Setup allocates a fixed number of slots per
function. Each edge is charged to the computation that registered it. Total
ordinary work is linear in the module's instruction count.

Statistics go to stderr, one line per pass and phase. `tests/opt/check.py`
records counters and elapsed time for seven generated source shapes at three
doubling sizes. Only counters gate scaling: at most 2.25 per linear counter,
2.5 in total, and at most 5% difference between the two chain orders. The
same check compares fresh and cached FIR, interprets a witness and exercises
contract failures in a test copy. There is not yet a pinned optimized user
workload or a measured optimized-to-unoptimized build ratio.
