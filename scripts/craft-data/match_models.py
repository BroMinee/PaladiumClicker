"""Associate site items with their 3D GeckoLib/Bedrock model (Lindworm) and texture.

Usage: python -I match_models.py <resourcepacks_mods> <decompiled_sources> <report.json> <items.json> <out.json>

The mods build model paths in code ("models/items/head/" + name + "/model.json", block.getResource(...), RPG data
files...), but always with the same layout:  assets/<domain>/(models|geo)/.../<name>/model.json  (+ texture.png) or
assets/<domain>/geo/.../<name>.geo.json. An item is matched when the words of the model path (minus generic folders)
are exactly the words of one of its names (site name, unlocalized name, Java field, current texture) and the model
belongs to the item's mod. A few links are written explicitly in the code with a dynamic part (tier, variant):
they are listed in CODE_LINKS with their source. Ambiguous matches are left out and listed.

Texture lookup, first hit wins (mirrors what the renderers do):
  texture.png / <name>.png next to the model, textures/<same path>/texture.png, textures/<same path>.png,
  a .png ResourceLocation written in the Java file that references the model path, then a unique <name>.png in the
  domain textures.
"""
import json
import os
import re
import sys

MODS, SOURCES, REPORT, ITEMS, OUT = sys.argv[1:6]
GENERIC = {"models", "model", "geo", "items", "item", "blocks", "block", "entities", "entity", "json", "geometry", "gecko",
           "textures", "texture", "tile", "assets"}

# geometry files that are a state/variant of a model, not the inventory model
NON_INVENTORY = {"opened", "open", "projectile", "anim", "animation", "player", "display", "armor", "broken", "on", "active"}
# preferred texture when the code declares several states of the same model
DEFAULT_STATES = ("off", "default", "normal", "close", "closed", "idle", "texture")

# links whose model path is built with a runtime value in the code: site item -> (domain, logical model path)
CODE_LINKS = {
    # ItemMinerGodPickaxe.getModel(tier): "models/miner/items/pog/" + (tier + 1); inventory item = tier 0
    "miner-god-pickaxe": ("jobs", "models/miner/items/pog/1"),
    # ItemAncientHammerRenderer: normalGeoModel = "textures/items/ancient_hammer/normal/model.json"
    "ancient-hammer": ("palamod", "textures/items/ancient_hammer/normal"),
    # BlockFlowerFarm: model "geo/totem_of_flowery.geo.json", texture "textures/blocks/totem_of_flowery.png" (32x32 frames)
    "tile-flower-farm": ("palamod", "geo/totem_of_flowery"),
}
# textures chosen at runtime (rarity, state...): site item -> texture path inside the model's domain
CODE_TEXTURES = {
    # TileEntityDungeonChestRenderer: "textures/blocks/dungeon/chest/" + rarity + ".png"; inventory = common
    "tile-dungeon-chest": "textures/blocks/dungeon/chest/common.png",
}

# item id prefix (registry) -> asset domains of the same mod
MOD_DOMAINS = {"palamod": {"palamod", "lindworm"}, "jobs": {"jobs"}, "faction": {"faction"}, "palawither": {"palawither"},
               "palarpg": {"palarpg"}, "palaautomation": {"palaautomation"}, "palafoundry": {"palafoundry"},
               "palashop": {"palashop"}, "pet": {"palapet"}, "palapet": {"palapet"}, "yggdrasil": {"yggdrasil"},
               "mount": {"mount"}, "ironchest": {"ironchest"}, "guardiangolem": {"guardiangolem"},
               "palaloyalty": {"palaloyalty"}, "storagedrawers": {"storagedrawers"},
               "palawarzoneevent": {"palawarzoneevent"}}


def words(s):
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return frozenset(w for w in re.split(r"[^a-z0-9]+", s.lower()) if w and w not in GENERIC)


def squash(s):
    """Words of a name glued together: geo/warzonesign and tile-warzone-sign both give "warzonesign"."""
    s = re.sub(r"([a-z])([A-Z])", r" ", s)
    return "".join(w for w in re.split(r"[^a-z0-9]+", s.lower()) if w and w not in GENERIC)


def load_models():
    models = []
    for mod in sorted(os.listdir(MODS)):
        assets = os.path.join(MODS, mod, "assets")
        if not os.path.isdir(assets):
            continue
        for root, _, files in os.walk(assets):
            for f in files:
                if not f.endswith(".json"):
                    continue
                p = os.path.join(root, f)
                try:
                    with open(p, encoding="utf-8-sig") as fh:
                        d = json.load(fh)
                except (ValueError, OSError):
                    continue
                if not isinstance(d, dict) or "minecraft:geometry" not in d:
                    continue
                rel = os.path.relpath(p, assets).replace(os.sep, "/")
                domain, rest = rel.split("/", 1)
                if f.endswith(".geo.json"):
                    logical = rest[:-len(".geo.json")]
                elif f == "model.json":
                    logical = os.path.dirname(rest)
                elif f[:-len(".json")].lower() in NON_INVENTORY:
                    continue  # opened.json, projectile.json... are not the inventory model
                else:
                    logical = rest[:-len(".json")]  # e.g. models/blocks/wither_receptacle.json
                models.append({"mod": mod, "domain": domain, "file": p, "logical": logical,
                               "name": logical.split("/")[-1], "words": words(logical)})
    return models


_SOURCE_TEXT = None


def source_texts():
    global _SOURCE_TEXT
    if _SOURCE_TEXT is None:
        _SOURCE_TEXT = []
        for mod in sorted(os.listdir(SOURCES)):
            src = os.path.join(SOURCES, mod, "src")
            if not os.path.isdir(src):
                continue
            for root, _, files in os.walk(src):
                for f in files:
                    if f.endswith(".java"):
                        p = os.path.join(root, f)
                        with open(p, encoding="utf-8", errors="replace") as fh:
                            t = fh.read()
                        if "ResourceLocation" in t and ".png" in t:
                            _SOURCE_TEXT.append((p, t))
    return _SOURCE_TEXT


def texture_from_code(m):
    """A .png ResourceLocation of the same domain in the Java file that references the model path."""
    needle = m["logical"]
    for p, t in source_texts():
        if needle not in t:
            continue
        pngs = set(re.findall(r'new ResourceLocation\(\s*(?:\(String\))?"' + re.escape(m["domain"]) + r'"\s*,\s*(?:\(String\))?"([^"]+\.png)"', t))
        pngs |= set(re.findall(r'"' + re.escape(m["domain"]) + r':([^"]+\.png)"', t))
        pngs |= set(re.findall(r'MCResource\.of\(\s*(?:\(String\))?"' + re.escape(m["domain"]) + r'"\s*,\s*(?:\(String\))?"([^"]+\.png)"', t))
        named = sorted(x for x in pngs if m["name"] in x) or sorted(pngs)
        if len(named) > 1:
            preferred = [x for x in named if os.path.splitext(os.path.basename(x))[0].lower() in DEFAULT_STATES]
            named = preferred[:1] if preferred else named
        if len(named) == 1:
            f = os.path.join(MODS, m["mod"], "assets", m["domain"], named[0])
            if os.path.isfile(f):
                return f
    return None


def find_texture(m):
    assets = os.path.join(MODS, m["mod"], "assets", m["domain"])
    folder = os.path.dirname(m["file"])
    name = m["name"]
    logical = m["logical"]
    sub = logical.split("/", 1)[1] if "/" in logical else logical
    cands = [os.path.join(folder, "texture.png"), os.path.join(folder, name + ".png"),
             os.path.join(assets, "textures", sub, "texture.png"), os.path.join(assets, "textures", sub + ".png")]
    for c in cands:
        if os.path.isfile(c):
            return c, "path"
    c = texture_from_code(m)
    if c:
        return c, "code"
    hits = []
    for root, _, files in os.walk(os.path.join(assets, "textures")):
        if name + ".png" in files:
            hits.append(os.path.join(root, name + ".png"))
    if len(hits) == 1:
        return hits[0], "name"
    return None, "none" if not hits else "ambiguous"


def main():
    models = load_models()
    by_words, by_logical, by_squash = {}, {}, {}
    for m in models:
        by_words.setdefault(m["words"], []).append(m)
        by_squash.setdefault(squash(m["logical"]), []).append(m)
        by_logical[(m["domain"], m["logical"])] = m
    report = json.load(open(REPORT, encoding="utf-8"))["items"]
    items = {i["value"]: i for i in json.load(open(ITEMS, encoding="utf-8"))}
    out, ambiguous, rejected = {}, {}, {}
    for name, it in items.items():
        info = report.get(name, {})
        rid = info.get("rid") or ""
        prefix = rid.split(":")[0] if ":" in rid else rid.split(".")[0]
        allowed = MOD_DOMAINS.get(prefix)
        if name in CODE_LINKS:
            found = [by_logical[CODE_LINKS[name]]] if CODE_LINKS[name] in by_logical else []
            how = "code"
        else:
            keys = {words(name), words(info.get("unlocalized") or ""), words(rid.rsplit(".", 1)[-1]),
                    words(os.path.splitext(it["img"])[0]),
                    words((info.get("texture") or "").rsplit("/", 1)[-1].replace(".png", ""))}
            keys.discard(frozenset())
            found = []
            for k in keys:
                for m in by_words.get(k, []):
                    if m not in found:
                        found.append(m)
            if not found:  # same words written without separators (geo/warzonesign <-> tile-warzone-sign)
                for n in (name, info.get("unlocalized") or "", rid.rsplit(".", 1)[-1]):
                    for m in by_squash.get(squash(n), []):
                        if m not in found:
                            found.append(m)
            how = "name"
            if allowed is not None:
                kept = [m for m in found if m["domain"] in allowed]
                if found and not kept:
                    rejected[name] = [m["file"] for m in found]
                found = kept
        if not found:
            continue
        if len({m["file"] for m in found}) > 1:
            ambiguous[name] = [m["file"] for m in found]
            continue
        m = found[0]
        if name in CODE_TEXTURES:
            f = os.path.join(MODS, m["mod"], "assets", m["domain"], CODE_TEXTURES[name])
            tex, tex_how = (f, "code") if os.path.isfile(f) else (None, "none")
        else:
            tex, tex_how = find_texture(m)
        if not tex:
            rejected[name] = ["texture not found for " + m["file"]]
            continue
        out[name] = {"model": m["file"], "texture": tex, "texture_found_by": tex_how, "matched_by": how,
                     "mod": m["mod"], "domain": m["domain"], "logical": m["logical"], "current_img": it["img"],
                     "img": "model_" + m["domain"] + "_" + re.sub(r"[^A-Za-z0-9]+", "_", m["logical"]).strip("_").lower() + ".webp"}
    json.dump({"matches": out, "ambiguous": ambiguous, "rejected": rejected, "models": len(models)},
              open(OUT, "w", encoding="utf-8"), indent=1)
    print("models", len(models), "matched items", len(out), "ambiguous", len(ambiguous), "rejected", len(rejected))


if __name__ == "__main__":
    main()
