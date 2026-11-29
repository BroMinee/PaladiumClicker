"""Extract vanilla 1.7.10 crafting + smelting recipes by interpreting the obfuscated bytecode of
CraftingManager.<init> and FurnaceRecipes.<init> (a tiny JVM subset with concrete values).

Usage: python -I vanilla_recipes.py <1.7.10.jar> <vanilla_registry.json> <out.json>
Output: {"recipes": [...]} using the same schema as recipes.json (ids "minecraft:<registry name>").
"""
import json
import struct
import sys
import zipfile

JAR, VREG, OUT = sys.argv[1:4]
ITEM, BLOCK, ITEMSTACK, ITEMS, BLOCKS = "adb", "aji", "add", "ade", "ajn"

jar = zipfile.ZipFile(JAR)


# ---------------------------------------------------------------- class parsing
class ClassFile:
    def __init__(self, name, b):
        self.name = name
        pos = 10
        count = struct.unpack(">H", b[8:10])[0]
        cp = [None] * count
        i = 1
        while i < count:
            tag = b[pos]
            if tag == 1:
                ln = struct.unpack(">H", b[pos + 1:pos + 3])[0]
                cp[i] = ("utf8", b[pos + 3:pos + 3 + ln].decode("utf-8", "replace")); pos += 3 + ln
            elif tag == 3:
                cp[i] = ("int", struct.unpack(">i", b[pos + 1:pos + 5])[0]); pos += 5
            elif tag == 4:
                cp[i] = ("float", struct.unpack(">f", b[pos + 1:pos + 5])[0]); pos += 5
            elif tag == 5:
                cp[i] = ("long", struct.unpack(">q", b[pos + 1:pos + 9])[0]); pos += 9; i += 1
            elif tag == 6:
                cp[i] = ("double", struct.unpack(">d", b[pos + 1:pos + 9])[0]); pos += 9; i += 1
            elif tag in (7, 8, 16):
                cp[i] = ({7: "class", 8: "string", 16: "mtype"}[tag], struct.unpack(">H", b[pos + 1:pos + 3])[0]); pos += 3
            elif tag in (9, 10, 11, 12, 18):
                a, c = struct.unpack(">HH", b[pos + 1:pos + 5])
                cp[i] = ({9: "field", 10: "method", 11: "imethod", 12: "nat", 18: "indy"}[tag], a, c); pos += 5
            elif tag == 15:
                cp[i] = ("mhandle", None); pos += 4
            i += 1
        self.cp = cp
        pos += 2
        self.this = self.cls_name(struct.unpack(">H", b[pos:pos + 2])[0]); pos += 2
        sup = struct.unpack(">H", b[pos:pos + 2])[0]; pos += 2
        self.super = self.cls_name(sup) if sup else None
        ic = struct.unpack(">H", b[pos:pos + 2])[0]; pos += 2 + 2 * ic
        self.fields = []
        n = struct.unpack(">H", b[pos:pos + 2])[0]; pos += 2
        for _ in range(n):
            _, ni, di, ac = struct.unpack(">HHHH", b[pos:pos + 8]); pos += 8
            for _ in range(ac):
                pos += 6 + struct.unpack(">I", b[pos + 2:pos + 6])[0]
            self.fields.append((cp[ni][1], cp[di][1]))
        self.methods = {}
        n = struct.unpack(">H", b[pos:pos + 2])[0]; pos += 2
        for _ in range(n):
            flags, ni, di, ac = struct.unpack(">HHHH", b[pos:pos + 8]); pos += 8
            code = None
            for _ in range(ac):
                an, al = struct.unpack(">HI", b[pos:pos + 6])
                if cp[an][1] == "Code":
                    clen = struct.unpack(">I", b[pos + 10:pos + 14])[0]
                    code = b[pos + 14:pos + 14 + clen]
                pos += 6 + al
            self.methods[(cp[ni][1], cp[di][1])] = (flags, code)

    def utf(self, i):
        return self.cp[i][1]

    def cls_name(self, i):
        return self.utf(self.cp[i][1])

    def ref(self, i):
        _, ci, nat = self.cp[i]
        _, n, d = self.cp[nat]
        return self.cls_name(ci), self.utf(n), self.utf(d)


_classes = {}


def load(name):
    if name not in _classes:
        try:
            _classes[name] = ClassFile(name, jar.read(name + ".class"))
        except KeyError:
            _classes[name] = None
    return _classes[name]


# ---------------------------------------------------------------- values
class Obj:
    def __init__(self, cls):
        self.cls = cls
        self.f = {}

    def __repr__(self):
        return "Obj(%s)" % self.cls


class Ref:
    """Item / Block registry reference."""
    def __init__(self, kind, name):
        self.kind, self.name = kind, name

    def __repr__(self):
        return "%s:%s" % (self.kind, self.name)


class Stack:
    def __init__(self, ref, count=1, meta=0):
        self.ref, self.count, self.meta = ref, count, meta


class Unknown:
    def __repr__(self):
        return "?"


UNK = Unknown()
statics = {}
_clinit_done = set()
RECIPES = []
CTX = {"source": None}


def arg_count(desc):
    i, n = 1, 0
    while desc[i] != ")":
        c = desc[i]
        if c == "L":
            i = desc.index(";", i) + 1
        elif c == "[":
            while desc[i] == "[":
                i += 1
            if desc[i] == "L":
                i = desc.index(";", i) + 1
            else:
                i += 1
        else:
            i += 1
        n += 1
    return n


def ensure_clinit(cls):
    if cls in _clinit_done:
        return
    _clinit_done.add(cls)
    cf = load(cls)
    if cf and ("<clinit>", "()V") in cf.methods:
        run(cf, "<clinit>", "()V", [])


def find_method(cls, name, desc):
    while cls:
        cf = load(cls)
        if cf is None:
            return None, None
        if (name, desc) in cf.methods and cf.methods[(name, desc)][1] is not None:
            return cf, cf.methods[(name, desc)]
        cls = cf.super
    return None, None


# ---------------------------------------------------------------- recipe capture
def as_ingredient(v):
    if isinstance(v, Stack):
        return v
    if isinstance(v, Ref):
        return Stack(v, 1, 0)
    return None


def stack_json(s, wildcard_ok=True):
    d = {"id": "minecraft:" + s.ref.name, "count": s.count if isinstance(s.count, int) else 1}
    meta = s.meta if isinstance(s.meta, int) else 0
    if meta == 32767:
        d["meta"] = "*"
    elif meta:
        d["meta"] = meta
    return d


def record_shaped(out, arr):
    items = list(arr) if isinstance(arr, list) else []
    pattern = []
    i = 0
    if items and isinstance(items[0], list):  # String[] pattern
        pattern = list(items[0]); i = 1
    while i < len(items) and isinstance(items[i], str) and len(items[i]) != 1 or (i < len(items) and isinstance(items[i], str) and not isinstance(items[i], Char)):
        pattern.append(items[i]); i += 1
    key = {}
    while i + 1 < len(items):
        k, v = items[i], items[i + 1]
        ing = as_ingredient(v)
        if isinstance(k, Char) and ing:
            key[str(k)] = stack_json(ing)
        i += 2
    out_s = as_ingredient(out)
    if out_s is None or not pattern:
        return
    RECIPES.append({"type": "shaped", "output": stack_json(out_s), "pattern": pattern, "key": key, "source": dict(CTX["source"])})


def record_shapeless(out, arr):
    ings = [stack_json(as_ingredient(v)) for v in (arr if isinstance(arr, list) else []) if as_ingredient(v)]
    out_s = as_ingredient(out)
    if out_s is None or not ings:
        return
    RECIPES.append({"type": "shapeless", "output": stack_json(out_s), "ingredients": ings, "source": dict(CTX["source"])})


def record_smelting(inp, out, xp):
    i, o = as_ingredient(inp), as_ingredient(out)
    if i and o:
        RECIPES.append({"type": "smelting", "input": stack_json(i), "output": stack_json(o), "xp": xp, "source": dict(CTX["source"])})


class Char(str):
    pass


class RegName(str):
    pass


# ---------------------------------------------------------------- interpreter
def run(cf, name, desc, args, depth=0):
    flags, code = cf.methods[(name, desc)]
    if code is None or depth > 25:
        return UNK
    loc = [None] * 256
    for i, a in enumerate(args):
        loc[i] = a
    st = []
    pc = 0
    steps = 0
    while pc < len(code):
        steps += 1
        if steps > 200000:
            raise RuntimeError("too many steps in %s.%s" % (cf.name, name))
        op = code[pc]
        nxt = pc + 1
        if op == 0x00:
            pass
        elif op == 0x01:
            st.append(None)
        elif 0x02 <= op <= 0x08:
            st.append(op - 3)
        elif op in (0x09, 0x0a):
            st.append(op - 9)
        elif 0x0b <= op <= 0x0d:
            st.append(float(op - 0x0b))
        elif op in (0x0e, 0x0f):
            st.append(float(op - 0x0e))
        elif op == 0x10:
            st.append(struct.unpack(">b", code[pc + 1:pc + 2])[0]); nxt = pc + 2
        elif op == 0x11:
            st.append(struct.unpack(">h", code[pc + 1:pc + 3])[0]); nxt = pc + 3
        elif op in (0x12, 0x13, 0x14):
            idx = code[pc + 1] if op == 0x12 else struct.unpack(">H", code[pc + 1:pc + 3])[0]
            nxt = pc + (2 if op == 0x12 else 3)
            e = cf.cp[idx]
            st.append(cf.utf(e[1]) if e[0] == "string" else e[1] if e[0] in ("int", "float", "long", "double") else UNK)
        elif 0x15 <= op <= 0x19:
            st.append(loc[code[pc + 1]]); nxt = pc + 2
        elif 0x1a <= op <= 0x2d:
            st.append(loc[(op - 0x1a) % 4])
        elif 0x2e <= op <= 0x35:
            i = st.pop(); a = st.pop()
            st.append(a[i] if isinstance(a, list) and isinstance(i, int) and 0 <= i < len(a) else UNK)
        elif 0x36 <= op <= 0x3a:
            loc[code[pc + 1]] = st.pop(); nxt = pc + 2
        elif 0x3b <= op <= 0x4e:
            loc[(op - 0x3b) % 4] = st.pop()
        elif 0x4f <= op <= 0x56:
            v = st.pop(); i = st.pop(); a = st.pop()
            if isinstance(a, list) and isinstance(i, int) and 0 <= i < len(a):
                a[i] = Char(chr(v)) if op == 0x55 and isinstance(v, int) else v
        elif op == 0x57:
            st.pop()
        elif op == 0x58:
            st.pop(); st.pop() if st else None
        elif op == 0x59:
            st.append(st[-1])
        elif op == 0x5a:
            v1 = st.pop(); v2 = st.pop(); st += [v1, v2, v1]
        elif op == 0x5b:
            v1 = st.pop(); v2 = st.pop(); v3 = st.pop(); st += [v1, v3, v2, v1]
        elif op == 0x5c:
            st += st[-2:]
        elif op == 0x5f:
            st[-1], st[-2] = st[-2], st[-1]
        elif 0x78 <= op <= 0x83:  # shifts / and / or / xor (int + long variants, 2 opcodes each)
            b = st.pop(); a = st.pop()
            if isinstance(a, int) and isinstance(b, int):
                width = 64 if (op - 0x78) % 2 else 32
                sh = b & (width - 1)
                r = {0: lambda: a << sh, 1: lambda: a >> sh, 2: lambda: (a % (1 << width)) >> sh,
                     3: lambda: a & b, 4: lambda: a | b, 5: lambda: a ^ b}[(op - 0x78) // 2]()
                if width == 32:
                    r = ((r + (1 << 31)) % (1 << 32)) - (1 << 31)
                st.append(r)
            else:
                st.append(UNK)
        elif 0x60 <= op <= 0x77:
            kind = (op - 0x60) % 4
            base = (op - 0x60) // 4
            if base == 5:  # neg
                v = st.pop(); st.append(-v if isinstance(v, (int, float)) else UNK)
            else:
                b = st.pop(); a = st.pop()
                if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                    st.append(UNK)
                else:
                    try:
                        r = {0: lambda: a + b, 1: lambda: a - b, 2: lambda: a * b,
                             3: lambda: (int(a / b) if kind < 2 else a / b), 4: lambda: (a % b),
                             6: lambda: a << (int(b) & 31), 7: lambda: a >> (int(b) & 31), 8: lambda: (int(a) % (1 << 32)) >> (int(b) & 31),
                             9: lambda: a & b, 10: lambda: a | b, 11: lambda: a ^ b}[base]()
                    except Exception:
                        r = UNK
                    st.append(r)
        elif op == 0x84:
            loc[code[pc + 1]] = (loc[code[pc + 1]] or 0) + struct.unpack(">b", code[pc + 2:pc + 3])[0]; nxt = pc + 3
        elif 0x85 <= op <= 0x93:
            v = st.pop()
            if isinstance(v, (int, float)):
                v = int(v) if op in (0x88, 0x8b, 0x8e, 0x91, 0x92, 0x93) else float(v) if op in (0x86, 0x87, 0x89, 0x8a, 0x8c, 0x8d) else v
                if op == 0x91:
                    v = ((v + 128) % 256) - 128
            st.append(v)
        elif 0x94 <= op <= 0x98:
            b = st.pop(); a = st.pop()
            st.append((a > b) - (a < b) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else 0)
        elif 0x99 <= op <= 0x9e or op in (0xc6, 0xc7):
            v = st.pop()
            off = struct.unpack(">h", code[pc + 1:pc + 3])[0]
            if op in (0xc6, 0xc7):
                cond = (v is None) if op == 0xc6 else (v is not None)
            else:
                v = v if isinstance(v, (int, float)) else 0
                cond = {0x99: v == 0, 0x9a: v != 0, 0x9b: v < 0, 0x9c: v >= 0, 0x9d: v > 0, 0x9e: v <= 0}[op]
            nxt = pc + off if cond else pc + 3
        elif 0x9f <= op <= 0xa6:
            b = st.pop(); a = st.pop()
            off = struct.unpack(">h", code[pc + 1:pc + 3])[0]
            if op >= 0xa5:
                cond = (a is b) if op == 0xa5 else (a is not b)
            else:
                a = a if isinstance(a, (int, float)) else 0
                b = b if isinstance(b, (int, float)) else 0
                cond = {0x9f: a == b, 0xa0: a != b, 0xa1: a < b, 0xa2: a >= b, 0xa3: a > b, 0xa4: a <= b}[op]
            nxt = pc + off if cond else pc + 3
        elif op == 0xa7:
            nxt = pc + struct.unpack(">h", code[pc + 1:pc + 3])[0]
        elif op == 0xaa:
            p = (pc + 4) & ~3
            dflt, lo, hi = struct.unpack(">iii", code[p:p + 12])
            v = st.pop()
            if isinstance(v, int) and lo <= v <= hi:
                nxt = pc + struct.unpack(">i", code[p + 12 + 4 * (v - lo):p + 16 + 4 * (v - lo)])[0]
            else:
                nxt = pc + dflt
        elif op == 0xab:
            p = (pc + 4) & ~3
            dflt, npairs = struct.unpack(">ii", code[p:p + 8])
            v = st.pop(); nxt = pc + dflt
            for k in range(npairs):
                mk, mo = struct.unpack(">ii", code[p + 8 + 8 * k:p + 16 + 8 * k])
                if mk == v:
                    nxt = pc + mo
        elif 0xac <= op <= 0xb0:
            return st.pop()
        elif op == 0xb1:
            return None
        elif op in (0xb2, 0xb3):
            cls, fname, fdesc = cf.ref(struct.unpack(">H", code[pc + 1:pc + 3])[0]); nxt = pc + 3
            if op == 0xb3:
                v = st.pop()
                if isinstance(v, RegName):
                    v = Ref("item" if fdesc == "L%s;" % ITEM else "block" if fdesc == "L%s;" % BLOCK else "obj", str(v))
                statics[(cls, fname)] = v
            else:
                if (cls, fname) not in statics:
                    ensure_clinit(cls)
                st.append(statics.get((cls, fname), UNK))
        elif op in (0xb4, 0xb5):
            cls, fname, fdesc = cf.ref(struct.unpack(">H", code[pc + 1:pc + 3])[0]); nxt = pc + 3
            if op == 0xb5:
                v = st.pop(); o = st.pop()
                if isinstance(o, Obj):
                    o.f[fname] = v
            else:
                o = st.pop()
                st.append(o.f.get(fname, UNK) if isinstance(o, Obj) else UNK)
        elif 0xb6 <= op <= 0xb9:
            cls, mname, mdesc = cf.ref(struct.unpack(">H", code[pc + 1:pc + 3])[0])
            nxt = pc + (5 if op == 0xb9 else 3)
            n = arg_count(mdesc)
            margs = [st.pop() for _ in range(n)][::-1]
            this = st.pop() if op != 0xb8 else None
            r = invoke(op, cls, mname, mdesc, this, margs, depth)
            if not mdesc.endswith(")V"):
                st.append(r)
        elif op == 0xbb:
            cls = cf.cls_name(struct.unpack(">H", code[pc + 1:pc + 3])[0]); nxt = pc + 3
            st.append(Obj(cls))
        elif op == 0xbc:
            n = st.pop(); st.append([0] * n if isinstance(n, int) else []); nxt = pc + 2
        elif op == 0xbd:
            n = st.pop(); st.append([None] * n if isinstance(n, int) else []); nxt = pc + 3
        elif op == 0xbe:
            a = st.pop(); st.append(len(a) if isinstance(a, list) else 0)
        elif op == 0xbf:
            return UNK
        elif op == 0xc0:
            nxt = pc + 3
        elif op == 0xc1:
            st.pop(); st.append(0); nxt = pc + 3
        elif op in (0xc2, 0xc3):
            st.pop()
        elif op == 0xc5:
            dims = code[pc + 3]
            sizes = [st.pop() for _ in range(dims)][::-1]

            def mk(s):
                return [mk(s[1:]) if len(s) > 1 else None for _ in range(s[0] if isinstance(s[0], int) else 0)]
            st.append(mk(sizes)); nxt = pc + 4
        elif op == 0xc4:
            sub = code[pc + 1]
            idx = struct.unpack(">H", code[pc + 2:pc + 4])[0]
            if sub == 0x84:
                loc[idx] = (loc[idx] or 0) + struct.unpack(">h", code[pc + 4:pc + 6])[0]; nxt = pc + 6
            elif 0x15 <= sub <= 0x19:
                st.append(loc[idx]); nxt = pc + 4
            else:
                loc[idx] = st.pop(); nxt = pc + 4
        else:
            raise RuntimeError("opcode 0x%02x not handled in %s.%s" % (op, cf.name, name))
        pc = nxt
    return None


CM_CLASS = None   # CraftingManager obf name
FR_CLASS = None   # FurnaceRecipes obf name


def invoke(op, cls, mname, mdesc, this, args, depth):
    # ---- recipe sinks
    if cls == CM_CLASS and mdesc.startswith("(L%s;[Ljava/lang/Object;)" % ITEMSTACK):
        (record_shapeless if mdesc.endswith(")V") else record_shaped)(args[0], args[1])
        return UNK
    if cls == FR_CLASS and len(args) == 3 and mdesc.endswith("F)V"):
        record_smelting(args[0], args[1], args[2])
        return None
    # ---- JDK helpers
    if cls == "java/lang/Character" and mname == "valueOf":
        return Char(chr(args[0])) if isinstance(args[0], int) else args[0]
    if cls in ("java/lang/Integer", "java/lang/Float", "java/lang/Double", "java/lang/Short", "java/lang/Byte") and mname == "valueOf":
        return args[0]
    if cls.startswith("java/") or cls.startswith("com/") or cls.startswith("org/"):
        return UNK
    # ---- registry lookups: Item.itemRegistry.getObject("name") (typed later by putstatic)
    if op in (0xb6, 0xb9) and len(args) == 1 and isinstance(args[0], str) and mdesc.endswith(")Ljava/lang/Object;"):
        return RegName(args[0])
    # ---- registry lookups: Items.<clinit> / Blocks.<clinit> call  getRegisteredItem("name") / getBlock("name")
    if op == 0xb8 and len(args) == 1 and isinstance(args[0], str):
        if mdesc.endswith(")L%s;" % ITEM):
            return Ref("item", args[0])
        if mdesc.endswith(")L%s;" % BLOCK):
            return Ref("block", args[0])
    # Item.getItemFromBlock(block) / Block.getBlockFromItem(item)
    if op == 0xb8 and len(args) == 1 and isinstance(args[0], Ref) and (mdesc.endswith(")L%s;" % ITEM) or mdesc.endswith(")L%s;" % BLOCK)):
        return args[0]
    # ItemStack constructor
    if cls == ITEMSTACK and mname == "<init>" and isinstance(this, Obj):
        if args and isinstance(args[0], Ref):
            s = Stack(args[0], args[1] if len(args) > 1 else 1, args[2] if len(args) > 2 else 0)
            this.f["__stack"] = s
            this.__class__ = StackObj
            this.stack = s
        return None
    # generic: interpret jar code
    target = cls
    if op in (0xb6, 0xb9) and isinstance(this, Obj):
        target = this.cls
    cf2, m = find_method(target, mname, mdesc)
    if cf2 is None:
        return UNK
    flags, code = m
    if code is None:
        return UNK
    if op == 0xb8:
        ensure_clinit(cf2.this)
        return run(cf2, mname, mdesc, list(args), depth + 1)
    return run(cf2, mname, mdesc, [this] + list(args), depth + 1)


class StackObj(Obj):
    pass


def as_ingredient(v):  # noqa: F811  (handles ItemStack objects too)
    if isinstance(v, StackObj):
        return v.stack
    if isinstance(v, Stack):
        return v
    if isinstance(v, Ref):
        return Stack(v, 1, 0)
    return None


def main():
    global CM_CLASS, FR_CLASS
    names = [n[:-6] for n in jar.namelist() if n.endswith(".class") and "/" not in n]
    for n in names:
        cf = load(n)
        if cf is None:
            continue
        descs = {d for (_, d) in cf.methods}
        if any(d.startswith("(L%s;[Ljava/lang/Object;)" % ITEMSTACK) for d in descs) and ("<init>", "()V") in cf.methods and CM_CLASS is None:
            if any(d == "(L%s;[Ljava/lang/Object;)V" % ITEMSTACK for d in descs):
                CM_CLASS = n
        if any(d == "(L%s;L%s;F)V" % (BLOCK, ITEMSTACK) for d in descs):
            FR_CLASS = n
    print("CraftingManager =", CM_CLASS, "FurnaceRecipes =", FR_CLASS)
    for cls in (CM_CLASS, FR_CLASS):
        CTX["source"] = {"mod": "minecraft-1.7.10", "file": cls + ".class", "line": 0, "method": "<init>"}
        o = StackObj(cls) if False else Obj(cls)
        ensure_clinit(cls)
        run(load(cls), "<init>", "()V", [o])
    # map Ref kinds to registry names that exist
    vreg = json.load(open(VREG, encoding="utf-8"))
    bad = [r for r in RECIPES if any(i["id"][10:] not in vreg["item"] and i["id"][10:] not in vreg["block"]
                                     for i in [r["output"]] + list(r.get("key", {}).values()) + r.get("ingredients", []) + ([r["input"]] if "input" in r else []))]
    for i, r in enumerate(RECIPES):
        r["source"]["line"] = i
    json.dump({"recipes": RECIPES}, open(OUT, "w", encoding="utf-8"), indent=1)
    from collections import Counter
    print("recipes", len(RECIPES), Counter(r["type"] for r in RECIPES), "with unknown ids", len(bad))


if __name__ == "__main__":
    main()
