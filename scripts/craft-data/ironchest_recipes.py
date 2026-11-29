"""IronChest recipes are data-driven (IronChestType / ChestChangerType enums): rebuild them from the enum sources.

Usage: python -I ironchest_recipes.py <ironchest src dir (cpw/mods/ironchest)> <out.json>
Output: {"recipes": [...], "registry": {...}} (recipes.json schema + registry entries for the upgrade items)
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from javalex import split_args, strip_comments  # noqa: E402

SRC, OUT = sys.argv[1:3]
_parts = os.path.abspath(SRC).replace(os.sep, "/").split("/")
MOD = _parts[_parts.index("src") - 1] if "src" in _parts else "ironchest"
CHEST = "ironchest.IronChest.ironChestBlock"
ORE = {"ingotIron": "minecraft:iron_ingot", "ingotGold": "minecraft:gold_ingot", "gemDiamond": "minecraft:diamond",
       "blockGlass": "minecraft:glass", "obsidian": "minecraft:obsidian", "dirt": "minecraft:dirt", "plankWood": None}


def read(name):
    return strip_comments(open(os.path.join(SRC, name), encoding="utf-8", errors="replace").read())


def enum_constants(src, enum):
    body = re.search(r"\benum\s+" + enum + r"\b[^{]*\{(.*?);\s*(?:private|public|protected|static|final|\})", src, re.S).group(1)
    out = []
    for m in re.finditer(r"([A-Z][A-Z0-9_]*)\s*\(", body):
        start = m.end()
        depth, i = 1, start
        while depth:
            c = body[i]
            if c == '"':
                i = body.index('"', i + 1)
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            i += 1
        out.append((m.group(1), split_args(body[start:i - 1])))
    return out


def mat(name):
    if name == "plankWood":
        return {"ore": "plankWood"}
    return {"id": ORE[name], "count": 1} if ORE.get(name) else None


def chest(ordinal):
    return {"id": CHEST, "count": 1, "meta": ordinal}


def main():
    types = enum_constants(read("IronChestType.java"), "IronChestType")
    info = {}
    for ordinal, (name, a) in enumerate(types):
        tiered = a[2].strip() == "true"
        mats = re.findall(r'"(\w+)"', a[6]) if "Arrays.asList" in a[6] else []
        recipes = [json.loads(x) for x in a[8:] if x.strip().startswith('"')]
        info[name] = {"ordinal": ordinal, "tiered": tiered, "mats": mats, "recipes": recipes}
    out = []
    previous = {"id": "minecraft:chest", "count": 1}
    for name, t in info.items():
        if name == "WOOD":
            continue
        for rec in t["recipes"]:
            for m in t["mats"]:
                mm = mat(m)
                if mm is None:
                    continue  # ore without a vanilla counterpart (ingotCopper, ingotSilver, ...)
                key = {"m": mm, "P": previous, "G": {"id": "minecraft:glass", "count": 1}, "C": {"id": "minecraft:chest", "count": 1}}
                for k in range(8):
                    key[str(k)] = chest(k)
                used = {c for c in rec if c != " "}
                out.append({"type": "shaped_ore", "output": chest(t["ordinal"]), "pattern": [rec[0:3], rec[3:6], rec[6:9]],
                            "key": {c: key[c] for c in used},
                            "source": {"mod": MOD, "file": MOD + "/src/cpw/mods/ironchest/IronChestType.java",
                                       "line": 0, "method": "generateRecipesForType", "type": name}})
        if t["tiered"]:
            previous = chest(t["ordinal"])
    registry = {}
    for name, a in enum_constants(read("ChestChangerType.java"), "ChestChangerType"):
        src_t, dst_t = a[0].split(".")[-1], a[1].split(".")[-1]
        item_name = json.loads(a[2])
        pattern = [json.loads(x) for x in a[4:]]
        rid = "ironchest.ChestChangerType." + name
        registry[rid] = {"kind": "item", "modid": "ironchest", "unlocalized": "ironchest:" + name, "texture": item_name,
                         "names": {"0": "item.ironchest:" + name}, "synthesized": True}
        for sm in info[src_t]["mats"]:
            for tm in info[dst_t]["mats"]:
                ms, mt = mat(sm), mat(tm)
                if ms is None or mt is None:
                    continue
                key = {"m": mt, "s": ms, "G": {"id": "minecraft:glass", "count": 1}, "O": {"id": "minecraft:obsidian", "count": 1}}
                used = {c for row in pattern for c in row if c != " "}
                out.append({"type": "shaped_ore", "output": {"id": rid, "count": 1}, "pattern": pattern,
                            "key": {c: key[c] for c in used},
                            "source": {"mod": MOD, "file": MOD + "/src/cpw/mods/ironchest/ChestChangerType.java",
                                       "line": 0, "method": "addRecipes", "type": name}})
    json.dump({"recipes": out, "registry": registry}, open(OUT, "w", encoding="utf-8"), indent=1)
    print("ironchest recipes", len(out), "upgrade items", len(registry))


if __name__ == "__main__":
    main()
