"""Resolve Java registry references (e.g. palamod.api.ItemsRegister.PALADIUM_INGOT) to
{kind, unlocalized name, texture} by statically interpreting the decompiled sources.

Usage: python -I registry.py <sources_root> <recipes.json> <vanilla_registry.json> <out.json>
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from javalex import match_paren, split_args, strip_casts, strip_comments  # noqa: E402

SRC_ROOT, RECIPES, VANILLA, OUT = sys.argv[1:5]
ENUMERATE_ALL = "--all" in sys.argv

SHORT_PREFIXES = ["fr.paladium.", "fr.welsymc.", "com.jaquadro.minecraft.", "noppes.", "cpw.mods.", "com.github.abrarsyed."]

KNOWN_ARRAYS = {  # vanilla String[] used by mod constructors
    "BlockWood.field_150096_a": ["oak", "spruce", "birch", "jungle", "acacia", "big_oak"],
    "BlockOldLog.field_150168_M": ["oak", "spruce", "birch", "jungle"],
    "BlockNewLog.field_150169_M": ["acacia", "big_oak"],
}

NAME_SETTERS = {"func_77655_b": "item", "setUnlocalizedName": "item", "func_149663_c": "block", "setBlockName": "block"}
TEX_SETTERS = {"func_111206_d": "item", "setTextureName": "item", "func_149658_d": "block", "setBlockTextureName": "block"}


def expand(short):
    """palamod.api.ItemsRegister -> candidate FQNs."""
    return [short] + [p + short for p in SHORT_PREFIXES]


# ---------------------------------------------------------------- source index
class JFile:
    def __init__(self, path):
        self.path = path
        with open(path, encoding="utf-8", errors="replace") as fh:
            self.src = strip_comments(fh.read())
        m = re.search(r"^package\s+([\w.]+);", self.src, re.M)
        self.package = m.group(1) if m else ""
        self.imports = {}
        for m in re.finditer(r"^import\s+([\w.]+)\s*;", self.src, re.M):
            self.imports[m.group(1).rsplit(".", 1)[-1]] = m.group(1)
        self.cls = os.path.basename(path)[:-5]
        self.fqn = (self.package + "." if self.package else "") + self.cls
        m = re.search(r"\bclass\s+" + re.escape(self.cls) + r"\b[^{]*?\bextends\s+([\w.]+)", self.src)
        self.superclass = self.resolve_class(m.group(1)) if m else None

    def resolve_class(self, name):
        head = name.split(".")[0]
        if head in self.imports:
            return self.imports[head] + name[len(head):]
        if name[:1].islower():  # already qualified
            return name
        if CLASS_INDEX is not None and (self.package + "." + name) in CLASS_INDEX:
            return self.package + "." + name
        # nested class of this file
        if re.search(r"\bclass\s+" + re.escape(head) + r"\b", self.src):
            return self.fqn + "." + name
        return self.package + "." + name


CLASS_INDEX = None
FILES = []


def build_index():
    global CLASS_INDEX
    idx = {}
    for mod in sorted(os.listdir(SRC_ROOT)):
        root = os.path.join(SRC_ROOT, mod, "src")
        if not os.path.isdir(root):
            continue
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".java"):
                    p = os.path.join(dp, f)
                    rel = os.path.relpath(p, root)[:-5].replace(os.sep, ".")
                    idx.setdefault(rel, p)
    CLASS_INDEX = idx


_JCACHE = {}


def jfile(fqn):
    """Load file for a top-level or nested FQN."""
    parts = fqn.split(".")
    for i in range(len(parts), 0, -1):
        cand = ".".join(parts[:i])
        if cand in CLASS_INDEX:
            p = CLASS_INDEX[cand]
            if p not in _JCACHE:
                _JCACHE[p] = JFile(p)
            return _JCACHE[p], parts[i:]
    return None, None


# ---------------------------------------------------------------- expression helpers
def split_chain(e):
    """'new A(x).b(y).c(z)' -> base 'new A(x)', [('b',[y]),('c',[z])]."""
    e = strip_casts(e)
    i = 0
    if e.startswith("new "):
        m = re.match(r"new\s+[\w.<>]+\s*\(", e)
        if not m:
            return e, []
        close = match_paren(e, m.end())
        if close < 0:
            return e, []
        i = close + 1
        # anonymous class body
        rest = e[i:].lstrip()
        if rest.startswith("{"):
            j = e.index("{", i)
            depth = 0
            for k in range(j, len(e)):
                if e[k] == "{":
                    depth += 1
                elif e[k] == "}":
                    depth -= 1
                    if depth == 0:
                        i = k + 1
                        break
    elif e.startswith("("):
        close = match_paren(e, 1)
        i = close + 1
    else:
        m = re.match(r"[\w.]+", e)
        if not m:
            return e, []
        i = m.end()
        # a call on a static: Foo.bar(...)
        if i < len(e) and e[i] == "(":
            close = match_paren(e, i + 1)
            i = close + 1
    base = e[:i]
    calls = []
    while i < len(e):
        m = re.match(r"\s*\.\s*(\w+)\s*\(", e[i:])
        if not m:
            break
        start = i + m.end()
        close = match_paren(e, start)
        if close < 0:
            break
        calls.append((m.group(1), split_args(e[start:close])))
        i = close + 1
    return base, calls


def eval_str(expr, env, jf, depth=0):
    """Evaluate a String expression; returns str or None."""
    if expr is None or depth > 8:
        return None
    e = strip_casts(expr)
    parts = split_plus(e)
    if len(parts) > 1:
        vals = [eval_str(p, env, jf, depth + 1) for p in parts]
        if any(v is None for v in vals):
            return None
        # Java semantics: a + b is numeric while no String operand has been seen
        if all(re.fullmatch(r"-?\d+", v) for v in vals) and not any(p.strip().startswith('"') for p in parts):
            return str(sum(int(v) for v in vals))
        return "".join(vals)
    if re.fullmatch(r'"(?:[^"\\]|\\.)*"', e):
        return json.loads(e)
    if re.fullmatch(r"-?\d+", e):
        return e
    m = re.fullmatch(r"(.+?)\s*([+\-])\s*(\d+)", e)
    if m and not m.group(1).strip().startswith('"'):
        a = eval_str(m.group(1), env, jf, depth + 1)
        if a is not None and re.fullmatch(r"-?\d+", a):
            return str(int(a) + int(m.group(3)) if m.group(2) == "+" else int(a) - int(m.group(3)))
    m = re.fullmatch(r"([\w.]+)\s*\[\s*(.+)\s*\]", e)
    if m and m.group(1).split(".")[-2:] and ".".join(m.group(1).split(".")[-2:]) in KNOWN_ARRAYS:
        idx = eval_str(m.group(2), env, jf, depth + 1)
        arr = KNOWN_ARRAYS[".".join(m.group(1).split(".")[-2:])]
        if idx is not None and re.fullmatch(r"\d+", idx) and int(idx) < len(arr):
            return arr[int(idx)]
    if m and jf is not None:
        idx = eval_str(m.group(2), env, jf, depth + 1)
        if idx is not None and re.fullmatch(r"\d+", idx):
            ref = m.group(1)
            tjf = jf
            if "." in ref:
                q, ref = ref.rsplit(".", 1)
                tjf, _ = jfile(jf.resolve_class(q))
            arr = string_array(tjf, ref) if tjf is not None else None
            if arr and int(idx) < len(arr):
                return arr[int(idx)]
    m = re.fullmatch(r"(.+)\.(toLowerCase|toUpperCase|trim)\(\)", e)
    if m:
        v = eval_str(m.group(1), env, jf, depth + 1)
        return None if v is None else getattr(v, {"toLowerCase": "lower", "toUpperCase": "upper", "trim": "strip"}[m.group(2)])()
    m = re.fullmatch(r'(.+)\.replace\(\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)', e)
    if m:
        v = eval_str(m.group(1), env, jf, depth + 1)
        return None if v is None else v.replace(m.group(2), m.group(3))
    m = re.fullmatch(r"String\.valueOf\((.*)\)", e)
    if m:
        return eval_str(m.group(1), env, jf, depth + 1)
    m = re.fullmatch(r"String\.format\((.*)\)", e, re.S)
    if m:
        a = split_args(m.group(1))
        fmt = eval_str(a[0], env, jf, depth + 1)
        vals = [eval_str(x, env, jf, depth + 1) for x in a[1:]]
        if fmt is None or any(v is None for v in vals):
            return None
        try:
            return re.sub(r"%[sd]", "{}", fmt).format(*vals)
        except (IndexError, ValueError):
            return None
    # static helper: Utils.getUnlocalisedName("x") / makeName("x")
    m = re.fullmatch(r"(?:([\w.]+)\.)?(\w+)\((.*)\)", e, re.S)
    if m and jf is not None and m.group(2) not in ("get",):
        st = static_string_method(m.group(1), m.group(2), split_args(m.group(3)), env, jf, depth)
        if st is not None:
            return st
    # obj.method()  (getter / toString on an object or enum constant)
    m = re.fullmatch(r"(.+?)\.(\w+)\(\)", e, re.S)
    if m:
        target = m.group(1)
        tname = target[5:] if target.startswith("this.") else target
        if tname in env and isinstance(env[tname], Obj):
            return call_getter(env[tname], m.group(2), depth)
        if jf is not None and re.fullmatch(r"[\w.]+", target):
            return call_getter(Obj(target, jf), m.group(2), depth)
    name = e[5:] if e.startswith("this.") else e
    if name in env:
        v = env[name]
        return v if isinstance(v, str) else None
    # static constant (same file or qualified)
    if jf is not None and re.fullmatch(r"[\w.]+", e):
        if "." in e:
            q, f = e.rsplit(".", 1)
            tf, _ = jfile(jf.resolve_class(q))
        else:
            tf, f = jf, e
        if tf is not None:
            m = re.search(r"\b(?:static\s+)?(?:final\s+)?String\s+" + re.escape(f) + r"\s*=\s*([^;]+);", tf.src)
            if m:
                return eval_str(m.group(1), {}, tf, depth + 1)
    return None


def static_string_method(owner, method, args, env, jf, depth):
    """Evaluate `static String method(String p...) { return <expr>; }` with bound args."""
    if depth > 8:
        return None
    tjf = jf
    if owner:
        if owner[:1].islower() and "." not in owner:
            return None  # call on an instance variable
        tjf, _ = jfile(jf.resolve_class(owner))
        if tjf is None:
            return None
    m = re.search(r"\bstatic\s+(?:final\s+)?String\s+" + re.escape(method) + r"\s*\(([^)]*)\)\s*\{", tjf.src)
    if not m:
        return None
    start = m.end()
    depth_b, k = 1, start
    while k < len(tjf.src) and depth_b:
        if tjf.src[k] == "{":
            depth_b += 1
        elif tjf.src[k] == "}":
            depth_b -= 1
        k += 1
    body = tjf.src[start:k - 1].strip()
    rm = re.fullmatch(r"return\s+(.+);", body, re.S)
    if not rm:
        return None
    names = [p.split()[-1] for p in split_args(m.group(1)) if p.strip()]
    if len(names) != len(args):
        return None
    local = {}
    for n, a in zip(names, args):
        v = eval_str(a, env, jf, depth + 1)
        if v is None:
            return None
        local[n] = v
    return eval_str(rm.group(1), local, tjf, depth + 1)


class Obj:
    """A non-string value: keeps its raw expression and the file it came from."""

    def __init__(self, expr, jf):
        self.expr = strip_casts(expr)
        self.jf = jf


def method_return(jf, method, depth):
    """Find `method() { return <expr>; }` in jf (or its superclasses); evaluate expr."""
    seen = 0
    while jf is not None and seen < 6:
        m = re.search(r"\b" + re.escape(method) + r"\s*\(\s*\)\s*\{\s*return\s+([^;]+);\s*\}", jf.src)
        if m:
            return m.group(1), jf
        if not jf.superclass:
            break
        jf, _ = jfile(jf.superclass)
        seen += 1
    return None, None


def call_getter(obj, method, depth):
    e, jf = obj.expr, obj.jf
    if depth > 8:
        return None
    if e.startswith("new "):
        m = re.match(r"new\s+([\w.]+)", e)
        cjf, _ = jfile(jf.resolve_class(m.group(1)))
        if cjf is None:
            return None
        rexpr, rjf = method_return(cjf, method, depth)
        return eval_str(rexpr, {}, rjf, depth + 1) if rexpr else None
    m = re.fullmatch(r"([\w.]+)\.(\w+)", e)
    if not m:
        return None
    owner, const = m.group(1), m.group(2)
    ojf, nested = jfile(jf.resolve_class(owner))
    if ojf is None:
        return None
    # static field initialised by EnumHelper.addXxx("name", ...)
    fm = re.search(r"\b" + re.escape(const) + r"\s*=\s*EnumHelper\.\w+\(\s*(?:\(String\))?\"([^\"]*)\"", ojf.src)
    if method in ("toString", "name"):
        if fm:
            return fm.group(1)
        return const
    # enum constant with constructor args -> getter returning a field
    em = re.search(r"(?:^|[\s,{])" + re.escape(const) + r"\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)\s*[,;{]", ojf.src)
    rexpr, rjf = method_return(ojf, method, depth)
    if not rexpr:
        return None
    fenv = {}
    if em:
        enum_name = owner.rsplit(".", 1)[-1]
        args = split_args(em.group(1))
        for params, body in find_ctors(ojf, enum_name, None):
            names = [n for _, n in params]
            if len(args) != len(names):
                continue
            for fm2 in re.finditer(r"this\.(\w+)\s*=\s*(\w+)\s*;", body):
                if fm2.group(2) in names:
                    v = eval_str(args[names.index(fm2.group(2))], {}, ojf, depth + 1)
                    if v is not None:
                        fenv[fm2.group(1)] = v
            break
    return eval_str(rexpr, fenv, rjf, depth + 1)


def class_string_fields(jf):
    env = {}
    for m in re.finditer(r"(?:private|protected|public)\s+(?:static\s+)?(?:final\s+)?String\s+(\w+)\s*=\s*(\"(?:[^\"\\]|\\.)*\")\s*;", jf.src):
        env[m.group(1)] = json.loads(m.group(2))
    return env


def split_plus(e):
    out, depth, cur, i = [], 0, [], 0
    while i < len(e):
        c = e[i]
        if c in "\"'":
            j = i + 1
            while j < len(e) and e[j] != c:
                j += 2 if e[j] == "\\" else 1
            cur.append(e[i:j + 1]); i = j + 1; continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "+" and depth == 0:
            out.append("".join(cur).strip()); cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur).strip())
    return out


# ---------------------------------------------------------------- constructor simulation
def find_ctors(jf, cls_simple, nested_path):
    """Return list of (params, body) for constructors of class cls_simple in jf."""
    out = []
    for m in re.finditer(r"(?:public|protected|private)?\s*\b" + re.escape(cls_simple) + r"\s*\(", jf.src):
        # skip 'new Cls(' occurrences and method calls
        before = jf.src[max(0, m.start() - 6):m.start()]
        if "new" in before or "." in before[-1:]:
            continue
        close = match_paren(jf.src, m.end())
        if close < 0:
            continue
        after = jf.src[close + 1:]
        mm = re.match(r"\s*(?:throws\s+[\w.,\s]+)?\{", after)
        if not mm:
            continue
        bstart = close + 1 + mm.end()
        depth, k = 1, bstart
        while k < len(jf.src) and depth:
            if jf.src[k] == "{":
                depth += 1
            elif jf.src[k] == "}":
                depth -= 1
            k += 1
        params = []
        for p in split_args(jf.src[m.end():close]):
            p = re.sub(r"@\w+\s*", "", p).strip()
            bits = p.split()
            if len(bits) >= 2:
                params.append((" ".join(bits[:-1]), bits[-1]))
        out.append((params, jf.src[bstart:k - 1]))
    return out


def pick_ctor(ctors, args):
    same = [c for c in ctors if len(c[0]) == len(args)]
    if same:
        return same[0]
    var = [c for c in ctors if c[0] and c[0][-1][0].endswith("...")]
    return var[0] if var else None


def simulate(cls_fqn, args_exprs, caller_env, caller_jf, state, depth=0):
    if depth > 10 or not cls_fqn:
        return
    state.setdefault("classes", []).append(shorten(cls_fqn))
    if cls_fqn.startswith("net.minecraft."):
        k = cls_fqn.split(".")[2]
        state.setdefault("base_kind", "block" if k == "block" else "item" if k == "item" else None)
        return
    jf, nested = jfile(cls_fqn)
    if jf is None:
        return
    simple = cls_fqn.rsplit(".", 1)[-1]
    ctors = find_ctors(jf, simple, nested)
    vals = []
    for a in args_exprs:
        v = eval_str(a, caller_env, caller_jf)
        if v is None:
            sa = strip_casts(a)
            sname = sa[5:] if sa.startswith("this.") else sa
            v = caller_env.get(sname) if isinstance(caller_env.get(sname), Obj) else Obj(a, caller_jf)
        vals.append(v)
    env = class_string_fields(jf)
    ctor = pick_ctor(ctors, args_exprs)
    sup = jf.superclass if not nested else None
    if ctor is None:
        if not ctors:
            simulate(sup, [], {}, jf, state, depth + 1)
        return
    params, body = ctor
    for (t, n), v in zip(params, vals):
        env[n] = v
    called_super = False
    for st in statements(body):
        st = st.strip()
        m = re.match(r"(super|this)\s*\((.*)\)$", st, re.S)
        if m:
            target = sup if m.group(1) == "super" else cls_fqn
            if m.group(1) == "this":
                sub = pick_ctor(ctors, split_args(m.group(2)))
                if sub is ctor:
                    continue
            called_super = True
            simulate(target, split_args(m.group(2)), env, jf, state, depth + 1)
            continue
        m = re.match(r"(?:final\s+)?(?:[\w.<>]+(?:\[\])*\s+)?(?:this\.)?(\w+)\s*=\s*(.+)$", st, re.S)
        if m and "(" not in m.group(1):
            v = eval_str(m.group(2), env, jf)
            if v is not None:
                env[m.group(1)] = v
            else:
                src_name = strip_casts(m.group(2))
                src_name = src_name[5:] if src_name.startswith("this.") else src_name
                if isinstance(env.get(src_name), Obj):
                    env[m.group(1)] = env[src_name]
            if "func_77655_b" not in st and "func_149663_c" not in st and "func_111206_d" not in st and "func_149658_d" not in st:
                continue
        apply_calls(st, env, jf, state, implicit_this=True)
    if not called_super:
        simulate(sup, [], {}, jf, state, depth + 1)


def statements(body):
    out, depth, cur, i = [], 0, [], 0
    while i < len(body):
        c = body[i]
        if c in "\"'":
            j = i + 1
            while j < len(body) and body[j] != c:
                j += 2 if body[j] == "\\" else 1
            cur.append(body[i:j + 1]); i = j + 1; continue
        if c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
        if c == ";" and depth == 0:
            out.append("".join(cur)); cur = []
        else:
            cur.append(c)
        i += 1
    return out


SETTER_RE = re.compile(r"(?:^|[\s.(])(" + "|".join(list(NAME_SETTERS) + list(TEX_SETTERS)) + r")\s*\(")


def apply_calls(st, env, jf, state, implicit_this=False):
    for m in SETTER_RE.finditer(st):
        # only calls on 'this' (implicit or explicit) inside constructors
        prefix = st[:m.start(1)].rstrip()
        if implicit_this and prefix.endswith(".") and not prefix.endswith(("this.", "super.", ").")):
            continue
        close = match_paren(st, m.end())
        if close < 0:
            continue
        args = split_args(st[m.end():close])
        if not args:
            continue
        v = eval_str(args[0], env, jf)
        name = m.group(1)
        if name in NAME_SETTERS:
            state["kind_hint"] = NAME_SETTERS[name]
            if v is not None:
                state["unlocalized"] = v
            else:
                state.setdefault("unresolved", []).append(st.strip()[:160])
        else:
            state.setdefault("kind_hint", TEX_SETTERS[name])
            if v is not None:
                state["texture"] = v


# ---------------------------------------------------------------- field resolution
def shorten(fqn):
    for p in SHORT_PREFIXES:
        if fqn.startswith(p):
            return fqn[len(p):]
    return fqn


_GREP_CACHE = {}


def files_mentioning(field):
    if not _GREP_CACHE:
        for p in set(CLASS_INDEX.values()):
            with open(p, encoding="utf-8", errors="replace") as fh:
                for tok in set(re.findall(r"[A-Za-z_$][\w$]*", fh.read())):
                    _GREP_CACHE.setdefault(tok, []).append(p)
    return _GREP_CACHE.get(field, [])


_RAW = {}


def assignments(owner_fqn, field):
    """All RHS expressions assigned to owner.field, as (jfile, rhs, is_declaration)."""
    out = []
    owner_simple = owner_fqn.rsplit(".", 1)[-1]
    for p in files_mentioning(field):
        if p not in _JCACHE:
            _JCACHE[p] = JFile(p)
        jf = _JCACHE[p]
        for m in re.finditer(r"(?:\b([\w.]+)\s*\.\s*)?\b" + re.escape(field) + r"\s*=(?!=)\s*", jf.src):
            q = m.group(1)
            decl = False
            if q:
                # q may be a type in a declaration? (no: 'Type FIELD =' has no dot)
                target = jf.resolve_class(q)
                if target != owner_fqn and not owner_fqn.endswith("." + q) and q != owner_fqn:
                    continue
            else:
                # unqualified: must be inside owner class (or nested class of it)
                if jf.fqn != owner_fqn and not owner_fqn.startswith(jf.fqn + ".") and not (jf.cls == owner_simple):
                    continue
                pre = jf.src[max(0, m.start() - 120):m.start()]
                decl = bool(re.search(r"\b(static|final|public|private|protected)\b[^;{}]*$", pre))
            # read RHS until top-level ';'
            start = m.end()
            depth, i = 0, start
            while i < len(jf.src):
                c = jf.src[i]
                if c in "\"'":
                    j = i + 1
                    while j < len(jf.src) and jf.src[j] != c:
                        j += 2 if jf.src[j] == "\\" else 1
                    i = j + 1; continue
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    depth -= 1
                elif c == ";" and depth == 0:
                    break
                i += 1
            out.append((jf, jf.src[start:i].strip(), decl))
    # holder registration: X.register(Owner.FIELD, new Foo())
    for p in files_mentioning(field):
        jf = _JCACHE.get(p) or JFile(p)
        for m in re.finditer(r"\bregister\w*\s*\(\s*(?:[\w.]+\.)?" + re.escape(field) + r"\s*,", jf.src):
            close = match_paren(jf.src, jf.src.index("(", m.start()) + 1)
            args = split_args(jf.src[jf.src.index("(", m.start()) + 1:close])
            if len(args) >= 2:
                out.append((jf, args[1], False))
    return out


def resolve_expr(jf, rhs, depth=0):
    state = {}
    rhs = strip_casts(rhs)
    if depth > 6:
        return state
    if rhs.startswith("new "):
        base, calls = split_chain(rhs)
        m = re.match(r"new\s+([\w.]+)", base)
        cls = jf.resolve_class(m.group(1))
        state["holder_name"] = None
        if cls.endswith("ItemHolder") or cls.endswith("BlockHolder"):
            a = split_args(base[base.index("(") + 1:-1])
            state["holder_name"] = eval_str(a[0], {}, jf) if a else None
            return state
        bargs = split_args(base[base.index("(") + 1:base.rindex(")")])
        simulate(cls, bargs, {}, jf, state)
        for name, args in calls:
            if name in NAME_SETTERS or name in TEX_SETTERS:
                apply_calls("." + name + "(" + ", ".join(args) + ")", {}, jf, state)
        state["constructed"] = shorten(cls)
        state["constructed_fqn"] = cls
        return state
    base, calls = split_chain(rhs)
    # wrapper call:  Helper.add(new Foo(...))  -> resolve the inner new
    m = re.match(r"([\w.]+)\((.*)\)$", base, re.S)
    if m and "new " in m.group(2):
        # wrapper that builds the real block/item from its parameter: Helper.add(effect) { new X(effect) }
        callee = m.group(1)
        owner, meth = (callee.rsplit(".", 1) if "." in callee else (None, callee))
        hjf = jf
        if owner:
            hjf, _ = jfile(jf.resolve_class(owner))
        if hjf is not None:
            hm = re.search(r"\b" + re.escape(meth) + r"\s*\(\s*([\w.<>]+)\s+(\w+)\s*\)\s*\{", hjf.src)
            if hm:
                pname = hm.group(2)
                body = hjf.src[hm.end():hm.end() + 3000]
                nm = re.search(r"new\s+([\w.]+)\s*\(\s*" + re.escape(pname) + r"\s*\)", body)
                if nm:
                    st = {}
                    simulate(hjf.resolve_class(nm.group(1)), [split_args(m.group(2))[0]], {}, jf, st)
                    if st.get("unlocalized"):
                        st["constructed"] = shorten(hjf.resolve_class(nm.group(1)))
                        st["constructed_fqn"] = hjf.resolve_class(nm.group(1))
                        return st
        for a in split_args(m.group(2)):
            if strip_casts(a).startswith("new "):
                st = resolve_expr(jf, a, depth + 1)
                for name, args in calls:
                    if name in NAME_SETTERS or name in TEX_SETTERS:
                        apply_calls("." + name + "(" + ", ".join(args) + ")", {}, jf, st)
                return st
    # reference to another field
    m = re.fullmatch(r"([\w.]+)\.(\w+)(?:\.get\(\))?", base)
    if m and not calls:
        owner = jf.resolve_class(m.group(1))
        return {"alias": shorten(owner) + "." + m.group(2)}
    return state


def resolve_array_ref(ref):
    """ref like 'palamod.modules.back2future.ModBlocks.doors[2]': find `doors[i] = new X(...)` and bind i."""
    m = re.fullmatch(r"(.+)\.(\w+)\[(\d+)\]", ref)
    owner_short, field, k = m.group(1), m.group(2), int(m.group(3))
    owner = None
    for cand in expand(owner_short):
        jf, _ = jfile(cand)
        if jf is not None:
            owner = cand
            break
    if owner is None:
        return {"error": "owner class not found"}
    for p in files_mentioning(field):
        jf = _JCACHE.get(p) or JFile(p)
        for am in re.finditer(r"\b" + re.escape(field) + r"\s*\[\s*(\w+)\s*\]\s*=\s*([^;]+);", jf.src):
            var, rhs = am.group(1), am.group(2)
            if re.fullmatch(r"\d+", var):
                if int(var) != k:
                    continue
            else:
                rhs = re.sub(r"\b%s\b" % re.escape(var), str(k), rhs)
            r = resolve_expr(jf, rhs)
            r["_src"] = os.path.relpath(jf.path, SRC_ROOT).replace(os.sep, "/")
            if r.get("unlocalized") or r.get("texture"):
                return r
    return {"error": "array element assignment not found"}


def resolve_ref(ref, depth=0, seen=None):
    """ref like 'palamod.api.ItemsRegister.PALADIUM_INGOT'."""
    if re.search(r"\[\d+\]$", ref):
        return resolve_array_ref(ref)
    seen = seen or set()
    if ref in seen or depth > 6:
        return {"error": "alias loop"}
    seen.add(ref)
    owner_short, field = ref.rsplit(".", 1)
    owner = None
    for cand in expand(owner_short):
        jf, nested = jfile(cand)
        if jf is not None:
            owner = cand
            break
    if owner is None:
        return {"error": "owner class not found"}
    cands = assignments(owner, field)
    results = []
    for jf, rhs, decl in cands:
        r = resolve_expr(jf, rhs)
        if "alias" in r:
            if r["alias"].startswith("minecraft") or r["alias"].startswith("net.minecraft"):
                r = {"vanilla_placeholder": rhs}
            else:
                r = resolve_ref(r["alias"], depth + 1, seen)
                r["via"] = r.get("via", []) + [shorten(jf.fqn)]
        r["_decl"] = decl
        r["_src"] = os.path.relpath(jf.path, SRC_ROOT).replace(os.sep, "/")
        results.append(r)
    # preference: has unlocalized > has texture > holder > anything (non-declaration first)
    def score(r):
        return (bool(r.get("unlocalized")), bool(r.get("texture")), bool(r.get("holder_name")), not r.get("_decl"), "vanilla_placeholder" not in r)
    if not results:
        return {"error": "no assignment found"}
    best = max(results, key=score)
    if best.get("holder_name") and not best.get("unlocalized"):
        best["unlocalized"] = best["holder_name"]
        best["kind_hint"] = best.get("kind_hint") or ("block" if "Block" in owner_short else "item")
    return best


# ---------------------------------------------------------------- meta-dependent names
from vanilla_meta import COLORS_WOOL, VANILLA_META, VANILLA_META_FIXED  # noqa: E402,F401


def find_method(fqn, name_pat):
    """Return (params, body, jfile) of the first method matching name_pat in class chain."""
    seen = 0
    while fqn and not fqn.startswith("net.minecraft.") and seen < 8:
        jf, nested = jfile(fqn)
        if jf is None:
            return None
        m = re.search(r"\b(?:public|protected)\s+String\s+" + name_pat + r"\s*\(([^)]*)\)\s*\{", jf.src)
        if m:
            start = m.end(); depth, k = 1, start
            while k < len(jf.src) and depth:
                if jf.src[k] == "{":
                    depth += 1
                elif jf.src[k] == "}":
                    depth -= 1
                k += 1
            return m.group(1), jf.src[start:k - 1], jf
        fqn = jf.superclass
        seen += 1
    return None


def string_array(jf, name):
    m = re.search(r"\b" + re.escape(name) + r"\s*=\s*(?:new\s+String\s*\[\s*\]\s*)?\{([^{}]*)\}", jf.src)
    if not m:
        return None
    vals = [eval_str(a, {}, jf) for a in split_args(m.group(1))]
    return vals if all(v is not None for v in vals) else None


def multi_item_block(cls_fqn, meta):
    """PalaMod MultiItemBlock subclasses: super(b, name[, append], types) -> name + "." + types[meta] + append."""
    jf, _ = jfile(cls_fqn)
    if jf is None or not (jf.superclass or "").endswith(".MultiItemBlock"):
        return None
    m = re.search(r"super\(\s*\w+\s*,(.*?)\)\s*;", jf.src, re.S)
    if not m:
        return None
    args = split_args(m.group(1))
    name = eval_str(args[0], {}, jf)
    append = "." + eval_str(args[1], {}, jf) if len(args) == 3 else ""
    arr = string_array(jf, strip_casts(args[-1]))
    if name is None or arr is None or (len(args) == 3 and append is None):
        return None
    return name + "." + arr[min(max(meta, 0), len(arr) - 1)] + append


def meta_unloc(cls_fqn, base_full, meta):
    """Evaluate getUnlocalizedName(ItemStack) for a given meta. Returns full name or None."""
    special = multi_item_block(cls_fqn, meta)
    if special:
        return special
    found = find_method(cls_fqn, r"func_77667_c")
    if not found:
        return None
    params, body, jf = found
    pname = params.split()[-1] if params.strip() else "stack"
    env = {"__meta": str(meta)}
    locals_meta = set()
    ret = None
    for st in statements(body):
        st = st.strip()
        lm = re.match(r"(?:final\s+)?(?:int|short)\s+(\w+)\s*=\s*(.+)$", st, re.S)
        if lm and "func_77960_j" in lm.group(2):
            locals_meta.add(lm.group(1)); continue
        rm = re.search(r"\breturn\s+(.+)$", st, re.S)
        if rm:
            ret = rm.group(1)  # last return wins (usually the generic one)
    if ret is None:
        return None
    e = ret
    base_lit = json.dumps(base_full)
    e = re.sub(r"(?:super|this)\.func_77658_a\(\)|(?<![\w.])func_77658_a\(\)", base_lit, e)
    e = re.sub(r"super\.func_77667_c\(\s*\w+\s*\)", base_lit, e)
    e = re.sub(r"(?:this\.)?field_150939_a\.func_149739_a\(\)", base_lit, e)
    e = re.sub(r"(?:\(int\)\s*)?" + re.escape(pname) + r"\.func_77960_j\(\)", "__META__", e)
    e = re.sub(r"\(\s*__META__\s*\)", "__META__", e)
    e = re.sub(r"MathHelper\.func_76125_a\(\s*(?:\(int\))?\s*__META__\s*,[^)]*\)", "__META__", e)
    for _ in range(2):
        e = re.sub(r"Math\.max\(\s*\d+\s*,\s*__META__\s*\)|Math\.max\(\s*__META__\s*,\s*\d+\s*\)", "__META__", e)
        e = re.sub(r"Math\.min\(\s*__META__\s*,[^()]*(?:\([^()]*\))?[^()]*\)", "__META__", e)
    for lv in locals_meta:
        e = re.sub(r"\b" + re.escape(lv) + r"\b", "__META__", e)

    def arr(mm):
        a = string_array(jf, mm.group(1).split(".")[-1])
        if a is None or meta >= len(a):
            return mm.group(0)
        return json.dumps(a[meta])
    def enum_values(mm):
        ejf, _ = jfile(jf.resolve_class(mm.group(1)))
        if ejf is None:
            return mm.group(0)
        em = re.search(r"\benum\s+" + re.escape(mm.group(1).split(".")[-1]) + r"\b[^{]*\{(.*?);", ejf.src, re.S)
        if not em:
            return mm.group(0)
        consts = re.findall(r"(?:^|,)\s*([A-Z][A-Z0-9_]*)\s*(?:\(|,|$)", em.group(1).strip())
        return json.dumps(consts[meta]) if meta < len(consts) else mm.group(0)
    e = re.sub(r"([\w.]+)\.values\(\)\s*\[\s*__META__\s*\]\.(?:name|toString)\(\)", enum_values, e)
    e = re.sub(r"(?:this\.)?([\w.]+)\s*\[\s*__META__\s*\]", arr, e)
    e = e.replace("__META__", json.dumps(str(meta)))
    return eval_str(e, {}, jf)


def find_itemblock(rid, owner_fqn, field, block_cls):
    pat = re.compile(r"registerBlock\(\s*(?:\(Block\)\s*)?(?:[\w.]+\.)?" + re.escape(field) + r"\s*,\s*(?:\(Class\)\s*)?([\w.]+)\.class")
    for p in files_mentioning(field):
        jf = _JCACHE.get(p) or JFile(p)
        m = pat.search(jf.src)
        if m:
            return jf.resolve_class(m.group(1))
    if block_cls:
        jf, _ = jfile(block_cls)
        if jf is not None:
            m = re.search(r"registerBlock\(\s*(?:\(Block\)\s*)?this\s*,\s*(?:\(Class\)\s*)?([\w.]+)\.class", jf.src)
            if m:
                return jf.resolve_class(m.group(1))
            m = re.search(r"getItemBlockClass\(\)\s*\{\s*return\s+([\w.]+)\.class\s*;", jf.src)
            if m:
                return jf.resolve_class(m.group(1))
    return None


HOLDER_TYPES = ("ItemHolder", "BlockHolder")


def kind_of_class(fqn, depth=0):
    """'item' / 'block' / None by walking the superclass chain to net.minecraft."""
    seen = 0
    while fqn and seen < 12:
        if fqn in ("net.minecraft.item.Item",) or fqn.startswith("net.minecraft.item."):
            return "item"
        if fqn in ("net.minecraft.block.Block",) or fqn.startswith("net.minecraft.block."):
            return "block"
        if fqn.endswith(HOLDER_TYPES):
            return "item" if fqn.endswith("ItemHolder") else "block"
        jf, nested = jfile(fqn)
        if jf is None or nested:
            return None
        fqn = jf.superclass
        seen += 1
    return None


def enumerate_fields():
    """All static fields typed Item/Block (or subclasses / holders) in every source file."""
    out = []
    for p in sorted(set(CLASS_INDEX.values())):
        jf = _JCACHE.get(p) or JFile(p)
        _JCACHE[p] = jf
        for m in re.finditer(r"\bstatic\s+(?:final\s+)?([\w.]+)(?:<[^>]*>)?\s+([A-Za-z_]\w*)\s*[;=]", jf.src):
            t, name = m.group(1), m.group(2)
            if t in ("String", "int", "boolean", "float", "double", "long", "List", "Map", "Set"):
                continue
            k = kind_of_class(jf.resolve_class(t))
            if k:
                out.append(shorten(jf.fqn) + "." + name)
    return out


def main():
    build_index()
    recipes = []
    for rp in RECIPES.split(","):
        with open(rp, encoding="utf-8") as fh:
            recipes += json.load(fh)["recipes"]
    with open(VANILLA, encoding="utf-8") as fh:
        vanilla = json.load(fh)
    ids = set()

    def walk(o):
        if isinstance(o, dict):
            if "id" in o:
                ids.add(o["id"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(recipes)
    recipe_ids = set(ids)
    metas = {}

    def walk_meta(o):
        if isinstance(o, dict):
            if "id" in o:
                m = o.get("meta", 0)
                metas.setdefault(o["id"], set()).add(0 if m in ("*", None) or not isinstance(m, int) else m)
            for v in o.values():
                walk_meta(v)
        elif isinstance(o, list):
            for v in o:
                walk_meta(v)
    walk_meta(recipes)
    enumerated = set()
    if ENUMERATE_ALL:
        for rid in enumerate_fields():
            if rid not in metas:
                metas[rid] = {0}
            enumerated.add(rid)
        vanilla_json = json.load(open(VANILLA, encoding="utf-8"))
        for kind in ("item", "block"):
            for regname in vanilla_json[kind]:
                rid = "minecraft:" + regname
                metas.setdefault(rid, {0})
                enumerated.add(rid)
                for mt in range(len(VANILLA_META.get(regname, []))):
                    metas[rid].add(mt)
        ids.update(metas)
    out = {}
    for rid in sorted(ids):
        try:
            resolve_one(rid, out, vanilla, metas, recipe_ids, enumerated)
        except Exception as exc:  # keep going: one bad expression must not stop the run
            out[rid] = {"error": "exception: %s" % exc}
    finish(out)


def resolve_one(rid, out, vanilla, metas, recipe_ids, enumerated):
    if True:
        if rid.startswith("minecraft:"):
            name = rid[10:]
            if name in vanilla["item"]:
                v = vanilla["item"][name]; kind = "item"
            elif name in vanilla["block"]:
                v = vanilla["block"][name]; kind = "block"
            else:
                out[rid] = {"error": "unknown vanilla"}; return
            base = ("tile." if kind == "block" else "item.") + (v["unlocalized"] or {"double_plant": "doublePlant"}.get(name, name))
            names = {}
            for mt in sorted(metas.get(rid, {0})):
                if (name, mt) in VANILLA_META_FIXED:
                    names[mt] = VANILLA_META_FIXED[(name, mt)]
                elif name in ("fish", "cooked_fished") and mt < len(VANILLA_META[name]):
                    names[mt] = "item.fish.%s.%s" % (VANILLA_META[name][mt], "raw" if name == "fish" else "cooked")
                elif name in VANILLA_META:
                    subs = VANILLA_META[name]
                    names[mt] = base + "." + subs[mt] if mt < len(subs) else base
                else:
                    names[mt] = base
            out[rid] = {"kind": kind, "modid": "minecraft", "registry": name, "unlocalized": v["unlocalized"], "texture": v["texture"], "names": names}
            return
        if re.match(r"^[\w-]+:(item|tile)\.", rid):  # ItemReference style: modid:item.unloc
            modid, rest = rid.split(":", 1)
            kind, unloc = rest.split(".", 1)
            out[rid] = {"kind": "block" if kind == "tile" else "item", "modid": modid, "unlocalized": unloc, "texture": None,
                        "names": {0: rest}, "note": "from registry string"}
            return
        if ":" in rid:
            out[rid] = {"error": "registry-name reference (GameRegistry.findItem)"}
            return
        r = resolve_ref(rid)
        kind = r.get("kind_hint") or r.get("base_kind")
        if not kind:
            kind = "block" if re.search(r"Block", rid.rsplit(".", 1)[0]) else "item"
        tex = r.get("texture")
        modid = None
        if tex and ":" in tex:
            modid, tex = tex.split(":", 1)
        entry = {"kind": kind, "modid": modid, "unlocalized": r.get("unlocalized"), "texture": tex}
        if r.get("unlocalized"):
            base = ("tile." if kind == "block" else "item.") + r["unlocalized"]
            cls = r.get("constructed_fqn")
            namer = cls
            if kind == "block":
                owner_short, field = rid.rsplit(".", 1)
                field = re.sub(r"\[\d+\]$", "", field)
                namer = find_itemblock(rid, owner_short, field, cls)
                if namer:
                    entry["itemblock"] = shorten(namer)
            names, meta_dep = {}, False
            for mt in sorted(metas.get(rid, {0})):
                n = meta_unloc(namer, base, mt) if namer else None
                if n:
                    meta_dep = True
                if not n and mt > 0:
                    entry.setdefault("meta_unnamed", []).append(mt)
                    n = base + "-" + str(mt)   # same fallback convention as the legacy data (e.g. infused-stone-1)
                names[mt] = n or base
            if meta_dep and ENUMERATE_ALL and rid in enumerated:
                for mt in range(16):
                    if mt in names:
                        continue
                    n = meta_unloc(namer, base, mt) if namer else None
                    if n and n not in names.values():
                        names[mt] = n
                        entry.setdefault("probed_metas", []).append(mt)
            entry["names"] = names
            if meta_dep:
                entry["meta_dependent"] = True
            if rid in enumerated and rid not in recipe_ids:
                entry["enumerated_only"] = True
        for k in ("constructed", "via", "_src", "error", "unresolved", "vanilla_placeholder"):
            if r.get(k):
                entry[k.lstrip("_")] = r[k]
        out[rid] = entry


def finish(out):
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    tot = len(out)
    nu = sum(1 for v in out.values() if v.get("unlocalized"))
    nt = sum(1 for v in out.values() if v.get("texture"))
    print("ids", tot, "with unlocalized", nu, "with texture", nt, "errors", sum(1 for v in out.values() if v.get("error")))


if __name__ == "__main__":
    main()
