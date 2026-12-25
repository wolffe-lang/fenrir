#!/usr/bin/env python3
"""Black-box FIR contracts; no reference-compiler implementation is read."""
import argparse
import pathlib
import subprocess
import tempfile


def inst(op, ty=0, site=0, data=(), uses=()):
    return f"{op} {ty} {site} {len(data)}" + "".join(f" {x}" for x in data) + f" {len(uses)}" + "".join(f" {x}" for x in uses)


# FIR 1's fixed types; structs start at STRUCT.
UNIT, INT, BOOL, STR, LIST, I32, I64, U8, U64, UINT, STRUCT = range(11)


def function(result, params, blocks, slots=()):
    head = f"function {result} {len(params)}" + "".join(f" {x}" for x in params)
    return head + f" {len(slots)}" + "".join(f" {x}" for x in slots) + f" {len(blocks)}"


def module(body, *, blocks=None, result=1, params=(), structs=(), slots=(), shapes=None):
    if blocks is None:
        blocks = [(params, body)]
    lines = ["fir 1", "blobs 2", "blob 70726f6f662e6c75", "blob 68656c6c6f2c20776f6c66", "sites 1", "site 0 1 1", f"structs {len(structs)}"]
    records = [("struct", fields) for fields in structs]
    if shapes is not None:
        lines[0], lines[-1] = "fir 2", f"shapes {len(shapes)}"
        records = shapes
    for kind, fields in records:
        lines.append(f"{kind} {len(fields)}" + "".join(f" {x}" for x in fields))
    lines += ["functions 1", function(result, params, blocks, slots)]
    for ps, ins in blocks:
        lines += [f"block {len(ps)}" + "".join(f" {x}" for x in ps) + f" {len(ins)}", *ins]
    return "\n".join([*lines, "end", ""])


def cases():
    c = inst("const", 1, data=(0,))
    r = inst("return", uses=(0,))
    yield "roundtrip-int", module([c, r]), None
    yield "roundtrip-string", module([inst("string", 3, data=(1,)), inst("print", uses=(0,)), c, inst("return", uses=(2,))]), None
    yield "reject-opcode", module([inst("mystery"), c, inst("return", uses=(1,))]), "FIR_OPCODE"
    yield "reject-site", module([inst("const", 1, site=99, data=(0,)), r]), "FIR_SITE"
    yield "reject-type", module([inst("const", 99, data=(0,)), r]), "FIR_TYPE"
    yield "reject-operand-type", module([inst("const", 2, data=(1,)), inst("add", 1, uses=(0, 0)), inst("return", uses=(1,))]), "FIR_TYPE"
    yield "reject-forward-use", module([inst("add", 1, uses=(1, 1)), c, r]), "FIR_DOMINANCE"
    yield "reject-self-use", module([inst("add", 1, uses=(0, 0)), r]), "FIR_DOMINANCE"
    yield "reject-cross-block-use", module([], blocks=[([], [c, inst("jump", data=(1,))]), ([], [r])]), "FIR_DOMINANCE"
    yield "reject-after-trap", module([inst("trap", data=(1,)), r]), "FIR_TERMINATOR"
    yield "reject-missing-terminator", module([c]), "FIR_TERMINATOR"
    yield "reject-after-terminator", module([c, r, c]), "FIR_TERMINATOR"
    yield "reject-branch-target", module([inst("jump", data=(9,))]), "FIR_BRANCH"
    yield "reject-branch-arity", module([], blocks=[([], [inst("jump", data=(1,))]), ([1], [r])]), "FIR_BRANCH"
    yield "reject-call-target", module([inst("call", 1, data=(9,)), r]), "FIR_CALL"
    yield "reject-return-type", module([inst("const", 2, data=(1,)), r]), "FIR_TYPE"
    yield "reject-bool-range", module([inst("const", 2, data=(2,)), c, inst("return", uses=(1,))]), "FIR_LITERAL"
    yield "reject-trap-kind", module([inst("trap", data=(99,))]), "FIR_TRAP"
    yield "reject-trailing-tokens", module([c, r]) + "garbage\n", "FIR_SYNTAX"
    yield "reject-negative-count", module([c, r]).replace("blobs 2", "blobs -1"), "FIR_SYNTAX"
    yield "reject-invalid-utf8", module([c, r]).replace("blob 68656c6c6f2c20776f6c66", "blob ff"), "FIR_SYNTAX"
    yield "reject-empty-site", module([c, r]).replace("blob 70726f6f662e6c75", "blob -"), "FIR_SITE"
    yield "reject-zero-line", module([c, r]).replace("site 0 1 1", "site 0 0 1"), "FIR_SITE"
    yield "reject-recursive-type", module([c, r], structs=[(STRUCT,)]), "FIR_TYPE"
    yield "reject-unit-use", module([c, inst("print", uses=(0,)), inst("add", 1, uses=(1, 0)), inst("return", uses=(2,))]), "FIR_TYPE"
    yield "reject-negative-use", module([inst("add", 1, uses=(-1, -1)), r]), "FIR_DOMINANCE"
    yield "reject-branch-condition", module([c, inst("branch", data=(0, 0, 0), uses=(0,))]), "FIR_TYPE"
    yield "reject-call-arity", module([c, inst("call", 1, data=(0,), uses=(0,)), inst("return", uses=(1,))]), "FIR_CALL"
    yield "reject-call-result", module([inst("call", 2, data=(0,)), c, inst("return", uses=(1,))]), "FIR_TYPE"
    yield "reject-unknown-blob", module([inst("string", 3, data=(999,)), c, inst("return", uses=(1,))]), "FIR_LITERAL"
    yield "reject-unknown-field", module([c, inst("struct", STRUCT, uses=(0,)), inst("field", 1, data=(9,), uses=(1,)), inst("return", uses=(2,))], structs=[(1,)]), "FIR_TYPE"
    yield "reject-site-file", module([c, r]).replace("site 0 1 1", "site 999 1 1"), "FIR_SITE"
    shapes = [(1,)] + [(STRUCT + i - 1, STRUCT + i - 1) for i in range(1, 21)]
    huge = module([c, r], structs=shapes).replace("functions 1", "functions 2")
    params = " ".join([str(STRUCT + 20)] * 129)
    callee = f"function 0 129 {params} 0 1\nblock 129 {params} 1\n" + inst("return") + "\n"
    yield "reject-frame-displacement", huge.replace("end\n", callee + "end\n"), "FIR_LAYOUT"
    yield from grown()
    yield from regions()
    yield from hosts()


def regions():
    """FIR 7: the region operation (a handle is an i64 word) and a list's reserve."""
    def m(body, edition=7):
        return module(body, shapes=[]).replace("fir 2", f"fir {edition}", 1)
    new, cap, enter, leave, free, size, live = 1, 2, 3, 4, 5, 6, 7
    body = [inst("region", I64, data=(new,)), inst("const", INT, data=(100,)), inst("region", UNIT, data=(cap,), uses=(0, 1)),
            inst("region", I64, data=(enter,), uses=(0,)), inst("list", LIST), inst("const", INT, data=(16,)),
            inst("reserve", UNIT, uses=(4, 5)), inst("region", INT, data=(size,), uses=(0,)), inst("region", INT, data=(live,)),
            inst("region", UNIT, data=(leave,), uses=(3,)), inst("region", UNIT, data=(free,), uses=(0,)), inst("return", uses=(7,))]
    yield "roundtrip-region", m(body), None
    yield "reject-region-edition-6", m(body, 6), "FIR_OPCODE"
    h, c, r = inst("region", I64, data=(new,)), inst("const", INT, data=(0,)), inst("return", uses=(1,))
    yield "reject-region-operation", m([inst("region", UNIT, data=(9,)), c, r]), "FIR_OPCODE"
    yield "reject-region-data", m([inst("region", I64), c, r]), "FIR_ARITY"
    yield "reject-region-handle", m([c, inst("region", I64, data=(enter,), uses=(0,)), inst("return", uses=(0,))]), "FIR_TYPE"
    yield "reject-region-result", m([h, inst("region", I64, data=(size,), uses=(0,)), c, inst("return", uses=(2,))]), "FIR_TYPE"
    yield "reject-region-arity", m([h, inst("region", UNIT, data=(cap,), uses=(0,)), c, inst("return", uses=(2,))]), "FIR_ARITY"
    yield "reject-region-cap", m([h, inst("region", I64, data=(new,)), inst("region", UNIT, data=(cap,), uses=(0, 1)), c,
                                  inst("return", uses=(3,))]), "FIR_TYPE"
    yield "reject-reserve-list", m([inst("string", STR, data=(1,)), c, inst("reserve", UNIT, uses=(0, 1)), inst("return", uses=(1,))]), "FIR_TYPE"
    yield "reject-reserve-arity", m([inst("list", LIST), inst("reserve", UNIT, uses=(0,)), c, inst("return", uses=(2,))]), "FIR_ARITY"


def hosts():
    """FIR 9: `host`, a host builtin the interpreter reads through its own runtime: 1 env_args, 2 fs_read_text,
    3 fs_read_bytes, 4 fs_read_dir ([os.host.sigs]). A fallible builtin's result is its call's result enum: variant 0
    the one-field ok record, then one empty record per tag, in name order."""
    def m(body, shapes, edition=9):
        return module(body, shapes=shapes).replace("fir 2", f"fir {edition}", 1)
    ok, empty = STRUCT, STRUCT + 1
    text = [("struct", (STR,)), ("struct", ()), ("enum", (ok, empty, empty, empty, empty))]
    path, c = inst("string", STR, data=(1,)), inst("const", INT, data=(0,))
    read = [path, inst("host", STRUCT + 2, data=(2,), uses=(0,)), c, inst("return", uses=(2,))]
    yield "roundtrip-host-text", m(read, text), None
    yield "roundtrip-host-args", m([inst("host", STRUCT, data=(1,)), c, inst("return", uses=(1,))], [("list", (STR,))]), None
    names = STRUCT
    dir_shapes = [("list", (STR,)), ("struct", (names,)), ("struct", ()), ("enum", (STRUCT + 1, STRUCT + 2, STRUCT + 2, STRUCT + 2, STRUCT + 2))]
    yield "roundtrip-host-dir", m([path, inst("host", STRUCT + 3, data=(4,), uses=(0,)), c, inst("return", uses=(2,))], dir_shapes), None
    byte_shapes = [("bytes", (1,)), ("struct", (STRUCT,)), ("struct", ()), ("enum", (STRUCT + 1, STRUCT + 2, STRUCT + 2, STRUCT + 2))]
    yield "roundtrip-host-bytes", m([path, inst("host", STRUCT + 3, data=(3,), uses=(0,)), c, inst("return", uses=(2,))], byte_shapes), None
    yield "reject-host-edition-8", m(read, text, 8), "FIR_OPCODE host needs edition 9"
    yield "reject-host-builtin", m([path, inst("host", STRUCT + 2, data=(5,), uses=(0,)), c, inst("return", uses=(2,))], text), "FIR_OPCODE"
    yield "reject-host-data", m([path, inst("host", STRUCT + 2, uses=(0,)), c, inst("return", uses=(2,))], text), "FIR_ARITY"
    yield "reject-host-arity", m([inst("host", STRUCT + 2, data=(2,)), c, inst("return", uses=(1,))], text), "FIR_ARITY"
    yield "reject-host-operand", m([c, inst("host", STRUCT + 2, data=(2,), uses=(0,)), inst("return", uses=(0,))], text), "FIR_TYPE"
    yield "reject-host-result", m([path, inst("host", STR, data=(2,), uses=(0,)), c, inst("return", uses=(2,))], text), "FIR_TYPE"
    short = [("struct", (STR,)), ("struct", ()), ("enum", (ok, empty, empty, empty))]
    yield "reject-host-variants", m(read, short), "FIR_TYPE"
    # FIR 10: the host builtins past the four reads, 5 env_get to 17 os_wait_status. 9 `fs_close` answers nothing, 16
    # `os_spawn_fds` takes a str, a list of str and a list of int.
    n = inst("const", INT, data=(3,))
    shut = [("struct", ()), ("struct", ()), ("enum", (ok, empty))]
    close = [n, inst("host", STRUCT + 2, data=(9,), uses=(0,)), c, inst("return", uses=(2,))]
    yield "roundtrip-host-close", m(close, shut, 10), None
    yield "reject-host-edition-9", m(close, shut), "FIR_OPCODE host builtin 9 needs edition 10"
    yield "reject-host-18", m([n, inst("host", STRUCT + 2, data=(18,), uses=(0,)), c, inst("return", uses=(2,))], shut, 10), "FIR_OPCODE"
    yield "reject-host-close-answer", m(close, [("struct", (INT,)), ("struct", ()), ("enum", (ok, empty))], 10), "FIR_TYPE"
    yield "reject-host-close-operand", m([path, *close[1:]], shut, 10), "FIR_TYPE"
    child = [("list", (STR,)), ("struct", (INT,)), ("struct", ()), ("enum", (STRUCT + 1,) + (STRUCT + 2,) * 5)]
    spawn = [path, inst("list", STRUCT), inst("list", LIST), inst("host", STRUCT + 3, data=(16,), uses=(0, 1, 2)), c, inst("return", uses=(4,))]
    yield "roundtrip-host-spawn", m(spawn, child, 10), None
    yield "reject-host-spawn-map", m([path, inst("list", STRUCT), inst("list", STRUCT), *spawn[3:]], child, 10), "FIR_TYPE"


def grown():
    """FIR 1: sized integers, slots, rendering and the assert trap."""
    c = inst("const", 1, data=(0,))
    r = inst("return", uses=(0,))
    kinds = [(INT, -9223372036854775808, 9223372036854775807), (I32, -2147483648, 2147483647),
             (I64, -9223372036854775808, 9223372036854775807), (U8, 0, 255), (U64, 0, -1), (UINT, 0, -1)]
    body = [c]
    for ty, low, high in kinds:
        a = len(body)
        body += [inst("const", ty, data=(low,)), inst("const", ty, data=(high,))]
        for op in ("add", "sub", "mul", "div", "rem"):
            body.append(inst(op, ty, uses=(a, a + 1)))
        body += [inst("eq", BOOL, uses=(a, a + 1)), inst("lt", BOOL, uses=(a, a + 1)), inst("not", ty, uses=(a,))]
    body.append(r)
    yield "roundtrip-sized-integers", module(body), None
    yield "roundtrip-slots", module([c, inst("store", data=(0, 1, 0), uses=(0,)), inst("load", INT, data=(0, 1, 0)), inst("load", STRUCT + 1, data=(0,)), inst("store", data=(1,), uses=(3,)), inst("return", uses=(2,))], structs=[(INT, STR), (BOOL, STRUCT, U8)], slots=(STRUCT + 1, STRUCT + 1)), None
    yield "roundtrip-format", module([c, inst("const", U64, data=(-1,)), inst("const", BOOL, data=(1,)), inst("string", STR, data=(1,)), inst("format", STR, uses=(0, 1, 2, 3)), inst("print", uses=(4,)), inst("return", uses=(0,))]), None
    yield "roundtrip-assert", module([inst("string", STR, data=(1,)), inst("trap", data=(4,), uses=(0,))]), None
    yield "roundtrip-assert-bare", module([inst("trap", data=(4,))]), None
    yield "roundtrip-empty-struct", module([inst("struct", STRUCT), inst("struct", STRUCT + 1, uses=(0,)), c, inst("return", uses=(2,))], structs=[(), (STRUCT,)]), None
    yield "roundtrip-str-eq-lt", module([inst("string", STR, data=(1,)), inst("eq", BOOL, uses=(0, 0)), inst("lt", BOOL, uses=(0, 0)), inst("eq", BOOL, uses=(1, 2)), c, inst("return", uses=(4,))]), None
    yield "reject-fir-0", module([c, r]).replace("fir 1", "fir 0"), "FIR_SYNTAX"
    yield "reject-u8-literal", module([inst("const", U8, data=(256,)), c, inst("return", uses=(1,))]), "FIR_LITERAL"
    yield "reject-u8-negative-literal", module([inst("const", U8, data=(-1,)), c, inst("return", uses=(1,))]), "FIR_LITERAL"
    yield "reject-i32-literal", module([inst("const", I32, data=(2147483648,)), c, inst("return", uses=(1,))]), "FIR_LITERAL"
    yield "reject-mixed-kinds", module([inst("const", I32, data=(1,)), c, inst("add", I32, uses=(0, 1)), inst("return", uses=(1,))]), "FIR_TYPE"
    yield "reject-arith-result", module([inst("const", U64, data=(1,)), inst("add", UINT, uses=(0, 0)), c, inst("return", uses=(2,))]), "FIR_TYPE"
    yield "reject-lt-bool", module([inst("const", BOOL, data=(1,)), inst("lt", BOOL, uses=(0, 0)), c, inst("return", uses=(2,))]), "FIR_TYPE"
    yield "reject-eq-mixed", module([inst("string", STR, data=(1,)), c, inst("eq", BOOL, uses=(0, 1)), inst("return", uses=(1,))]), "FIR_TYPE"
    yield "reject-not-str", module([inst("string", STR, data=(1,)), inst("not", STR, uses=(0,)), c, inst("return", uses=(2,))]), "FIR_TYPE"
    yield "reject-not-result", module([inst("const", U8, data=(1,)), inst("not", INT, uses=(0,)), inst("return", uses=(1,))]), "FIR_TYPE"
    yield "reject-format-empty", module([inst("format", STR), c, inst("return", uses=(1,))]), "FIR_ARITY"
    yield "reject-format-struct", module([c, inst("struct", STRUCT, uses=(0,)), inst("format", STR, uses=(1,)), inst("return", uses=(0,))], structs=[(INT,)]), "FIR_TYPE"
    yield "reject-unknown-slot", module([inst("load", INT, data=(1,)), inst("return", uses=(0,))], slots=(INT,)), "FIR_SLOT"
    yield "reject-slot-path", module([inst("load", INT, data=(0, 0)), inst("return", uses=(0,))], slots=(INT,)), "FIR_TYPE"
    yield "reject-slot-field", module([inst("load", INT, data=(0, 2)), inst("return", uses=(0,))], structs=[(INT, BOOL)], slots=(STRUCT,)), "FIR_TYPE"
    yield "reject-load-result", module([inst("load", BOOL, data=(0,)), c, inst("return", uses=(1,))], slots=(INT,)), "FIR_TYPE"
    yield "reject-store-type", module([inst("const", BOOL, data=(1,)), inst("store", data=(0,), uses=(0,)), c, inst("return", uses=(2,))], slots=(INT,)), "FIR_TYPE"
    yield "reject-store-arity", module([c, inst("store", data=(0,)), inst("return", uses=(0,))], slots=(INT,)), "FIR_ARITY"
    yield "reject-unit-slot", module([c, r], slots=(UNIT,)), "FIR_TYPE"
    yield "reject-trap-message-kind", module([inst("string", STR, data=(1,)), inst("trap", data=(1,), uses=(0,))]), "FIR_TRAP"
    yield "reject-assert-message-type", module([c, inst("trap", data=(4,), uses=(0,))]), "FIR_TYPE"
    yield "reject-trap-kind-5", module([inst("trap", data=(5,))]), "FIR_TRAP"
    yield "reject-assert-kind-9", module([inst("string", STR, data=(1,)), inst("trap", data=(9,), uses=(0,))]), "FIR_TRAP"
    yield "reject-list-field", module([c, r], structs=[(LIST,)]), "FIR_TYPE"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("compiler", type=pathlib.Path)
    ap.add_argument("--scratch", type=pathlib.Path, required=True)
    ap.add_argument("--keep-going", action="store_true", help="name every failing row, then fail")
    a = ap.parse_args()
    failed = []
    a.scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fir-", dir=a.scratch) as root:
        root = pathlib.Path(root)
        for name, text, error in cases():
            src, out = root / f"{name}.fir", root / f"{name}.out"
            src.write_text(text)
            out.write_text("sentinel")
            p = subprocess.run([str(a.compiler.resolve()), "fir", str(src), "-o", str(out)], capture_output=True, text=True)
            try:
                if error:
                    assert p.returncode == 2 and error in p.stderr, (name, p.returncode, p.stdout, p.stderr)
                    assert out.read_text() == "sentinel", (name, "replaced output on refusal")
                else:
                    assert p.returncode == 0, (name, p.returncode, p.stderr)
                    second = root / "again.fir"
                    q = subprocess.run([str(a.compiler.resolve()), "fir", str(out), "-o", str(second)], capture_output=True, text=True)
                    assert q.returncode == 0 and out.read_bytes() == second.read_bytes(), (name, q.stderr)
            except AssertionError:
                print(f"FAIL {name} expected {error or 'round trip'} status={p.returncode}", flush=True)
                if not a.keep_going:
                    raise
                failed.append(name)
                continue
            print(f"PASS {name}", flush=True)
    if failed:
        raise SystemExit(f"{len(failed)} FIR rows failed")


if __name__ == "__main__":
    main()
