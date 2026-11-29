"""Static extractor of crafting recipes from decompiled Forge 1.7.10 mod sources.

Usage: python -I extract_recipes.py <project_root> <out_json> [vanilla_map_json]
"""
import json
import os
import re
import sys
from collections import Counter

ROOT = sys.argv[1]
OUT = sys.argv[2]
VANILLA = {}
if len(sys.argv) > 3 and os.path.exists(sys.argv[3]):
    with open(sys.argv[3], encoding="utf-8") as fh:
        VANILLA = json.load(fh)

WILDCARD = 32767
# StorageDrawers ConfigManager defaults ("recipeOutput")
DRAWER_RECIPE_OUTPUT = {"fulldrawers1": 1, "fulldrawers2": 2, "fulldrawers4": 4, "halfdrawers2": 2, "halfdrawers4": 4,
                        "compdrawers": 1, "trim": 4}
# lengths of vanilla arrays used as loop bounds in mod code
KNOWN_ARRAY_LEN = {"BlockWood.field_150096_a": 6, "ItemDye.field_150923_a": 16, "ItemDye.field_150921_b": 16}

# Pillage effect blocks: recipes are registered in <EffectClass>.registerRecipes(Block block),
# and the block is assigned in PPRegisterer as  BlocksRegister.X = PPBlocks.addEffectBlock(new EffectClass());
EFFECT_BLOCKS = {}
_pps = sorted(__import__("glob").glob(os.path.join(ROOT, "PalaMod-*", "src", "fr", "paladium", "palamod", "modules", "pillage", "registerer", "PPRegisterer.java")))
_pp = _pps[-1] if _pps else ""
if _pp and os.path.exists(_pp):
    with open(_pp, encoding="utf-8", errors="replace") as _fh:
        _ppsrc = _fh.read()
    for _m in re.finditer(r"(?:\w+\.)*BlocksRegister\.(\w+)\s*=\s*(?:\([\w.]+\))?PPBlocks\.addEffectBlock\(\s*new\s+(\w+)\(", _ppsrc):
        EFFECT_BLOCKS[_m.group(2)] = "palamod.api.BlocksRegister." + _m.group(1)

# ---------------------------------------------------------------- call kinds
CALLS = [
    # (regex of the callee text, kind)
    (r"GameRegistry\.addRecipe\(", "gr_addRecipe"),
    (r"\brecipes\.add\((?=\s*new\s+Shape)", "gr_addRecipe"),
    (r"GameRegistry\.addShapedRecipe\(", "shaped"),
    (r"GameRegistry\.addShapelessRecipe\(", "shapeless"),
    (r"GameRegistry\.addSmelting\(", "smelting"),
    (r"FurnaceRecipes\.func_77602_a\(\)\.func_151394_a\(", "smelting"),
    (r"FurnaceRecipes\.func_77602_a\(\)\.func_151396_a\(", "smelting"),
    (r"FurnaceRecipes\.func_77602_a\(\)\.func_151393_a\(", "smelting"),
    (r"RecipesRegister\.shaped\(", "shaped"),
    (r"RecipesRegister\.shapeless\(", "shapeless"),
    (r"RecipesRegister\.smelting\(", "smelting"),
    (r"(?<![\w.])ModRecipes\.addShapedRecipe\(", "shaped_ore"),
    (r"(?<![\w.])ModRecipes\.addShapelessRecipe\(", "shapeless_ore"),
    (r"PaladiumMachineRecipies\.add\(", "paladium_machine"),
    (r"GrinderRecipe\.getManager\(\)\.add\(", "grinder"),
    (r"GrinderRecipe\.getManager\(\)\.addUpgrade\(", "grinder_upgrade"),
    (r"AlchemyCreatorPotionRecipies\.getManager\(\)\.add\(", "alchemy_creator_potion"),
    (r"AlchemyCreatorArrowRecipies\.getManager\(\)\.add\(", "alchemy_creator_arrow"),
    (r"BowMachineRecipies\.instance\.addRecipie\(", "bow_machine"),
    (r"AutoCrafterManager\.register\(", "auto_crafter"),
    (r"RecipesDefault\.addRecipe\(", "customnpcs_carpentry"),
    (r"cauldronController\.addRecipe\(", "cauldron"),
    (r"(?<![\w.])(?:ModRecipes\.)?removeFirstRecipeFor\(", "remove_first"),
]
CALL_RE = re.compile("|".join("(?P<k%d>%s)" % (i, c[0]) for i, c in enumerate(CALLS)))

# Definition sites of the wrappers themselves must not be extracted.
DEFINITION_FILES = {
    "RecipesRegister.java", "PaladiumMachineRecipies.java", "GrinderRecipe.java",
    "AlchemyCreatorPotionRecipies.java", "AlchemyCreatorArrowRecipies.java",
    "BowMachineRecipies.java", "AutoCrafterManager.java", "RecipesDefault.java",
}


# ---------------------------------------------------------------- lexing helpers
def strip_comments(src):
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in "\"'":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1]); i = j + 1
        elif src.startswith("//", i):
            j = src.find("\n", i); j = n if j < 0 else j
            out.append(" " * (j - i)); i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2); j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", src[i:j])); i = j
        else:
            out.append(c); i += 1
    return "".join(out)


def match_paren(src, start):
    """start = index just after '(' ; returns index of matching ')'."""
    depth, i, n = 1, start, len(src)
    while i < n:
        c = src[i]
        if c in "\"'":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            i = j + 1; continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def split_args(s):
    args, depth, cur, i, n = [], 0, [], 0, len(s)
    while i < n:
        c = s[i]
        if c in "\"'":
            j = i + 1
            while j < n and s[j] != c:
                j += 2 if s[j] == "\\" else 1
            cur.append(s[i:j + 1]); i = j + 1; continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "," and depth == 0:
            args.append("".join(cur).strip()); cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        args.append("".join(cur).strip())
    return args


CAST_RE = re.compile(r"^\(\s*[A-Za-z_][\w.$]*(?:<[^()]*>)?(?:\[\])*\s*\)\s*(?=[\w(\"'])")


def strip_casts(e):
    e = e.strip()
    while True:
        m = CAST_RE.match(e)
        if not m:
            break
        e = e[m.end():].strip()
    # fully wrapped parentheses
    while e.startswith("(") and match_paren(e, 1) == len(e) - 1:
        e = e[1:-1].strip()
    return e


# ---------------------------------------------------------------- per-file context
class FileCtx:
    def __init__(self, path, src):
        self.path = path
        self.src = src
        self.imports = {}
        pkg = re.search(r"^package\s+([\w.]+);", src, re.M)
        self.package = pkg.group(1) if pkg else ""
        for m in re.finditer(r"^import\s+(?:static\s+)?([\w.]+)\s*;", src, re.M):
            fqn = m.group(1)
            self.imports[fqn.rsplit(".", 1)[-1]] = fqn
        self.static_imports = [m.group(1) for m in re.finditer(r"^import\s+static\s+([\w.]+)\s*;", src, re.M)]
        # simple local / field assignments: Type name = expr;
        self.params = {}
        cls = os.path.basename(path)[:-5]
        if cls in EFFECT_BLOCKS and re.search(r"registerRecipes\(Block block\)", src):
            self.params["block"] = {"id": EFFECT_BLOCKS[cls], "via": "registerRecipes(block)"}
        # class-level static fields and String constants
        self.static_fields = set(re.findall(r"\bstatic\s+(?:final\s+)?[\w.<>\[\]]+\s+([A-Za-z_]\w*)\s*[;=]", src))
        self.string_consts = {m.group(1): json.loads(m.group(2)) for m in re.finditer(
            r"\bstatic\s+final\s+String\s+(\w+)\s*=\s*(\"(?:[^\"\\]|\\.)*\")\s*;", src)}
        self.assigns = []
        for m in re.finditer(r"(?:[\w.<>\[\]]+\s+)?\b([a-z]\w*)\s*=\s*([^;=][^;]*);", src):
            self.assigns.append((m.start(), m.group(1), m.group(2)))

    def local_value(self, name, pos):
        best = None
        for p, n, v in self.assigns:
            if n == name and p < pos:
                best = v
        return best


SHORT_PREFIXES = ["fr.paladium.", "fr.welsymc.", "com.jaquadro.minecraft.", "noppes.", "cpw.mods.", "com.github.abrarsyed."]


def shorten(fqn):
    for p in SHORT_PREFIXES:
        if fqn.startswith(p):
            return fqn[len(p):]
    return fqn


def resolve_ref(chain, ctx):
    """chain like 'ItemsRegister.PALADIUM_INGOT' or FQN. Returns dict."""
    chain = re.sub(r"\.get\(\)$", "", chain)
    m = re.match(r"^(?:net\.minecraft\.init\.)?(Items|Blocks)\.(field_\w+)$", chain)
    if m and (m.group(1) not in ctx.imports or ctx.imports[m.group(1)].startswith("net.minecraft.init")):
        srg = m.group(2)
        name = VANILLA.get(m.group(1), {}).get(srg)
        r = {"id": "minecraft:" + name if name else "minecraft:?" + srg, "srg": m.group(1) + "." + srg}
        if not name:
            r["unmapped"] = True
        return r
    parts = chain.split(".")
    if parts[0] in ctx.imports:
        fqn = ctx.imports[parts[0]] + ("." + ".".join(parts[1:]) if len(parts) > 1 else "")
    elif parts[0][:1].islower() and len(parts) > 2:
        fqn = chain  # already fully qualified
    elif parts[0][:1].isupper() and len(parts) >= 2:
        fqn = ctx.package + "." + chain  # same-package class
    else:
        fqn = None
    if fqn:
        return {"id": shorten(fqn)}
    return None


# ---------------------------------------------------------------- evaluator
class Ev:
    def __init__(self, ctx, pos):
        self.ctx = ctx
        self.pos = pos
        self.issues = []

    def num(self, e):
        e = strip_casts(e)
        if re.fullmatch(r"-?\d+", e):
            return int(e)
        if re.fullmatch(r"-?[\d.]+[fFdD]?", e):
            return float(e.rstrip("fFdD"))
        if e.endswith("WILDCARD_VALUE") or e == "Short.MAX_VALUE":
            return WILDCARD
        if re.fullmatch(r"[\d\s+\-*()]+", e):
            try:
                return int(eval(e, {"__builtins__": {}}, {}))  # digits and + - * only
            except Exception:
                pass
        m = re.fullmatch(r"([\w.]+)\.([A-Z][A-Z0-9_]*)\.ordinal\(\)", e)
        if m:
            o = enum_ordinal(m.group(1), m.group(2), self.ctx)
            if o is not None:
                return o
        m = re.fullmatch(r'(?:\w+\.)*getBlockRecipeOutput\("(\w+)"\)', e)
        if m and m.group(1) in DRAWER_RECIPE_OUTPUT:
            return DRAWER_RECIPE_OUTPUT[m.group(1)]
        self.issues.append("non-literal number: " + e)
        return {"expr": e}

    def __call__(self, e, depth=0):
        e = strip_casts(e)
        if depth > 6:
            return {"expr": e}
        # string / char
        if re.fullmatch(r'"(?:[^"\\]|\\.)*"', e):
            return {"str": json.loads(e)}
        m = re.fullmatch(r"Character\.valueOf\('(.)'\)|'(.)'", e)
        if m:
            return {"char": m.group(1) or m.group(2)}
        if re.fullmatch(r"-?[\d.]+[fFdDL]?", e):
            return self.num(e)
        if e in ("true", "false"):
            return e == "true"
        if e == "null":
            return None
        # arrays
        m = re.match(r"^new\s+[\w.]+\s*\[\s*\]\s*\{", e)
        if m and e.endswith("}"):
            inner = e[m.end():-1]
            return {"array": [self(a, depth + 1) for a in split_args(inner)]}
        # new X(args)
        m = re.match(r"^new\s+([\w.]+)\s*\(", e)
        if m and match_paren(e, m.end()) == len(e) - 1:
            cls = m.group(1).rsplit(".", 1)[-1]
            args = split_args(e[m.end():-1])
            if cls == "ItemStack":
                base = self(args[0], depth + 1)
                st = dict(base) if isinstance(base, dict) else {"expr": args[0]}
                st.pop("count", None); st.pop("meta", None)
                st["count"] = self.num(args[1]) if len(args) > 1 else 1
                if len(args) > 2:
                    meta = self.num(args[2])
                    st["meta"] = "*" if meta == WILDCARD else meta
                return st
            return {"new": shorten(self.ctx.imports.get(cls, cls)), "args": [self(a, depth + 1) for a in args]}
        # Item.getItemFromBlock / Item.getItemById-ish wrappers
        m = re.fullmatch(r"Item\.func_150898_a\((.*)\)", e, re.S)
        if m:
            return self(m.group(1), depth + 1)
        m = re.fullmatch(r"(?:Block\.func_149634_a)\((.*)\)", e, re.S)
        if m:
            return self(m.group(1), depth + 1)
        m = re.fullmatch(r'ItemReference\.of\("([^"]*)"\)\.(?:get|stack)\(\)', strip_casts_inner(e))
        if m:
            return {"id": m.group(1)}
        m = re.fullmatch(r'GameRegistry\.findItem\("([^"]*)",\s*"([^"]*)"\)', strip_casts_inner(e))
        if m:
            return {"id": m.group(1) + ":" + m.group(2)}
        m = re.fullmatch(r'GameRegistry\.find(?:Item|Block)\(\(String\)"([^"]*)",\s*\(String\)"([^"]*)"\)', e)
        if m:
            return {"id": m.group(1) + ":" + m.group(2)}
        # dotted reference chain
        m = re.fullmatch(r"([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*\[\s*(\d+)\s*\]", e)
        if m:
            base = self(m.group(1), depth + 1)
            if isinstance(base, dict) and "id" in base:
                return {"id": base["id"] + "[%s]" % m.group(2)}
        if "." not in e and e in self.ctx.string_consts:
            return {"str": self.ctx.string_consts[e]}
        if "." not in e and e in self.ctx.static_fields and e not in self.ctx.params:
            return {"id": shorten(self.ctx.package + "." + os.path.basename(self.ctx.path)[:-5] + "." + e)}
        if re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*(?:\.get\(\))?", e):
            if "." not in e and e[:1].islower():
                if e in self.ctx.params:
                    return dict(self.ctx.params[e])
                v = self.ctx.local_value(e, self.pos)
                if v is not None and v.strip() != e:
                    r = self(v, depth + 1)
                    if isinstance(r, dict):
                        r = dict(r); r.setdefault("via", e)
                    return r
                self.issues.append("unresolved variable: " + e)
                return {"expr": e}
            if "." not in e and e[:1].isupper():
                # static import or constant in same class
                for si in self.ctx.static_imports:
                    if si.endswith("." + e):
                        return {"id": shorten(si)}
                return {"id": shorten(self.ctx.package + "." + os.path.basename(self.ctx.path)[:-5] + "." + e)}
            r = resolve_ref(e, self.ctx)
            if r:
                return r
        if "[" in e:
            self.issues.append("dynamic (array/loop) expression: " + e)
        else:
            self.issues.append("unresolved expression: " + e)
        return {"expr": e}


def strip_casts_inner(e):
    return re.sub(r"\(String\)", "", e)


def flatten_varargs(vals):
    out = []
    for v in vals:
        if isinstance(v, dict) and "array" in v:
            out.extend(v["array"])
        else:
            out.append(v)
    return out


def ingredient(v):
    """Normalize an ingredient value."""
    if isinstance(v, dict) and "str" in v:
        return {"ore": v["str"]}
    if isinstance(v, dict) and "id" in v and "count" not in v:
        v = dict(v); v["count"] = 1
    return v


def build_shaped(out, rest):
    rest = flatten_varargs(rest)
    mirrored = None
    if rest and isinstance(rest[0], bool):
        mirrored = rest.pop(0)
    pattern = []
    while rest and isinstance(rest[0], dict) and "str" in rest[0]:
        pattern.append(rest.pop(0)["str"])
    if rest and isinstance(rest[0], dict) and "array" in rest[0]:
        pattern = [x["str"] for x in rest.pop(0)["array"]]
    key, issues = {}, []
    while rest:
        k = rest.pop(0)
        if not (isinstance(k, dict) and "char" in k):
            issues.append("bad key entry: %r" % (k,)); break
        if not rest:
            issues.append("missing ingredient for key " + k["char"]); break
        key[k["char"]] = ingredient(rest.pop(0))
    r = {"output": out, "pattern": pattern, "key": key}
    if mirrored is not None:
        r["mirrored"] = mirrored
    return r, issues


def build_shapeless(out, rest):
    return {"output": out, "ingredients": [ingredient(x) for x in flatten_varargs(rest)]}, []


# ---------------------------------------------------------------- recipe builders
def enclosing_method(src, pos):
    best = None
    for m in re.finditer(r"(?:public|private|protected|static)[\w\s<>\[\],]*\s(\w+)\s*\([^;{)]*\)\s*(?:throws [\w., ]+)?\{", src[:pos]):
        best = m.group(1)
    return best


def guard_conditions(src, pos, method_start):
    """Collect 'if (...)' / 'for (...)' headers whose block still encloses pos (approximate)."""
    region = src[method_start:pos]
    stack = []
    pending = None
    toks = list(re.finditer(r"\b(if|for|while)\s*\(|\belse\b|[{};]", region))
    for m in toks:
        t = m.group(0)
        if t.startswith(("if", "for", "while")) and m.group(1):
            close = match_paren(region, m.end())
            if close < 0:
                continue
            pending = (m.group(1), " ".join(region[m.end():close].split()))
        elif t == "else":
            pending = ("else", "")
        elif t == "{":
            stack.append(pending)
            pending = None
        elif t == "}":
            if stack:
                stack.pop()
        elif t == ";":
            pass
    return [{"type": s[0], "cond": s[1]} if s[1] else {"type": s[0]} for s in stack if s]


def process(kind, args, ev):
    issues = []
    rtype = kind
    data = {}
    vals = [ev(a) for a in args]
    if kind == "gr_addRecipe":
        if len(args) == 1:
            v = vals[0]
            if isinstance(v, dict) and "new" in v:
                cls = v["new"].rsplit(".", 1)[-1]
                inner = v["args"]
                if cls.endswith("ShapedOreRecipe"):
                    rtype = "shaped_ore"; data, issues = build_shaped(inner[0], inner[1:])
                    if cls != "ShapedOreRecipe":
                        data["recipe_class"] = v["new"]
                elif cls == "ShapelessOreRecipe":
                    rtype = "shapeless_ore"; data, issues = build_shapeless(inner[0], inner[1:])
                elif cls == "ShapedRecipes":
                    rtype = "shaped"; data = {"width": inner[0], "height": inner[1], "grid": inner[2].get("array") if isinstance(inner[2], dict) else inner[2], "output": inner[3]}
                elif cls == "ShapelessRecipes":
                    rtype = "shapeless"; data = {"output": inner[0], "ingredients": inner[1]}
                else:
                    rtype = "custom"; data = {"recipe_class": v["new"], "constructor_args": inner}
            else:
                # e.g. EndiumGauntletRecipe.toRecipe(out, pattern...) or variable holding a custom IRecipe
                m = re.match(r"^([\w.]+)\.toRecipe\(", strip_casts(args[0]))
                if m:
                    rtype = "custom_shaped"
                    ev.issues.clear()
                    inner = [ev(a) for a in split_args(strip_casts(args[0])[m.end():-1])]
                    data, issues = build_shaped(inner[0], inner[1:])
                    data["recipe_class"] = shorten(ev.ctx.imports.get(m.group(1), m.group(1)))
                else:
                    rtype = "custom"
                    data = {"recipe": v}
                    var = strip_casts(args[0])
                    tm = re.search(r"\b([A-Z]\w*)\s+" + re.escape(var) + r"\s*=", ev.ctx.src)
                    if tm:
                        data["recipe_class"] = shorten(ev.ctx.imports.get(tm.group(1), ev.ctx.package + "." + tm.group(1)))
                    issues.append("custom IRecipe: ingredients defined in its own class")
        else:
            rtype = "shaped"; data, issues = build_shaped(vals[0], vals[1:])
    elif kind in ("shaped", "shaped_ore"):
        data, issues = build_shaped(vals[0], vals[1:])
    elif kind in ("shapeless", "shapeless_ore"):
        data, issues = build_shapeless(vals[0], vals[1:])
    elif kind == "smelting":
        rtype = "smelting"
        data = {"input": ingredient(vals[0]), "output": vals[1], "xp": vals[2] if len(vals) > 2 else None}
    elif kind == "paladium_machine":
        data = {"inputs": [ingredient(x) for x in vals[:5]], "output": vals[5]}
        if len(vals) != 6:
            issues.append("unexpected arg count %d" % len(vals))
    elif kind == "grinder":
        data = {"inputs": [ingredient(vals[0]), ingredient(vals[1])], "output": vals[2], "paladium_amount": vals[3]}
    elif kind == "grinder_upgrade":
        data = {"tool": vals[0], "upgrade": vals[1], "upgrade_type": vals[2]}
    elif kind in ("alchemy_creator_potion", "alchemy_creator_arrow"):
        data = {"inputs": [ingredient(x) for x in vals[:4]], "output": vals[4]}
    elif kind == "remove_first":
        data = {"target": vals[0]}
    elif kind == "cauldron":
        data = {"inputs": [ingredient(x) for x in vals[1:]], "output": vals[0]}
    elif kind == "bow_machine":
        data = {"modifier_item": vals[0], "modifier_type": vals[1]}
    elif kind == "auto_crafter":
        v = vals[0]
        if isinstance(v, dict) and "new" in v:
            a = v["args"]
            data = {"recipe_id": a[0].get("str") if isinstance(a[0], dict) else a[0], "output": a[1],
                    "resource_options": [[ingredient(y) for y in s["args"]] if isinstance(s, dict) and "args" in s else s for s in a[2:]]}
        else:
            data = {"recipe": v}
    elif kind == "customnpcs_carpentry":
        name = vals[0].get("str") if isinstance(vals[0], dict) else vals[0]
        shaped, issues = build_shaped(vals[1], vals[3:])
        data = {"name": name, "global": vals[2], **shaped}
    for x in (data.get("output"),):
        if isinstance(x, dict) and "id" in x and "count" not in x:
            x["count"] = 1
    return rtype, data, issues


def mod_of(rel):
    return rel.split(os.sep)[0]


def enum_ordinal(owner, const, ctx):
    fqn = ctx.imports.get(owner.split(".")[0])
    if not fqn:
        return None
    for mod in os.listdir(ROOT):
        cand = os.path.join(ROOT, mod, "src", *fqn.split(".")) + ".java"
        if os.path.exists(cand):
            src = strip_comments(open(cand, encoding="utf-8", errors="replace").read())
            m = re.search(r"\benum\s+" + re.escape(owner.split(".")[-1]) + r"\b[^{]*\{(.*?);", src, re.S)
            if not m:
                return None
            consts = re.findall(r"(?:^|,)\s*([A-Z][A-Z0-9_]*)\s*(?:\(|,|$)", m.group(1).strip())
            return consts.index(const) if const in consts else None
    return None


def loop_bound(expr, ctx, depth=0):
    """Evaluate a loop bound: literal, known vanilla array length, or `Owner.arr.length` of `new T[expr]`."""
    expr = expr.strip()
    if re.fullmatch(r"\d+", expr):
        return int(expr)
    m = re.fullmatch(r"(.+?)\s*([+-])\s*(\d+)", expr)
    if m:
        b = loop_bound(m.group(1), ctx, depth + 1)
        return None if b is None else (b + int(m.group(3)) if m.group(2) == "+" else b - int(m.group(3)))
    m = re.fullmatch(r"([\w.]+)\.length", expr)
    if not m or depth > 4:
        return None
    ref = m.group(1)
    if ref in KNOWN_ARRAY_LEN:
        return KNOWN_ARRAY_LEN[ref]
    owner, field = ref.rsplit(".", 1) if "." in ref else (None, ref)
    path = None
    if owner and owner in ctx.imports:
        fqn = ctx.imports[owner]
        for mod in os.listdir(ROOT):
            cand = os.path.join(ROOT, mod, "src", *fqn.split(".")) + ".java"
            if os.path.exists(cand):
                path = cand
                break
    src = ctx.src if path is None else strip_comments(open(path, encoding="utf-8", errors="replace").read())
    am = re.search(r"\b" + re.escape(field) + r"\s*=\s*new\s+[\w.]+\s*\[\s*([^\]]+)\]", src)
    if am:
        return loop_bound(am.group(1), ctx, depth + 1)
    am = re.search(r"\b" + re.escape(field) + r"\s*=\s*(?:new\s+[\w.]+\s*\[\s*\]\s*)?\{([^{}]*)\}", src)
    if am:
        return len(split_args(am.group(1)))
    return None


def main():
    recipes = []
    mod_dirs = [d for d in sorted(os.listdir(ROOT)) if os.path.isdir(os.path.join(ROOT, d, "src"))]
    for mod in mod_dirs:
        for dp, _, files in os.walk(os.path.join(ROOT, mod, "src")):
            for f in files:
                if not f.endswith(".java"):
                    continue
                path = os.path.join(dp, f)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    raw = fh.read()
                if not CALL_RE.search(raw):
                    continue
                src = strip_comments(raw)
                ctx = FileCtx(path, src)
                for m in CALL_RE.finditer(src):
                    kind = CALLS[int(m.lastgroup[1:])][1]
                    if f in DEFINITION_FILES and kind not in ("customnpcs_carpentry",) and f != "AutoCrafterManager.java":
                        # skip wrapper definitions (RecipesRegister internals etc.)
                        continue
                    if f == "RecipesDefault.java" and kind != "customnpcs_carpentry":
                        continue
                    # skip method declarations ("public static void addShapedRecipe(")
                    line_start = src.rfind("\n", 0, m.start()) + 1
                    prefix = src[line_start:m.start()]
                    if re.search(r"\b(void|static|public|private)\s+[\w.<>]*\s*$", prefix):
                        continue
                    close = match_paren(src, m.end())
                    if close < 0:
                        continue
                    if kind == "remove_first" and "void removeFirstRecipeFor" in src[max(0, m.start() - 60):m.start() + 30]:
                        continue
                    call_text = src[m.end():close]
                    if not split_args(call_text):
                        continue
                    line = src.count("\n", 0, m.start()) + 1
                    method = enclosing_method(src, m.start())
                    mstart = 0
                    if method:
                        mm = list(re.finditer(r"\s" + re.escape(method) + r"\s*\([^;{)]*\)\s*(?:throws [\w., ]+)?\{", src[:m.start()]))
                        mstart = mm[-1].end() if mm else 0
                    conds = guard_conditions(src, m.start(), mstart)
                    # unroll the innermost simple counting loop:  for (int i = 0; i < N; ++i)
                    variants = [(None, None, call_text)]
                    loops = [c for c in conds if c["type"] == "for"]
                    if loops:
                        lm = re.fullmatch(r"(?:int\s+)?(\w+)\s*=\s*(\d+)\s*;\s*\1\s*<\s*(.+?)\s*;\s*(?:\+\+\1|\1\+\+)", loops[-1].get("cond", ""))
                        if lm and re.search(r"\b%s\b" % re.escape(lm.group(1)), call_text):
                            n = loop_bound(lm.group(3), ctx)
                            if n is not None:
                                var = lm.group(1)
                                variants = [(var, k, re.sub(r"\b%s\b" % re.escape(var), str(k), call_text)) for k in range(int(lm.group(2)), n)]
                    rel = os.path.relpath(path, ROOT)
                    for var, k, text in variants:
                        args = split_args(text)
                        ev = Ev(ctx, m.start())
                        try:
                            rtype, data, issues = process(kind, args, ev)
                        except Exception as exc:  # keep going, record failure
                            rtype, data, issues = kind, {"raw": src[m.start():close + 1]}, ["parse error: %s" % exc]
                        issues = ev.issues + issues
                        entry = {
                            "type": rtype,
                            **data,
                            "source": {"mod": mod_of(rel), "file": rel.replace(os.sep, "/"), "line": line, "method": method},
                        }
                        if var is not None:
                            entry["source"]["loop"] = {var: k}
                        if conds:
                            entry["conditions"] = conds
                        if issues:
                            entry["warnings"] = sorted(set(issues))
                        recipes.append(entry)
    # dedupe identical duplicates (same file/line cannot repeat, so nothing to do)
    stats = Counter(r["type"] for r in recipes)
    by_mod = Counter(r["source"]["mod"] for r in recipes)
    unmapped = sorted({s for s in re.findall(r'"srg": "([^"]+)", "unmapped"', json.dumps(recipes))})
    doc = {
        "generator": "static extraction from decompiled sources (extract_recipes.py)",
        "minecraft": "1.7.10 (Forge)",
        "notes": [
            "Items are referenced by their Java registry field (e.g. palamod.api.ItemsRegister.PALADIUM_INGOT); vanilla items use minecraft:<name>.",
            "meta '*' = OreDictionary wildcard (32767). 'ore' ingredients are OreDictionary names.",
            "'conditions' lists the if/for blocks enclosing the registration call; recipes under a 'for' are templated and their ingredients may be unresolved expressions.",
            "Recipes created at runtime (PalaNPC dispatcher, CustomNPCs saved recipes, config/server-side data) are not included.",
        ],
        "stats": {"total": len(recipes), "by_type": dict(stats.most_common()), "by_mod": dict(by_mod.most_common()),
                  "with_warnings": sum(1 for r in recipes if "warnings" in r)},
        "recipes": recipes,
    }
    if unmapped:
        doc["unmapped_vanilla_fields"] = unmapped
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
    print(json.dumps(doc["stats"], indent=1))
    print("unmapped vanilla:", len(unmapped))


if __name__ == "__main__":
    main()
