"""Back2Future concrete blocks live in a Map (ConcreteRegistry), not in static fields: rebuild them from EnumDyeColor.

Usage: python -I concrete_recipes.py <EnumDyeColor.java> <out.json>
Recipe (ModRecipes): 4 sand + 4 gravel + 1 dye(dyeDamage) -> 8 concrete powder of that colour.
Names: tile.concrete_powder_<toString()> / tile.concrete_<toString()>, textures concrete[_powder]_<getName()>.
"""
import json
import re
import sys

SRC, OUT = sys.argv[1:3]
# "<Mod>-<version>/src/..." part of the input path, for the source field of the recipes
_parts = SRC.replace("\\", "/").split("/")
MOD = _parts[_parts.index("src") - 1] if "src" in _parts else "PalaMod"
RECIPES_FILE = MOD + "/src/fr/paladium/palamod/modules/back2future/recipes/ModRecipes.java"
src = open(SRC, encoding="utf-8").read()
colors = re.findall(r"([A-Z_]+)\((\d+),\s*(\d+),\s*\"(\w+)\",\s*\"(\w+)\"\)", src)
registry, recipes = {}, []
for const, meta, dye_damage, name, unloc in colors:
    for kind, prefix in (("powder", "concrete_powder_"), ("solid", "concrete_")):
        rid = "palamod.modules.back2future.ConcreteRegistry.%s.%s" % (kind, const)
        registry[rid] = {"kind": "block", "modid": "minecraft", "unlocalized": prefix + unloc, "texture": prefix + name,
                         "names": {"0": "tile." + prefix + unloc}, "synthesized": True}
    sand = {"id": "minecraft:sand", "count": 1}
    gravel = {"id": "minecraft:gravel", "count": 1}
    recipes.append({"type": "shapeless", "output": {"id": "palamod.modules.back2future.ConcreteRegistry.powder." + const, "count": 8},
                    "ingredients": [sand] * 4 + [gravel] * 4 + [{"id": "minecraft:dye", "count": 1, "meta": int(dye_damage)}],
                    "source": {"mod": MOD, "file": RECIPES_FILE,
                               "line": 121, "method": "registerRecipes", "color": const}})
json.dump({"recipes": recipes, "registry": registry}, open(OUT, "w", encoding="utf-8"), indent=1)
print("concrete colours", len(colors), "recipes", len(recipes))
