"""The F1 core census: classify every corpus file from its AST dump, then hold
fenrir's typed verdict against the class and the recorded oracle.

The classifier here is independent of the checker: it reads `--emit=ast` text
and applies docs/TYPED.md's core extent with its own scoping. Classes, in order:
syntax-refused, out-of-core (module members and multi-file modules count here),
oracle-refused (core constructs only; the oracle rejects or refuses), core."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

TOKEN = re.compile(r'^token (\d+) (\S+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) "(.*)"$')
NODE = re.compile(r'^node (\d+) (\S+) (\d+) (-?\d+) (-?\d+) (-?\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$')
ESCAPES = {'\\': '\\', '"': '"', 'n': '\n', 'r': '\r', 't': '\t', '0': '\0'}
CORE_TYPES = {'int', 'bool', 'str', 'i32', 'i64', 'u8', 'u64', 'uint'}
CORE_FUNCTIONS = {'print', 'assert'}
EXPR_OUT = {'Tuple': 'tuple', 'List': 'list literal', 'FromEnd': 'from-end index', 'Cast': 'cast `as`',
            'Range': 'range', 'Default': '`else` default', 'Handler': '`else` handler', 'Index': 'index',
            'Receiver': 'moded receiver', 'Propagate': '`?` propagation', 'Match': '`match`',
            'Select': '`select`', 'Closure': 'closure', 'Region': 'region', 'RegionValue': 'region value',
            'InRegion': 'in-region block', 'Scope': '`scope`', 'Spawn': '`spawn`', 'When': '`when`',
            'Unsafe': '`unsafe`', 'InlineC': 'inline C', 'Asm': '`asm`', 'Borrow': 'borrow'}
ITEM_OUT = {'Enum': '`enum`', 'Trait': '`trait`', 'Impl': '`impl`', 'TypeAlias': 'type alias',
            'ErrorAlias': 'error alias', 'Use': '`use`', 'ImportC': '`import c`', 'Constant': '`const`',
            'ExternBinding': 'extern binding', 'Bindings': 'module binding'}
BINARY = {'+', '-', '*', '/', '%', '==', '!=', '<', '<=', '>', '>=', '&&', '||'}
ASSIGN = {'=', '+=', '-=', '*=', '/=', '%='}


def unescape(s):
    return re.sub(r'\\(.)', lambda m: ESCAPES[m.group(1)], s)


class Tree:
    def __init__(self, text):
        lines = text.splitlines()
        self.root = int(re.match(r'^ast/1 ".*" root=(\d+)$', lines[0]).group(1))
        self.tokens, self.nodes = [], []
        for line in lines[1:]:
            if line.startswith('token '):
                t = TOKEN.match(line)
                self.tokens.append((t.group(2), unescape(t.group(9))))
            else:
                n = NODE.match(line)
                self.nodes.append((n.group(2), int(n.group(3)), int(n.group(4)), int(n.group(6)),
                                   int(n.group(9)), int(n.group(10))))

    def kind(self, n): return self.nodes[n][0]
    def tok(self, n): return self.tokens[self.nodes[n][1]][0]
    def spell(self, n): return self.tokens[self.nodes[n][1]][1]
    def where(self, n): return [self.nodes[n][4], self.nodes[n][5]]

    def children(self, n):
        out, c = [], self.nodes[n][2]
        while c >= 0:
            out.append(c)
            c = self.nodes[c][3]
        return out


def merged(trees):
    """One tree of a module's files as fenrir parses them (fenrir#44): the files in the order given (name order),
    each file's items in turn under the first file's root. Lines and columns stay each file's own."""
    out = Tree.__new__(Tree)
    out.tokens, out.nodes, roots = [], [], []
    for t in trees:
        to, no = len(out.tokens), len(out.nodes)
        out.tokens += t.tokens
        out.nodes += [(kind, tok + to, first + no if first >= 0 else -1, nxt + no if nxt >= 0 else -1, line, col)
                      for kind, tok, first, nxt, line, col in t.nodes]
        roots.append(t.root + no)
    out.root = roots[0]
    items = [c for r in roots for c in out.children(r)]
    kind, tok, _, nxt, line, col = out.nodes[out.root]
    out.nodes[out.root] = (kind, tok, items[0] if items else -1, nxt, line, col)
    for i, c in enumerate(items):
        k, t2, first, _, ln, cl = out.nodes[c]
        out.nodes[c] = (k, t2, first, items[i + 1] if i + 1 < len(items) else -1, ln, cl)
    return out


def module_tree(root_files, ast_of, module_files):
    """fenrir's module loading for one entry (fenrir#44), as one tree.

    The entry's module (`root_files`, in name order) comes first; then each module a `use` names, depth first in the
    order the `use` items appear, each module's files in name order. `ast_of(file)` answers a file's Tree, or None
    when it does not parse (fenrir reports that file's error; it adds nothing here). `module_files(dir)` answers a
    directory's module files in name order, or [] when it names no module. Paths are relative to the entry's
    directory and '/'-joined; the root module's directory is ''.

    The tree carries `imports`, {binding: {item: (kind, visibility)}} with visibility 0 private, 1 `pub`, 2
    `pub(pkg)`, and `use_labels`, {node: label} for the `use` items fenrir refuses by name: `use std…`, `use a.{…}`
    and a `use` of a module's item. A cycle, or a `use` of a directory that is no module, is fenrir's refusal by
    code and is neither loaded nor labelled. Answers (tree, files in load order)."""
    order, items, bindings, labels = [], {}, {}, []

    def module_items(trees):
        found = {}
        for tr in trees:
            for item in tr.children(tr.root):
                seen = 0
                for c in tr.children(item):
                    k = tr.kind(c)
                    if k == 'Visibility':
                        seen = 2 if tr.children(c) else 1
                    elif k in ('Function', 'Struct', 'Enum', 'TypeAlias', 'Constant', 'ErrorAlias'):
                        name = next((n for n in tr.children(c) if tr.kind(n) == 'Name'), None)
                        variants = any(tr.kind(n) == 'Variants' for n in tr.children(c))
                        kind = {'Function': 'function', 'Struct': 'struct', 'Constant': 'static',
                                'ErrorAlias': 'error'}.get(k, 'enum' if variants else '')
                        if name is not None and kind:
                            found[tr.spell(name)] = (kind, seen)
                    elif k == 'Bindings':
                        # A module binding (`let`, `var`) is a static too ([mem.static]).
                        for binder in tr.children(c):
                            if tr.kind(binder) != 'Binder':
                                continue
                            pattern = tr.children(binder)[0]
                            if tr.kind(pattern) == 'NamePattern':
                                for name in tr.children(tr.children(pattern)[0]):
                                    found[tr.spell(name)] = ('static', seen)
        return found

    def uses(tr):
        for item in tr.children(tr.root):
            for c in tr.children(item):
                if tr.kind(c) != 'Use':
                    continue
                path, *rest = tr.children(c)
                names = tr.children(path)
                listed = bool(rest) and tr.tokens[tr.nodes[names[-1]][1] + 1][0] == '.'
                alias = tr.spell(rest[0]) if rest and not listed else None
                yield c, [tr.spell(n) for n in names], alias, listed

    def load(directory, files):
        trees = []
        for f in files:
            tr = ast_of(f)
            if tr is not None:
                order.append((f, tr))
                trees.append(tr)
        items[directory] = module_items(trees)
        return trees

    def visit(trees, stack):
        for tr in trees:
            for node, segments, alias, listed in uses(tr):
                if segments[0] == 'std':
                    labels.append((tr, node, 'other:`use std`'))
                    continue
                if listed:
                    labels.append((tr, node, 'other:`use` of items'))
                    continue
                target = '/'.join(segments)
                files = module_files(target)
                if not files:
                    if len(segments) > 1 and module_files('/'.join(segments[:-1])):
                        labels.append((tr, node, 'other:`use` of an item'))
                    continue
                bindings[alias or segments[-1]] = target
                if target in stack or target in items:
                    continue
                visit(load(target, files), stack + [target])

    visit(load('', list(root_files)), [''])
    tree = merged([tr for _, tr in order])
    offsets, at = {}, 0
    for _, tr in order:
        offsets[id(tr)] = at
        at += len(tr.nodes)
    tree.imports = {binding: items.get(directory, {}) for binding, directory in bindings.items()}
    tree.use_labels = {offsets[id(tr)] + node: label for tr, node, label in labels if id(tr) in offsets}
    return tree, [f for f, _ in order]


class Out(Exception):
    def __init__(self, what, node):
        super().__init__(what)
        self.what, self.node = what, node


class Classify:
    """First construct outside the F1 core, in source order, or None."""

    def __init__(self, tree, prelude):
        t = self.t = tree
        self.prelude = prelude
        self.fns, self.fallible, self.structs, self.fields = set(), set(), {}, set()
        for item in t.children(t.root):
            for d in t.children(item):
                if t.kind(d) == 'Function':
                    name = t.spell(next(c for c in t.children(d) if t.kind(c) == 'Name'))
                    self.fns.add(name)
                    for c in t.children(d):
                        if t.kind(c) == 'ReturnType':
                            ty = t.children(c)[0]
                            if t.kind(ty) == 'PrefixType' and t.spell(ty) == '!':
                                self.fallible.add(name)
                elif t.kind(d) == 'Struct':
                    cs = t.children(d)
                    fields = []
                    for c in cs:
                        if t.kind(c) == 'Fields':
                            for f in t.children(c):
                                fname = next(g for g in t.children(f) if t.kind(g) == 'Name')
                                ftype = [g for g in t.children(f) if t.kind(g) not in ('Name', 'Visibility', 'Attribute')]
                                fields.append((t.spell(fname), fname, ftype[0] if ftype else -1))
                                self.fields.add(t.spell(fname))
                    self.structs[t.spell(cs[0])] = (d, fields)
        self.scopes = []
        self.loops = 0
        self.tail = -1
        self.in_fallible = False
        self.resolving = False

    def run(self):
        # The checker's order: every syntactic judgment first, then the ones
        # that need names (resolution) and the struct graph.
        try:
            self.unit()
            self.resolving = True
            self.recursion()
            self.unit()
        except Out as o:
            return o.what, self.t.where(o.node)
        return None, None

    def recursion(self):
        t = self.t
        for name, (d, fields) in self.structs.items():
            seen = set()
            for fname, node, _ in fields:
                if fname in seen:
                    raise Out('a repeated field name', node)
                seen.add(fname)
        state = {}

        def visit(name):
            state[name] = 1
            for _, _, ty in self.structs[name][1]:
                if ty >= 0 and t.kind(ty) == 'NamedType':
                    target = t.spell(t.children(t.children(ty)[0])[0])
                    if target in self.structs:
                        if state.get(target) == 1:
                            raise Out('a recursive struct', self.structs[target][0])
                        if target not in state:
                            visit(target)
            state[name] = 2
        for name in self.structs:
            if name not in state:
                visit(name)

    def local(self, name):
        return any(name in scope for scope in self.scopes)

    def unit(self):
        t = self.t
        for c in t.children(t.root):
            if t.kind(c) == 'InnerAttribute':
                raise Out('attribute', c)
            for d in t.children(c):
                self.item(d)

    def item(self, d):
        t = self.t
        k = t.kind(d)
        if k == 'Attribute':
            raise Out('attribute', d)
        if k == 'Visibility':
            return
        if k in ITEM_OUT:
            raise Out(ITEM_OUT[k], d)
        if k == 'Function':
            self.function(d)
        elif k == 'Struct':
            self.struct(d)
        else:
            raise Out('item `%s`' % k, d)

    def function(self, n):
        t = self.t
        body = None
        params = set()
        self.in_fallible = False
        for c in t.children(n):
            k = t.kind(c)
            if k == 'Qualifier':
                raise Out('`%s` fn' % t.spell(c), c)
            if k == 'Generics':
                raise Out('generics', c)
            if k == 'Parameters':
                for p in t.children(c):
                    if t.kind(p) == 'Variadic':
                        raise Out('variadic', p)
                    for q in t.children(p):
                        kq = t.kind(q)
                        if kq == 'Mode':
                            raise Out('parameter mode `%s`' % t.spell(q), q)
                        if kq == 'ViewSet':
                            raise Out('view set', q)
                        if kq == 'Name':
                            if t.spell(q) == 'self':
                                raise Out('`self` receiver', q)
                            params.add(t.spell(q))
                        else:
                            self.type(q)
            elif k == 'ReturnType':
                ty = t.children(c)[0]
                if t.kind(ty) == 'PrefixType' and t.spell(ty) == '!':
                    self.in_fallible = True
                    self.type(t.children(ty)[0])
                else:
                    self.type(ty)
            elif k == 'Block':
                body = c
        if body is None:
            raise Out('bodyless fn', n)
        stmts = t.children(body)
        self.tail = -1
        if stmts and t.kind(stmts[-1]) == 'Tail':
            e = [x for x in t.children(stmts[-1]) if t.kind(x) != 'Attribute']
            self.tail = e[0] if e else -1
        self.scopes = [params]
        self.block(body)
        self.scopes = []

    def struct(self, n):
        t = self.t
        for c in t.children(n):
            if t.kind(c) == 'Generics':
                raise Out('generics', c)
            if t.kind(c) == 'Fields':
                for f in t.children(c):
                    for g in t.children(f):
                        kg = t.kind(g)
                        if kg == 'Attribute':
                            raise Out('attribute', g)
                        if kg not in ('Visibility', 'Name'):
                            self.type(g)

    def type(self, n):
        t = self.t
        k = t.kind(n)
        if k == 'NamedType':
            cs = t.children(n)
            if len(cs) > 1:
                raise Out('generic type `%s`' % t.spell(t.children(cs[0])[0]), n)
            names = t.children(cs[0])
            if len(names) != 1:
                raise Out('qualified type', n)
            name = t.spell(names[0])
            if self.resolving and name not in self.structs and name not in self.fns and name in self.prelude and name not in CORE_TYPES:
                raise Out('type `%s`' % name, names[0])
            return
        if k == 'TupleType':
            if t.children(n):
                raise Out('tuple type', n)
            return
        if k in ('PrefixType', 'BuiltinType'):
            raise Out('`%s` type' % t.spell(n), n)
        raise Out({'ErrorType': 'error row type', 'FunctionType': 'fn type'}.get(k, 'type `%s`' % k), n)

    def block(self, n):
        t = self.t
        self.scopes.append(set())
        for st in t.children(n):
            for d in t.children(st):
                k = t.kind(d)
                if k == 'Attribute':
                    raise Out('attribute', d)
                if t.kind(st) == 'Tail':
                    self.expr(d)
                elif k == 'Item':
                    decls = [x for x in t.children(d) if t.kind(x) != 'Visibility']
                    for x in decls:
                        if t.kind(x) == 'Attribute':
                            raise Out('attribute', x)
                        if t.kind(x) != 'Bindings':
                            raise Out('nested item', x)
                        self.bindings(x)
                elif k == 'Assignment':
                    self.assignment(d)
                elif k == 'Defer':
                    raise Out('`%s`' % t.spell(d), d)
                elif k == 'Assume':
                    raise Out('`assume`', d)
                else:
                    self.expr(d)
        self.scopes.pop()

    def bindings(self, n):
        t = self.t
        cs = t.children(n)
        if t.spell(cs[0]) == 'const':
            raise Out('`const`', cs[0])
        for b in cs[1:]:
            parts = t.children(b)
            pat = parts[0]
            kp = t.kind(pat)
            if kp == 'NamePattern':
                if len(t.children(t.children(pat)[0])) != 1:
                    raise Out('qualified pattern', pat)
            elif kp != 'WildcardPattern':
                raise Out('pattern `%s`' % kp, pat)
            for q in parts[1:-1]:
                self.type(q)
            self.expr(parts[-1])
            if kp == 'NamePattern':
                self.scopes[-1].add(t.spell(t.children(t.children(pat)[0])[0]))

    def assignment(self, n):
        t = self.t
        cs = t.children(n)
        self.expr(cs[0])
        if t.kind(cs[0]) not in ('Name', 'Member'):
            raise Out('assignment place', cs[0])
        if t.spell(cs[1]) not in ASSIGN:
            raise Out('assignment `%s`' % t.spell(cs[1]), cs[1])
        for c in cs[2:]:
            if t.kind(c) == 'Mode':
                raise Out('moded store', c)
            self.expr(c)

    def name(self, n, call):
        t = self.t
        name = t.spell(n)
        if not self.resolving:
            return
        if self.local(name):
            return
        if name in self.fns or name in self.structs:
            if name in self.structs:
                raise Out('a type used as a value', n)
            if not call:
                raise Out('a function used as a value', n)
            return
        if name in self.prelude:
            if name in CORE_TYPES:
                raise Out('a type used as a value', n)
            if name not in CORE_FUNCTIONS:
                raise Out('prelude `%s`' % name, n)
            if not call:
                raise Out('a function used as a value', n)
            return
        if self.in_fallible and (n == self.tail or getattr(self, 'returning', -1) == n):
            raise Out('error tag `%s`' % name, n)

    def expr(self, n):
        t = self.t
        k = t.kind(n)
        if k in EXPR_OUT:
            raise Out(EXPR_OUT[k], n)
        if k == 'Name':
            self.name(n, False)
            return
        if k == 'Literal':
            if t.tok(n) not in ('int', 'true', 'false', 'raw'):
                raise Out('%s literal' % t.tok(n), n)
            return
        if k == 'String':
            multi = t.tok(n) == 'multi-open'
            for c in t.children(n):
                if t.kind(c) == 'Interpolation':
                    if multi:
                        raise Out('interpolation in a multiline string', c)
                    parts = t.children(c)
                    if len(parts) > 1:
                        raise Out('format spec', parts[1])
                    self.expr(parts[0])
            return
        if k == 'Group':
            self.expr(t.children(n)[0])
            return
        if k == 'Prefix':
            cs = t.children(n)
            op = t.spell(cs[0])
            if op not in ('-', '!') or t.kind(cs[1]) == 'Mode':
                raise Out('prefix `%s`' % op, n)
            self.expr(cs[1])
            return
        if k == 'Binary':
            a, op, b = t.children(n)
            self.expr(a)
            if t.spell(op) not in BINARY:
                raise Out('operator `%s`' % t.spell(op), op)
            self.expr(b)
            return
        if k == 'Call':
            recv, args = t.children(n)
            kr = t.kind(recv)
            if kr == 'Member':
                raise Out('method call', n)
            if kr == 'Index':
                raise Out('generic application', n)
            if kr != 'Name':
                raise Out('call of a computed value', n)
            self.name(recv, True)
            for a in t.children(args):
                v = t.children(a)[0]
                if t.kind(v) == 'Mode':
                    raise Out('argument mode `%s`' % t.spell(v), v)
                self.expr(v)
            if self.resolving and not self.local(t.spell(recv)) and t.spell(recv) in self.fallible:
                raise Out('a call of a fallible function', n)
            return
        if k == 'StructLiteral':
            cs = t.children(n)
            if t.kind(cs[0]) != 'Name':
                raise Out('qualified struct literal', cs[0])
            for f in cs[1:]:
                parts = t.children(f)
                if len(parts) > 1:
                    self.expr(parts[1])
                else:
                    self.name(parts[0], False)
            return
        if k == 'Member':
            recv, member = t.children(n)
            self.expr(recv)
            if t.tok(member) == 'int':
                raise Out('tuple index', member)
            if self.resolving and t.spell(member) not in self.fields:
                raise Out('member `%s`' % t.spell(member), member)
            return
        if k == 'If':
            for c in t.children(n):
                self.block(c) if t.kind(c) == 'Block' else self.expr(c)
            return
        if k == 'Block':
            self.block(n)
            return
        if k == 'Loop':
            cs = t.children(n)
            if t.spell(cs[0]) != 'while':
                raise Out('`%s` loop' % t.spell(cs[0]), n)
            self.expr(cs[1])
            self.loops += 1
            self.block(cs[2])
            self.loops -= 1
            return
        if k == 'Jump':
            cs = t.children(n)
            word = t.spell(cs[0])
            if word != 'return':
                if len(cs) > 1:
                    raise Out('`%s` value' % word, n)
                if self.loops == 0 and self.resolving:
                    raise Out('`%s` outside a loop' % word, n)
                return
            if len(cs) > 1:
                self.returning = cs[1]
                self.expr(cs[1])
                self.returning = -1
            return
        raise Out('expression `%s`' % k, n)


def run(binary, mode, path, timeout=30, where=None):
    r = subprocess.run([str(binary), '--emit=' + mode, str(path)], capture_output=True, timeout=timeout)
    text = r.stderr.decode(errors='replace')
    code = re.search(r':(\d+):(\d+): error\[([A-Z0-9]+)\]', text)
    named = re.search(r'not yet in fenrir: (.*) \(bytes \d+\.\.\d+\)$', text, re.M)
    found = [code.group(3), int(code.group(1)), int(code.group(2))] if code else None
    if found and named:
        found.append(named.group(1))
    if where is not None:
        named_file = error_file(text, path)
        if named_file is not None:
            where.append(named_file)
    return r.returncode, r.stdout, found


def error_file(text, path):
    """The file fenrir's first error names, relative to the entry's directory, when it is not the entry: a member of
    the entry's module or a file of an imported one (fenrir#44), spelled as the oracle's record spells it."""
    import os
    site = re.search(r'^(\S+):\d+:\d+: error\[', text, re.M)
    if not site:
        return None
    named = os.path.relpath(site.group(1), os.path.dirname(str(path)) or '.')
    return None if named == Path(path).name else Path(named).as_posix()


def position(data, offset):
    prefix = data[:offset].decode(errors='replace')
    return [prefix.count('\n') + 1, len(prefix) - (prefix.rfind('\n') + 1) + 1]


def oracle_site(row, source, where=None):
    """The line:column of the recorded native rejection's first error, or None.

    A module's diagnostics name a file by its index in the record's `files` (the entry first, fenrir#44): the error
    is placed in that file, which is appended to `where` when it is not the entry."""
    record = ((row.get('native_run') or {}).get('classification_observation') or {}).get('record') or {}
    errors = [d for d in record.get('diagnostics', []) if d.get('severity') == 'error']
    if not errors:
        return None
    first = min(errors, key=lambda d: (d.get('file', 0), d['span'][0]))
    index, files = first.get('file', 0), record.get('files') or []
    if index and index < len(files):
        if where is not None:
            where.append(files[index])
        return position((Path(source).parent / files[index]).read_bytes(), first['span'][0])
    return position(Path(source).read_bytes(), first['span'][0])


def oracle_verdict(row):
    """The recorded native wolf answer: accepted, or refused with a code or none."""
    native = row.get('native_run') or {}
    verdict = native.get('verdict', row['wolf']['verdict'])
    if verdict.startswith('fail('):
        return 'refused', verdict[5:-1]
    if verdict == 'unsupported':
        declared = (row.get('declared_phase') or {}).get('wolf', {}).get('verdict')
        if (row.get('expected') or '').startswith('pass') and declared == 'pass':
            return 'accepted', None
        return 'refused', None
    if verdict in ('tool-error', 'timeout', 'crash'):
        return 'refused', None
    return 'accepted', None


def scope_blocker(tree, names):
    """First missing typing construct in the live core, by source position.

    Historical feature inventories and frozen forecasts are separate. Map
    interpolation is a named lowering refusal, not a typing-scope barrier;
    only measured differential execution can award a `same` verdict.
    """
    from needslib import LiveNeeds
    labels = LiveNeeds(tree, names).run()
    outside = sorted((at, label) for label, at in labels.items() if label != 'render:map')
    if outside:
        return outside[0][1].split(':', 1)[1], outside[0][0]
    return None, None


def blockers(tree, names):
    """Every live blocker of one file, each once, as [label, line, column] in source order.

    The first is `scope_blocker`'s construct (its label's family prefix kept);
    the rest are what a feature tranche must also bring into scope before the
    row can run. Four labels are refined by needslib.BlockerNeeds.
    """
    from needslib import BlockerNeeds
    labels = BlockerNeeds(tree, names).run()
    return sorted(([label] + list(at) for label, at in labels.items() if label != 'render:map'),
                  key=lambda b: (b[1], b[2], b[0]))


def census(binary, corpus, oracle, prelude):
    names = {e['name'] for e in json.loads(Path(prelude).read_text())['names']}
    recorded = {row['file']: row for row in json.loads(Path(oracle).read_text())['rows']}
    rows = []
    sources = sorted(Path(corpus).rglob('*.lu'))
    members = {}
    from differlib import corpus_rows
    from predictlib import Implemented
    listed = corpus_rows(Path(corpus))
    for entry in listed:
        if entry['member']:
            members.setdefault(str(Path(entry['file']).parent), []).append(entry['file'])
    for entry, source in zip(listed, sources):
        assert entry['file'] == source.relative_to(Path(corpus).parent).as_posix(), 'enumeration order'
        o = recorded[entry['file']]
        assert o['sha256'] == hashlib.sha256(source.read_bytes()).hexdigest(), 'oracle table is stale'
        ast_status, ast_out, ast_code = run(binary, 'ast', source)
        code_file = []
        typed_status, _, typed_code = run(binary, 'typed', source, where=code_file)
        construct, where, extended, beyond = None, None, None, None
        every = []
        if ast_status == 0:
            tree = Tree(ast_out.decode())
            if not entry['member']:
                # The entry's module and every module it imports, loaded and merged as fenrir parses them
                # (fenrir#44). A file that does not parse is fenrir's refusal to report.
                home = Path(entry['file']).parent
                parsed = {source.name: tree}

                def ast_of(rel, home=home, parsed=parsed):
                    if rel not in parsed:
                        status, out, _ = run(binary, 'ast', Path(corpus).parent / home / rel)
                        parsed[rel] = Tree(out.decode()) if status == 0 else None
                    return parsed[rel]

                def module_files(rel, home=home, source=source):
                    found = [Path(f).relative_to(home).as_posix() for f in members.get(str(home / rel) if rel else str(home), [])]
                    return sorted(found + [source.name]) if rel == '' else sorted(found)

                tree, _ = module_tree(module_files(''), ast_of, module_files)
            construct, where = Classify(tree, names).run()
            if construct is not None:
                extended, beyond = scope_blocker(tree, names)
                every = blockers(tree, names)
        verdict, code = ('member', None) if entry['member'] else oracle_verdict(o)
        oracle_file = []
        oracle_at = oracle_site(o, source, oracle_file) if verdict == 'refused' else None
        if ast_status != 0:
            cls = 'syntax-refused'
        elif entry['member']:
            cls, construct, where = 'out-of-core', 'module member', None
            every = [['other:module member', None, None]]
        elif construct is not None and extended is not None:
            cls, construct, where = 'out-of-core', extended, beyond
        elif verdict == 'refused':
            cls = 'oracle-refused'
        else:
            # F1 with enums and `match`, lists, maps, tuples and rows.
            cls, construct, where = 'core', None, None
        if cls != 'out-of-core':
            every = []
        row = dict(file=entry['file'], sha256=o['sha256'], cls=cls, construct=construct, at=where,
                   oracle=verdict, oracle_code=code, oracle_at=oracle_at, ast=ast_status, typed=typed_status,
                   code=typed_code, blockers=every)
        # Only a module's rows carry the member file a diagnostic names, so a one-file row reads as before.
        if code_file:
            row['code_file'] = code_file[0]
        if oracle_file:
            row['oracle_file'] = oracle_file[0]
        rows.append(row)
    return rows


def named_differences(rows, listed):
    """Apply tests/types/core-differences.json: a listed row the census would put in the core becomes a
    `named-difference`, outside the core and the corpus selection, until the step its entry names lands. Answers
    each failed condition: a listed row the census puts anywhere else, an entry naming no row or named twice, and a
    held count that is not the entries' own (adding an entry is a visible change)."""
    problems = []
    entries = listed.get('differences', [])
    files = [entry['file'] for entry in entries]
    if listed.get('count') != len(entries):
        problems.append(f'core-differences count {listed.get("count")} is held, but {len(entries)} entries are listed')
    for name in sorted({f for f in files if files.count(f) > 1}):
        problems.append(f'core-differences {name} is listed twice')
    for entry in entries:
        for field in ('unit', 'must_land', 'interpreter', 'native'):
            if not str(entry.get(field) or '').strip():
                problems.append(f'core-differences {entry.get("file")} names no {field}')
    by_file = {r['file']: r for r in rows}
    for name in sorted(set(files)):
        r = by_file.get(name)
        if r is None:
            problems.append(f'core-differences {name} names no census row')
        elif r['cls'] == 'core':
            r['cls'] = 'named-difference'
        else:
            problems.append(f'core-differences {name} is listed as a named difference, but the census puts it '
                            f'{r["cls"]}')
    return problems


def named_refusals(rows, listed):
    """Apply tests/types/core-refusals.json: a listed row the census would put in the core becomes a
    `named-refusal`, outside the core and the corpus selection, only when fenrir refuses it with exactly the
    code its entry states, the reference accepts it, and the entry names an issue (`fenrir#N`). Answers each
    failed condition: a refusal by any other code or none, a listed row fenrir types or the census puts
    elsewhere, an entry without a code, an issue or a reason, an entry naming no row or named twice, and a
    held count that is not the entries' own (adding an entry is a visible change, as for named differences)."""
    import re
    problems = []
    entries = listed.get('refusals', [])
    files = [entry['file'] for entry in entries]
    if listed.get('count') != len(entries):
        problems.append(f'core-refusals count {listed.get("count")} is held, but {len(entries)} entries are listed')
    for name in sorted({f for f in files if files.count(f) > 1}):
        problems.append(f'core-refusals {name} is listed twice')
    complete = set()
    for entry in entries:
        missing = [what for what, ok in (
            ('refusal code', re.fullmatch(r'E\d{4}', str(entry.get('code') or ''))),
            ('issue', re.fullmatch(r'fenrir#\d+', str(entry.get('issue') or ''))),
            ('reason', str(entry.get('why') or '').strip())) if not ok]
        problems += [f'core-refusals {entry.get("file")} names no {what}' for what in missing]
        if not missing:
            complete.add(entry['file'])
    by_file = {r['file']: r for r in rows}
    for entry in entries:
        r = by_file.get(entry['file'])
        if entry['file'] not in complete:
            continue
        if r is None:
            problems.append(f'core-refusals {entry["file"]} names no census row')
        elif r['cls'] != 'core' or r['oracle'] != 'accepted':
            problems.append(f'core-refusals {entry["file"]} is listed as a named refusal, but the census puts it '
                            f'{r["cls"]} (reference {r["oracle"]})')
        elif r['typed'] != 2 or not r['code'] or r['code'][0] != entry.get('code'):
            problems.append(f'core-refusals {entry["file"]} is listed as refused with {entry.get("code")}, but '
                            f'fenrir answers {r["typed"]} {r["code"]}')
        else:
            r['cls'] = 'named-refusal'
    return problems


def held_rows(rows, listed):
    """Apply tests/types/held-rows.json: a row the census puts outside the core that fenrir now compiles is held
    there by name, until a stage admits it through a record written before its change (fenrir#44). A held row
    must be out of the core, fenrir must compile it, and the reference must answer as its entry says (`accepted`,
    or the code it refuses with). Answers each failed condition, an entry without an issue or a reason, an entry
    naming no row or named twice, and a held count that is not the entries' own."""
    import re
    problems = []
    entries = listed.get('held', [])
    files = [entry.get('file') for entry in entries]
    if listed.get('count') != len(entries):
        problems.append(f'held-rows count {listed.get("count")} is held, but {len(entries)} entries are listed')
    for name in sorted({f for f in files if files.count(f) > 1}):
        problems.append(f'held-rows {name} is listed twice')
    by_file = {r['file']: r for r in rows}
    for entry in entries:
        name = entry.get('file')
        missing = [what for what, ok in (
            ('issue', re.fullmatch(r'fenrir#\d+', str(entry.get('issue') or ''))),
            ('reason', str(entry.get('why') or '').strip())) if not ok]
        if missing:
            problems += [f'held-rows {name} names no {what}' for what in missing]
            continue
        r = by_file.get(name)
        if r is None:
            problems.append(f'held-rows {name} names no census row')
            continue
        answer = 'accepted' if r['oracle'] == 'accepted' else (r['oracle_code'] or 'refused')
        if r['cls'] != 'out-of-core':
            problems.append(f'held-rows {name} is held, but the census puts it in {r["cls"]}')
        elif r['typed'] != 0:
            problems.append(f'held-rows {name} is held as compiled, but fenrir answers {r["typed"]} {r["code"]}')
        elif entry.get('answer') != answer:
            problems.append(f'held-rows {name} is held with the reference answering {entry.get("answer")}, '
                            f'but it answers {answer}')
        else:
            r['held'] = True
    return problems


def gate(rows):
    """Every failed condition, by row. An empty list is a pass."""
    problems = []
    for r in rows:
        status = r['typed']
        code = r['code'][0] if r['code'] else None
        if r['ast'] not in (0, 2) or status not in (0, 2, 4):
            problems.append(f'{r["file"]}: fenrir crashed (ast={r["ast"]} typed={status})')
        elif r['cls'] == 'syntax-refused' and status != 2:
            problems.append(f'{r["file"]}: syntax refusal not kept by the typed view')
        elif r['construct'] == 'module member':
            # A member is compiled through its package's entry and never on its
            # own; fenrir's standalone view of it need only not crash.
            continue
        elif r['cls'] == 'out-of-core' and r.get('held'):
            # Held by name (tests/types/held-rows.json): fenrir compiles it, and no stage admits it yet.
            continue
        elif r['cls'] == 'out-of-core':
            like_oracle = r['oracle'] == 'refused' and code is not None and code == r['oracle_code']
            if not (status == 4 and code == 'F0001') and not like_oracle:
                problems.append(f'{r["file"]}: outside the core ({r["construct"]}) but typed status {status} {code}')
        elif r['cls'] == 'core' and status != 0:
            problems.append(f'{r["file"]}: core row refused: {r["code"]}')
        elif r['cls'] == 'named-difference' and status != 0:
            problems.append(f'{r["file"]}: a named difference no longer types: {r["code"]}')
        elif r['cls'] == 'named-refusal' and status != 2:
            problems.append(f'{r["file"]}: a named refusal is no longer refused: typed status {status}')
        elif r['cls'] == 'oracle-refused' and status != 0 and r['oracle_code'] is not None:
            if code != r['oracle_code'] or r['code'][1:] != r['oracle_at'] or r.get('code_file') != r.get('oracle_file'):
                mine = f' in {r["code_file"]}' if r.get('code_file') else ''
                theirs = f' in {r["oracle_file"]}' if r.get('oracle_file') else ''
                problems.append(f'{r["file"]}: refused with {r["code"]}{mine}, the oracle with {r["oracle_code"]} at '
                                f'{r["oracle_at"]}{theirs}')
    return problems


def counts(rows):
    c = {name: sum(r['cls'] == name for r in rows)
         for name in ('core', 'named-difference', 'named-refusal', 'oracle-refused', 'out-of-core', 'syntax-refused')}
    refused = [r for r in rows if r['cls'] == 'oracle-refused']
    c['oracle-refused-fenrir-accepts'] = sum(r['typed'] == 0 for r in refused)
    c['oracle-refused-same-code'] = sum(bool(r['typed'] != 0 and r['code'] and r['code'][0] == r['oracle_code']) for r in refused)
    outside = [r for r in rows if r['cls'] == 'out-of-core']
    c['out-of-core-f0001'] = sum(r['typed'] == 4 for r in outside)
    c['out-of-core-refused-like-oracle'] = sum(r['typed'] == 2 for r in outside)
    named = [r for r in outside if r['typed'] == 4 and r['at'] is not None]
    c['out-of-core-same-construct-and-site'] = sum(r['code'][3:] == [r['construct']] and r['code'][1:3] == r['at'] for r in named)
    c['out-of-core-classified-by-node'] = len(named)
    c['files'] = len(rows)
    return c


def scope_gap(rows, members=()):
    """Where the census's scope model and fenrir's checker name a row's first refusal differently.

    Over the rows `counts` calls classified by node (out of the core, refused
    F0001 at a named site): a row is listed when fenrir's construct name or its
    site differs from the model's first blocker. `fenrir_site_is_a_blocker`
    says whether fenrir's site is among the row's blockers at all. The model
    is a scope prediction and fenrir the measurement; the table keeps the gap
    in view rather than calling either one right.
    """
    members = set(members)
    named = [r for r in rows if r['cls'] == 'out-of-core' and r['typed'] == 4 and r['at'] is not None]
    listed = []
    pairs = {}
    for r in named:
        fenrir = [r['code'][3] if len(r['code']) > 3 else None, r['code'][1], r['code'][2]]
        same_name, same_site = fenrir[0] == r['construct'], fenrir[1:] == r['at']
        if same_name and same_site:
            continue
        sites = [b[1:] for b in r.get('blockers', [])]
        listed.append(dict(file=r['file'], member=r['file'] in members, kind='name' if same_site else 'site',
                           model=[r['construct']] + r['at'], fenrir=fenrir,
                           fenrir_site_is_a_blocker=fenrir[1:] in sites))
        if same_site:
            key = (r['construct'], fenrir[0])
            pairs[key] = pairs.get(key, 0) + 1
    mine = [x for x in listed if x['member']]
    counts = {'classified-by-node': len(named), 'listed': len(listed),
              'name': sum(x['kind'] == 'name' for x in listed), 'site': sum(x['kind'] == 'site' for x in listed),
              'fenrir-site-not-a-blocker': sum(not x['fenrir_site_is_a_blocker'] for x in listed),
              'members': len(mine), 'members-name': sum(x['kind'] == 'name' for x in mine),
              'members-site': sum(x['kind'] == 'site' for x in mine),
              'members-fenrir-site-not-a-blocker': sum(not x['fenrir_site_is_a_blocker'] for x in mine)}
    return dict(format=1, scope='out-of-core rows whose first refusal fenrir and the census scope model name '
                                'differently, by name or by site', counts=counts,
                name_pairs=[[a, b, n] for (a, b), n in sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))],
                rows=listed)


def table(rows, identity):
    histogram = {}
    for r in rows:
        if r['cls'] == 'out-of-core':
            histogram[r['construct']] = histogram.get(r['construct'], 0) + 1
    first = sorted(histogram.items(), key=lambda kv: (-kv[1], kv[0]))
    return dict(format=1, identity=identity, counts=counts(rows), constructs=[[k, v] for k, v in first], rows=rows)
