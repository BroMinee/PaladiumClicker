"""Convert Java ModelBase models (Blockbench "Java" exports / Techne) used by item & block renderers to Bedrock
geometry, so render-models.mjs can draw them like the GeckoLib ones.

Usage: python -I java_models.py <decompiled_sources> <resourcepacks_mods> <pala_mods> <report.json> <items.json>
                                <models.json (updated in place)> <out geometry dir>

Item -> model: the renderer of a block/item is the Java file whose name contains the block/item class name without
its Block/Item prefix (TileEntityAugustTrophyRenderer, BlunderblussItemRenderer...) or the item's internal name;
it declares `new ModelXxx()` and the texture `new ResourceLocation("domain", "textures/....png")`.

Java -> Bedrock: Minecraft draws these models after glRotate(180, 0, 0, 1) (y down -> y up, x mirrored), so a
point (x, y, z) of the Java model becomes (x, -y, z) in Bedrock data (render-models.mjs mirrors x itself), child
rotation points are relative to their parent, rotations stay in ZYX order, and the box UV layout is the same.
"""
import json
import math
import os
import re
import sys
import zipfile
import difflib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from javalex import match_paren, split_args, strip_comments  # noqa: E402

SOURCES, MODS, PALA, REPORT, ITEMS, MODELS_JSON, OUT_DIR = sys.argv[1:8]
os.makedirs(OUT_DIR, exist_ok=True)

# SRG names used by ModelBase / ModelRenderer in 1.7.10
SET_ROTATION_POINT = "func_78793_a"
ADD_CHILD = "func_78792_a"
ADD_BOX = ("func_78789_a", "func_78790_a")  # addBox(x,y,z,w,h,d) / addBox(x,y,z,w,h,d,inflate)
SET_TEXTURE_OFFSET = "func_78784_a"
SET_TEXTURE_SIZE = "func_78787_b"
RENDER = "func_78785_a"
ROT = {"field_78795_f": 0, "field_78796_g": 1, "field_78808_h": 2}
MIRROR = "field_78809_i"


def num(s):
    s = s.strip().rstrip("fFdD").replace("(float)", "").replace("(double)", "").strip()
    try:
        return float(eval(s, {"__builtins__": {}, "Math": math}, {"PI": math.pi}))  # literals / simple arithmetic
    except Exception:
        return None


def statements(body):
    out, depth, cur, i = [], 0, [], 0
    while i < len(body):
        c = body[i]
        if c == '"':
            j = body.index('"', i + 1)
            cur.append(body[i:j + 1]); i = j + 1; continue
        if c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
        if c == ";" and depth == 0:
            out.append("".join(cur).strip()); cur = []
        else:
            cur.append(c)
        i += 1
    return out


def parse_model(src):
    """Return {texture_width, texture_height, parts{name: {...}}, roots[]} from a ModelBase subclass source."""
    src = strip_comments(src)
    cls = re.search(r"\bclass\s+(\w+)", src).group(1)
    m = re.search(r"\b" + cls + r"\s*\([^)]*\)\s*\{", src)
    if not m:
        return None
    start = m.end(); depth, k = 1, start
    while depth and k < len(src):
        depth += {"{": 1, "}": -1}.get(src[k], 0); k += 1
    body = src[start:k - 1]
    tw, th = 64.0, 32.0
    parts = {}

    def part(name):
        return parts.setdefault(name, {"pivot": [0.0, 0.0, 0.0], "rot": [0.0, 0.0, 0.0], "cubes": [], "children": [],
                                       "tex": [0, 0], "mirror": False, "tsize": None})
    for st in statements(body):
        st = re.sub(r"\(\s*(?:ModelBase|ModelRenderer|float|double|int)\s*\)", "", st)
        mm = re.match(r"(?:this\.)?field_78090_t\s*=\s*(.+)$", st)
        if mm:
            tw = num(mm.group(1)) or tw; continue
        mm = re.match(r"(?:this\.)?field_78089_u\s*=\s*(.+)$", st)
        if mm:
            th = num(mm.group(1)) or th; continue
        mm = re.match(r"(?:this\.)?(\w+)\s*=\s*new\s+ModelRenderer\((.*)\)$", st, re.S)
        if mm:
            p = part(mm.group(1))
            a = split_args(mm.group(2))
            if len(a) >= 3 and num(a[1]) is not None:
                p["tex"] = [num(a[1]), num(a[2])]
            continue
        mm = re.match(r"(?:this\.)?(\w+)\.(\w+)\s*=\s*(.+)$", st, re.S)
        if mm and mm.group(2) in ROT:
            v = num(mm.group(3))
            if v is not None:
                part(mm.group(1))["rot"][ROT[mm.group(2)]] = v
            continue
        if mm and mm.group(2) == MIRROR:
            part(mm.group(1))["mirror"] = mm.group(3).strip() == "true"; continue
        mm = re.match(r"(?:this\.)?setRotationAngle\(\s*(?:this\.)?(\w+)\s*,(.*)\)$", st, re.S)
        if mm:
            a = [num(x) for x in split_args(mm.group(2))]
            if all(x is not None for x in a):
                part(mm.group(1))["rot"] = a
            continue
        mm = re.match(r"(?:this\.)?(\w+)\.(\w+)\((.*)\)$", st, re.S)
        if not mm:
            continue
        name, meth, args = mm.group(1), mm.group(2), split_args(mm.group(3))
        p = part(name)
        if meth == SET_ROTATION_POINT:
            p["pivot"] = [num(x) or 0.0 for x in args[:3]]
        elif meth == ADD_CHILD:
            child = re.sub(r"^this\.", "", args[0].strip())
            part(child)
            p["children"].append(child)
        elif meth == SET_TEXTURE_OFFSET:
            p["tex"] = [num(args[0]), num(args[1])]
        elif meth == SET_TEXTURE_SIZE:
            p["tsize"] = [num(args[0]), num(args[1])]
        elif meth in ADD_BOX:
            a = [num(x) for x in args[:7]]
            if None in a[:6]:
                continue
            p["cubes"].append({"from": a[:3], "size": a[3:6], "inflate": a[6] if len(a) > 6 and a[6] else 0.0,
                               "uv": list(p["tex"]), "mirror": p["mirror"]})
        elif meth == "add" and name.endswith("field_78804_l") is False:
            pass
    # ModelBox(renderer, u, v, x, y, z, w, h, d, inflate[, mirror]) added to renderer.cubeList (field_78804_l)
    for mm in re.finditer(r"(?:this\.)?(\w+)\.field_78804_l\.add\(\s*new\s+ModelBox\((.*?)\)\s*\)\s*;", body, re.S):
        a = split_args(mm.group(2))
        vals = [num(x) for x in a[1:10]]
        if None in vals:
            continue
        mirror = len(a) > 11 and a[11].strip() == "true"
        part(mm.group(1))["cubes"].append({"from": vals[2:5], "size": vals[5:8], "inflate": num(a[10]) if len(a) > 10 else 0.0,
                                           "uv": vals[0:2], "mirror": mirror})
    # roots: renderers drawn by the model's render methods (else every renderer without parent)
    children = {c for p in parts.values() for c in p["children"]}
    rendered = set(re.findall(r"(?:this\.)?(\w+)\." + RENDER + r"\(", src))
    roots = [n for n in parts if n in rendered and n not in children] or [n for n in parts if n not in children]
    return {"tw": tw, "th": th, "parts": parts, "roots": roots}


def to_bedrock(model, identifier):
    bones = []
    tw, th = model["tw"], model["th"]

    def walk(name, parent, parent_abs):
        p = model["parts"][name]
        abs_pivot = [parent_abs[i] + p["pivot"][i] for i in range(3)]
        cubes = []
        for c in p["cubes"]:
            x, y, z = (abs_pivot[i] + c["from"][i] for i in range(3))
            w, h, d = c["size"]
            cubes.append({"origin": [x, -(y + h), z], "size": [w, h, d], "uv": c["uv"], "inflate": c["inflate"],
                          "mirror": c["mirror"]})
        bone = {"name": name, "pivot": [abs_pivot[0], -abs_pivot[1], abs_pivot[2]],
                "rotation": [math.degrees(r) for r in p["rot"]], "cubes": cubes}
        if parent:
            bone["parent"] = parent
        bones.append(bone)
        for ch in p["children"]:
            walk(ch, name, abs_pivot)
    for r in model["roots"]:
        walk(r, None, [0.0, 0.0, 0.0])
    sizes = [p["tsize"] for p in model["parts"].values() if p["tsize"]]
    if sizes:
        tw, th = sizes[0]
    return {"format_version": "1.12.0", "minecraft:geometry": [{"description": {"identifier": identifier,
            "texture_width": tw, "texture_height": th}, "bones": bones}]}


# ---------------------------------------------------------------- renderer lookup
def load_sources():
    files = {}
    for mod in sorted(os.listdir(SOURCES)):
        root = os.path.join(SOURCES, mod, "src")
        if not os.path.isdir(root):
            continue
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".java"):
                    files.setdefault(f[:-5], []).append((mod, os.path.join(dp, f)))
    return files


def read(p):
    with open(p, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def texture_file(domain, path):
    for mod in sorted(os.listdir(MODS)):
        f = os.path.join(MODS, mod, "assets", domain, path)
        if os.path.isfile(f):
            return f
    for pala in sorted(os.listdir(PALA)):
        if pala.endswith(".pala"):
            try:
                z = zipfile.ZipFile(os.path.join(PALA, pala))
            except zipfile.BadZipFile:
                continue
            member = "assets/%s/%s" % (domain, path)
            if member in z.namelist():
                dest = os.path.join(OUT_DIR, domain + "_" + path.replace("/", "_"))
                with open(dest, "wb") as fh:
                    fh.write(z.read(member))
                return dest
    return None


AFFIXES = ("TileEntity", "Item", "Block", "Render", "Renderer", "Inventory", "Model", "Tile", "Special", "Custom")


def renderer_core(name):
    """TileEntityAugustTrophyRenderer / BlunderblussItemRenderer / MarchTrophyInventoryRender -> augusttrophy..."""
    prev = None
    while prev != name:
        prev = name
        for a in AFFIXES:
            if name.startswith(a) and len(name) > len(a):
                name = name[len(a):]
            if name.endswith(a) and len(name) > len(a):
                name = name[:-len(a)]
    return name.lower()


def same_name(a, b):
    """Equal, or one typo apart on long names (BlunderblussItemRenderer renders the Blunderbuss)."""
    if a == b:
        return True
    return len(a) >= 8 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.92


def core_names(info):
    cls = (info.get("class") or "").rsplit(".", 1)[-1]
    names = []
    m = re.match(r"(?:Block|Item|Base)*(\w+)", cls)
    if m and cls:
        names.append(m.group(1))
    unloc = re.sub(r"^(item|tile)\.", "", info.get("unlocalized") or "")
    if unloc:
        names.append("".join(w.capitalize() for w in re.split(r"[^A-Za-z0-9]+", unloc) if w))
    return [n for n in names if len(n) >= 4]


def load_bindings(files):
    """Renderer registrations of the client proxies:
    registerItemRenderer(<field or Item.getItemFromBlock(field)>, new R())  -> {field name: [R]}
    bindTileEntitySpecialRenderer(TileEntityX.class, new R())              -> {TileEntityX: [R]}"""
    items, tiles = {}, {}
    item_re = re.compile(r"registerItemRenderer\(\s*(?:\(Item\)\s*)?(?:Item\.func_150898_a\(\s*(?:\(Block\)\s*)?)?([\w.]+?)(?:\.get\(\))?\s*\)?\s*,"
                         r"\s*(?:\(\w+\)\s*)?new\s+(\w+)\s*\(")
    tile_re = re.compile(r"bindTileEntitySpecialRenderer\(\s*(?:\(Class\)\s*)?(\w+)\.class\s*,\s*(?:\(\w+\)\s*)?new\s+(\w+)\s*\(")
    for name, entries in files.items():
        for _, p in entries:
            t = read(p)
            if "registerItemRenderer" not in t and "bindTileEntitySpecialRenderer" not in t:
                continue
            for m in item_re.finditer(t):
                items.setdefault(m.group(1).rsplit(".", 1)[-1], []).append(m.group(2))
            for m in tile_re.finditer(t):
                tiles.setdefault(m.group(1), []).append(m.group(2))
    return items, tiles


def renderers_from_bindings(info, item_renderers, tile_renderers, files):
    out = []
    rid = info.get("rid") or ""
    fields = [rid.rsplit(".", 1)[-1]] if "." in rid and not rid.startswith("lang:") else []
    unloc = re.sub(r"^(item|tile)\.", "", info.get("unlocalized") or "")
    parts = unloc.split(".")
    for n in range(len(parts), 0, -1):  # boss_suitcase -> BOSS_SUITCASE, christmas_mockup.deer0 -> CHRISTMAS_MOCKUP
        fields.append(re.sub(r"[^A-Za-z0-9]+", "_", ".".join(parts[:n])).upper())
    for f in fields:
        out += [r for r in item_renderers.get(f, []) if r in files and r not in out]
    cls = (info.get("class") or "").rsplit(".", 1)[-1]
    if cls in files:
        src = read(files[cls][0][1])
        for te in re.findall(r"new\s+(TileEntity\w+)\s*\(", src):
            out += [r for r in tile_renderers.get(te, []) if r in files and r not in out]
    return out


def best_texture(pngs, model_cls, cores):
    """Several textures in one renderer (BlockCarpentryBenchRenderer: Steel.png + CarpentryBench.png):
    keep the one sharing a word with the model class or the item, else the first declared."""
    def words(s):
        return {w for w in re.split(r"[^a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", s).lower()) if len(w) > 2} - {"model", "block", "item"}
    target = words(model_cls) | set().union(*(words(c) for c in cores)) if cores else words(model_cls)
    scored = [(len(words(os.path.basename(p)[:-4]) & target), -i, (d, p)) for i, (d, p) in enumerate(pngs)]
    return max(scored)[2]


def indexed_variant(t, info, files):
    """Renderers drawing models[meta] with textures[meta] (e.g. RenderChristmasMockup):
    the index is the item's meta, else the trailing number of its name (deer3), else the texture whose file name
    shares a word with the item name (sleigh -> sleigh.png, santa_claus -> santa.png)."""
    ma = re.search(r"\[\]\s+\w+\s*=\s*new\s+\w+\[\]\s*\{((?:\s*new\s+\w+\(\s*\)\s*,?)+)\}", t)
    ta = re.search(r"ResourceLocation\[\]\s+\w+\s*=\s*new\s+ResourceLocation\[\]\s*\{(.*?)\}\s*;", t, re.S)
    if not ma or not ta:
        return None
    models = re.findall(r"new\s+(\w+)\(", ma.group(1))
    texs = re.findall(r'"([\w-]+)"\s*,\s*"([^"]+\.png)"', ta.group(1))
    if len(models) < 2 or len(models) != len(texs):
        return None
    last = re.sub(r"^(item|tile)\.", "", info.get("unlocalized") or "").split(".")[-1]
    idx = info.get("meta") or None
    m = re.search(r"(\d+)$", last)
    if idx is None and m:
        idx = int(m.group(1))
    if idx is None:
        words = set(re.split(r"[^a-z0-9]+", last.lower())) - {""}
        hits = [i for i, (_, p) in enumerate(texs) if words & set(re.split(r"[^a-z0-9]+", os.path.basename(p)[:-4].lower()))]
        idx = hits[0] if len(hits) == 1 else None
    if idx is None or idx >= len(models) or models[idx] not in files:
        return None
    return models[idx], texs[idx]


def main():
    files = load_sources()
    report = json.load(open(REPORT, encoding="utf-8"))["items"]
    items = json.load(open(ITEMS, encoding="utf-8"))
    registry = json.load(open(os.path.join(os.path.dirname(REPORT), "..", "registry.json"), encoding="utf-8"))
    doc = json.load(open(MODELS_JSON, encoding="utf-8"))
    matches = doc["matches"]
    renderer_names = [n for n in files if re.search(r"Render", n)]
    item_renderers, tile_renderers = load_bindings(files)
    found, missing = {}, {}
    for it in items:
        name = it["value"]
        if name in matches:
            continue
        info = dict(report.get(name, {}))
        reg = registry.get(info.get("rid", ""), {})
        info["class"] = reg.get("constructed") or ""
        cores = core_names(info)
        cands = renderers_from_bindings(info, item_renderers, tile_renderers, files)
        for core in cores:
            low = renderer_core(core)
            cands += [n for n in renderer_names if same_name(renderer_core(n), low) and n not in cands]
        if not cands:
            continue
        model_cls = tex = None
        for rn in cands:
            for mod, p in files[rn]:
                t = read(p)
                # ModelXxx / XxxModel classes built in the renderer, keeping only real ModelBase subclasses
                models = [c for c in re.findall(r"new\s+(\w*Model\w*)\s*\(", t)
                          if c in files and "ModelRenderer" in read(files[c][0][1])]
                pngs = re.findall(r'new ResourceLocation\(\s*(?:\(String\))?"([\w-]+)"\s*,\s*(?:\(String\))?"([^"]+\.png)"\s*\)', t)
                pngs += re.findall(r'new ResourceLocation\(\s*(?:\(String\))?"([\w-]+):([^"]+\.png)"\s*\)', t)
                indexed = indexed_variant(t, info, files)
                if indexed:
                    model_cls, tex = indexed
                    break
                if models and pngs:
                    model_cls, tex = models[0], best_texture(pngs, models[0], cores)
                    break
            if model_cls:
                break
        if not model_cls or model_cls not in files:
            missing[name] = {"renderers": cands[:3], "model": model_cls}
            continue
        model_src = read(files[model_cls][0][1])
        if "ModelBase" not in model_src:
            missing[name] = {"renderers": cands[:3], "model": model_cls, "reason": "not a ModelBase"}
            continue
        parsed = parse_model(model_src)
        if not parsed or not any(p["cubes"] for p in parsed["parts"].values()):
            missing[name] = {"renderers": cands[:3], "model": model_cls, "reason": "no cubes parsed"}
            continue
        tex_file = texture_file(*tex)
        if not tex_file:
            missing[name] = {"model": model_cls, "reason": "texture not found %s:%s" % tex}
            continue
        geo_path = os.path.join(OUT_DIR, model_cls + ".json")
        json.dump(to_bedrock(parsed, "geometry." + model_cls), open(geo_path, "w", encoding="utf-8"), indent=1)
        # one model class can be drawn with several textures (variants): the image name carries both
        img = "model_java_" + re.sub(r"(?<!^)(?=[A-Z])", "_", model_cls).lower() + "_" + \
            re.sub(r"[^a-z0-9]+", "_", os.path.basename(tex[1])[:-4].lower()) + ".webp"
        matches[name] = {"model": geo_path, "texture": tex_file, "texture_found_by": "code", "matched_by": "java",
                         "mod": "java", "domain": tex[0], "logical": "java/" + model_cls, "current_img": it["img"],
                         "img": img}
        found[name] = model_cls
    doc["java_missing"] = missing
    json.dump(doc, open(MODELS_JSON, "w", encoding="utf-8"), indent=1)
    print("java models:", len(found), "renderer found but not converted:", len(missing))


if __name__ == "__main__":
    main()
