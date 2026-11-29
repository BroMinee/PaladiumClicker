"""Assemble PaladiumClicker data (items.json / crafts.json) from extracted recipes + resolved registry
+ mod assets (lang files, textures).

Usage:
  python -I assemble.py <config.json>

config keys: recipes, registry, vanilla_jar, assets_index, assets_objects, resourcepacks_mods, pala_mods,
             old_items, old_crafts, ah_img_dir, out_dir
Outputs in out_dir: items.json, crafts.json, images_todo.json, report.json, report.md
"""
import glob
import json
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vanilla_meta import VANILLA_META, VANILLA_META_FIXED  # noqa: E402

CFG = json.load(open(sys.argv[1], encoding="utf-8"))
OUT = CFG["out_dir"]
os.makedirs(OUT, exist_ok=True)

AIR = {"item_name": "air", "us_trad": "Air", "fr_trad": "Air", "img": "barrier.webp"}
UNKNOWN_IMG = "unknown.webp"

# recipe type -> site table
TABLE_OF = {
    "shaped": "crafting table", "shaped_ore": "crafting table", "shapeless": "crafting table",
    "shapeless_ore": "crafting table", "custom_shaped": "crafting table",
    "smelting": "furnace", "paladium_machine": "palamachine", "grinder": "grinder",
    "alchemy_creator_potion": "alchemy creator", "alchemy_creator_arrow": "alchemy creator",
    "cauldron": "cauldron",
}
TABLE_PRIORITY = ["crafting table", "palamachine", "grinder", "alchemy creator", "cauldron", "furnace"]
EXCLUDED_TYPES = {"customnpcs_carpentry": "CustomNPCs (établi de menuiserie, non géré par le site)",
                  "auto_crafter": "AutoCrafter (machine non gérée par le site)",
                  "custom": "IRecipe custom (ingrédients calculés en code)",
                  "grinder_upgrade": "amélioration d'outil, pas un craft",
                  "bow_machine": "modificateur d'arc, pas un craft"}

# OreDictionary name -> representative ingredient (registry ids as used in recipes.json)
ORE_DICT = {
    "plankWood": ("minecraft:planks", 0), "logWood": ("minecraft:log", 0), "stickWood": ("minecraft:stick", 0),
    "slabWood": ("minecraft:wooden_slab", 0), "stairWood": ("minecraft:oak_stairs", 0), "treeLeaves": ("minecraft:leaves", 0),
    "treeSapling": ("minecraft:sapling", 0), "chestWood": ("minecraft:chest", 0), "ingotIron": ("minecraft:iron_ingot", 0),
    "ingotGold": ("minecraft:gold_ingot", 0), "gemDiamond": ("minecraft:diamond", 0), "gemEmerald": ("minecraft:emerald", 0),
    "dustRedstone": ("minecraft:redstone", 0), "dustGlowstone": ("minecraft:glowstone_dust", 0), "cobblestone": ("minecraft:cobblestone", 0),
    "stone": ("minecraft:stone", 0), "sand": ("minecraft:sand", 0), "blockGlass": ("minecraft:glass", 0),
    "paneGlass": ("minecraft:glass_pane", 0), "string": ("minecraft:string", 0), "gemQuartz": ("minecraft:quartz", 0),
    "slimeball": ("minecraft:slime_ball", 0), "nuggetGold": ("minecraft:gold_nugget", 0), "blockWool": ("minecraft:wool", 0),
    "obsidian": ("minecraft:obsidian", 0), "sandstone": ("minecraft:sandstone", 0), "cropWheat": ("minecraft:wheat", 0),
    "dyeBlack": ("minecraft:dye", 0), "dyeRed": ("minecraft:dye", 1), "dyeGreen": ("minecraft:dye", 2), "dyeBrown": ("minecraft:dye", 3),
    "dyeBlue": ("minecraft:dye", 4), "dyePurple": ("minecraft:dye", 5), "dyeCyan": ("minecraft:dye", 6), "dyeLightGray": ("minecraft:dye", 7),
    "dyeGray": ("minecraft:dye", 8), "dyePink": ("minecraft:dye", 9), "dyeLime": ("minecraft:dye", 10), "dyeYellow": ("minecraft:dye", 11),
    "dyeLightBlue": ("minecraft:dye", 12), "dyeMagenta": ("minecraft:dye", 13), "dyeOrange": ("minecraft:dye", 14), "dyeWhite": ("minecraft:dye", 15),
    "gemLapis": ("minecraft:dye", 4),
    "stoneGranite": ("palamod.modules.world.PWorld.GRANITE_BLOCK", 0), "stoneDiorite": ("palamod.modules.world.PWorld.DIORITE_BLOCK", 0),
    "stoneAndesite": ("palamod.modules.world.PWorld.ANDESITE_BLOCK", 0),
    "shardPrismarine": ("palamod.modules.back2future.ModItems.prismarine_shard", 0),
    "drawerBasic": ("storagedrawers.core.ModBlocks.fullDrawers1", 0),
    "camoPaste": ("secretroomsmod.common.SecretRooms.camoPaste", 0),
    "crystalPrismarine": ("palamod.modules.back2future.ModItems.prismarine_crystals", 0),
    "cropBeetroot": ("palamod.modules.back2future.ModItems.beetroot", 0),
}
# raw materials never given a recipe (bought / mined), like in the legacy data; overridable with config "base_items".
# Without this the cycle breaker could pick e.g. iron ingot <- 9 iron particles.
BASE_ITEMS = set(CFG.get("base_items", ["ingotIron", "ingotGold", "diamond", "emerald", "redstone", "coal", "dyePowder-blue",
                                         "netherquartz", "paladium-ingot", "titane-ingot", "amethyst-ingot",
                                         "paladium-green-ingot", "findium", "trixium"]))
ABSENT_MODS = ("palatrixiumhalloween:",)  # referenced via GameRegistry.findItem but not installed
# recipe sources that only run when another (absent) mod is installed
EXCLUDED_SOURCES = ("storagedrawers/core/api/PackRecipes.java", "storagedrawers/integration/")
# vanilla blocks that have no item form (technical blocks)
VANILLA_NO_ITEM = {"air", "water", "flowing_water", "lava", "flowing_lava", "bed", "piston_head", "piston_extension",
                   "double_stone_slab", "fire", "redstone_wire", "wheat", "lit_furnace", "standing_sign", "wooden_door",
                   "wall_sign", "iron_door", "lit_redstone_ore", "unlit_redstone_torch", "reeds", "cake",
                   "unpowered_repeater", "powered_repeater", "portal", "pumpkin_stem", "melon_stem", "nether_wart",
                   "brewing_stand", "cauldron", "end_portal", "lit_redstone_lamp", "double_wooden_slab", "cocoa",
                   "tripwire", "flower_pot", "carrots", "potatoes", "skull", "unpowered_comparator", "powered_comparator",
                   "mob_spawner", "command_block", "monster_egg", "farmland", "lit_pumpkin_stem", "end_portal_frame"}

# Vanilla per-meta textures (registry -> list per meta), when the base texture is not the item icon
COLOR_TEX = ["white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray", "silver", "cyan", "purple", "blue", "brown", "green", "red", "black"]
WOODS = ["oak", "spruce", "birch", "jungle", "acacia", "big_oak"]
VANILLA_META_TEX = {
    "planks": ("blocks", ["planks_" + w for w in WOODS]),
    "wooden_slab": ("blocks", ["planks_" + w for w in WOODS]),
    "log": ("blocks", ["log_" + w for w in WOODS[:4]]),
    "log2": ("blocks", ["log_acacia", "log_big_oak"]),
    "leaves": ("blocks", ["leaves_" + w for w in WOODS[:4]]),
    "sapling": ("blocks", ["sapling_" + w for w in ["oak", "spruce", "birch", "jungle", "acacia", "roofed_oak"]]),
    "wool": ("blocks", ["wool_colored_" + c for c in COLOR_TEX]),
    "carpet": ("blocks", ["wool_colored_" + c for c in COLOR_TEX]),
    "stained_hardened_clay": ("blocks", ["hardened_clay_stained_" + c for c in COLOR_TEX]),
    "stained_glass": ("blocks", ["glass_" + c for c in COLOR_TEX]),
    "stained_glass_pane": ("blocks", ["glass_" + c for c in COLOR_TEX]),
    "dye": ("items", ["dye_powder_" + c for c in reversed(COLOR_TEX)]),
    "stonebrick": ("blocks", ["stonebrick", "stonebrick_mossy", "stonebrick_cracked", "stonebrick_carved"]),
    "sandstone": ("blocks", ["sandstone_normal", "sandstone_carved", "sandstone_smooth"]),
    "quartz_block": ("blocks", ["quartz_block_side", "quartz_block_chiseled", "quartz_block_lines"]),
    "sand": ("blocks", ["sand", "red_sand"]),
    "dirt": ("blocks", ["dirt", "dirt", "dirt_podzol_side"]),
    "skull": ("items", ["skull_skeleton", "skull_wither", "skull_zombie", "skull_steve", "skull_creeper"]),
    "double_plant": ("blocks", ["double_plant_sunflower_front", "double_plant_syringa_top", "double_plant_grass_top", "double_plant_fern_top", "double_plant_rose_top", "double_plant_paeonia_top"]),
    "tallgrass": ("blocks", ["deadbush", "tallgrass", "fern"]),
    "red_flower": ("blocks", ["flower_rose", "flower_blue_orchid", "flower_allium", "flower_houstonia", "flower_tulip_red", "flower_tulip_orange", "flower_tulip_white", "flower_tulip_pink", "flower_oxeye_daisy"]),
    "yellow_flower": ("blocks", ["flower_dandelion"]),
    "coal": ("items", ["coal", "charcoal"]),
    "golden_apple": ("items", ["apple_golden", "apple_golden"]),
    "potion": ("items", ["potion_bottle_drinkable"]),
    "stone_slab": ("blocks", ["stone_slab_top", "sandstone_normal", "planks_oak", "cobblestone", "brick", "stonebrick", "nether_brick", "quartz_block_side"]),
    "anvil": ("blocks", ["anvil_base"] * 3),
    "cobblestone_wall": ("blocks", ["cobblestone", "cobblestone_mossy"]),
}
# vanilla blocks whose texture is set in their constructor (bytecode extraction has none)
VANILLA_BLOCK_TEX = {
    "chest": "planks_oak", "trapped_chest": "planks_oak", "ender_chest": "obsidian", "furnace": "furnace_front_off",
    "lit_furnace": "furnace_front_on", "stone_slab": "stone_slab_top", "wooden_slab": "planks_oak", "fence": "planks_oak",
    "fence_gate": "planks_oak", "oak_stairs": "planks_oak", "stone_stairs": "cobblestone", "brick_stairs": "brick",
    "stone_brick_stairs": "stonebrick", "nether_brick_stairs": "nether_brick", "sandstone_stairs": "sandstone_normal",
    "spruce_stairs": "planks_spruce", "birch_stairs": "planks_birch", "jungle_stairs": "planks_jungle", "quartz_stairs": "quartz_block_side",
    "acacia_stairs": "planks_acacia", "dark_oak_stairs": "planks_big_oak", "stone_pressure_plate": "stone", "wooden_pressure_plate": "planks_oak",
    "light_weighted_pressure_plate": "gold_block", "heavy_weighted_pressure_plate": "iron_block", "stone_button": "stone",
    "wooden_button": "planks_oak", "iron_bars": "iron_bars", "glass_pane": "glass", "nether_brick_fence": "nether_brick",
    "cobblestone_wall": "cobblestone", "anvil": "anvil_base", "carpet": "wool_colored_white", "piston": "piston_side",
    "sticky_piston": "piston_top_sticky", "tallgrass": "tallgrass", "double_plant": "double_plant_sunflower_front",
}


# ---------------------------------------------------------------- lang
def parse_lang(data):
    out = {}
    text = data.decode("utf-8-sig", errors="replace")
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def load_langs():
    en, fr, origin = {}, {}, {}
    jar = zipfile.ZipFile(CFG["vanilla_jar"])
    en.update(parse_lang(jar.read("assets/minecraft/lang/en_US.lang")))
    idx = json.load(open(CFG["assets_index"], encoding="utf-8"))["objects"]
    h = idx["minecraft/lang/fr_FR.lang"]["hash"]
    with open(os.path.join(CFG["assets_objects"], h[:2], h), "rb") as fh:
        fr.update(parse_lang(fh.read()))
    for k in en:
        origin[k] = "minecraft"
    # mod langs: resourcepacks (primary), then .pala archives (only to fill missing keys)
    for mod_dir in sorted(glob.glob(os.path.join(CFG["resourcepacks_mods"], "*"))):
        if not os.path.isdir(mod_dir):
            continue
        for lang_file in glob.glob(os.path.join(mod_dir, "assets", "*", "lang", "*.lang")):
            name = os.path.basename(lang_file).lower()
            target = en if name == "en_us.lang" else fr if name == "fr_fr.lang" else None
            if target is None:
                continue
            with open(lang_file, "rb") as fh:
                d = parse_lang(fh.read())
            target.update(d)
            if target is en:
                for k in d:
                    origin[k] = os.path.basename(mod_dir)
    filled = Counter()
    for pala in sorted(glob.glob(os.path.join(CFG["pala_mods"], "*.pala"))):
        try:
            z = zipfile.ZipFile(pala)
        except zipfile.BadZipFile:
            continue
        for n in z.namelist():
            low = n.lower()
            if not low.endswith(".lang") or "/lang/" not in low:
                continue
            target = en if low.endswith("en_us.lang") else fr if low.endswith("fr_fr.lang") else None
            if target is None:
                continue
            for k, v in parse_lang(z.read(n)).items():
                if k not in target:
                    target[k] = v
                    filled[os.path.basename(pala)] += 1
                    if target is en:
                        origin[k] = os.path.basename(pala)
    return en, fr, origin, filled


# ---------------------------------------------------------------- textures
class Textures:
    def __init__(self):
        self.files = {}  # (domain, rel path lower) -> source descriptor
        self.by_basename = defaultdict(list)
        for mod_dir in sorted(glob.glob(os.path.join(CFG["resourcepacks_mods"], "*"))):
            if not os.path.isdir(mod_dir):
                continue
            for p in glob.glob(os.path.join(mod_dir, "assets", "*", "textures", "**", "*.png"), recursive=True):
                rel = os.path.relpath(p, os.path.join(mod_dir, "assets")).replace(os.sep, "/")
                domain, rest = rel.split("/", 1)
                self._add(domain, rest, {"file": p})
        for pala in sorted(glob.glob(os.path.join(CFG["pala_mods"], "*.pala"))):
            try:
                z = zipfile.ZipFile(pala)
            except zipfile.BadZipFile:
                continue
            for n in z.namelist():
                if n.startswith("assets/") and "/textures/" in n and n.endswith(".png"):
                    domain, rest = n[7:].split("/", 1)
                    self._add(domain, rest, {"zip": pala, "member": n}, fill_only=True)
        jar = zipfile.ZipFile(CFG["vanilla_jar"])
        for n in jar.namelist():
            if n.startswith("assets/minecraft/textures/") and n.endswith(".png"):
                self._add("minecraft", n[len("assets/minecraft/"):], {"zip": CFG["vanilla_jar"], "member": n}, fill_only=True)

    def _add(self, domain, rest, desc, fill_only=False):
        key = (domain.lower(), rest.lower())
        if fill_only and key in self.files:
            return
        self.files[key] = desc
        if rest.lower().startswith(("textures/items/", "textures/blocks/")):
            self.by_basename[(domain.lower(), os.path.basename(rest).lower())].append(key)

    def find(self, domain, path, kind):
        if not path:
            return None
        domain = (domain or "minecraft").lower()
        folders = ["items", "blocks"] if kind == "item" else ["blocks", "items"]
        for f in folders:
            key = (domain, ("textures/%s/%s.png" % (f, path)).lower())
            if key in self.files:
                return key
        return None

    def find_by_name(self, domain, name):
        cands = self.by_basename.get(((domain or "minecraft").lower(), name.lower() + ".png"), [])
        return cands[0] if len(cands) == 1 else None


# ---------------------------------------------------------------- helpers
def site_name(full_unloc):
    u = full_unloc[5:] if full_unloc.startswith("item.") else full_unloc
    return re.sub(r"[._]", "-", u)


def pretty(s):
    s = re.sub(r"^(item|tile)\.", "", s)
    s = re.sub(r"[._-]+", " ", s)
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return s.strip().title()


def main():
    reg = json.load(open(CFG["registry"], encoding="utf-8"))
    # recipe order = game registration order: vanilla first, then mods
    recipes = []
    for extra in CFG.get("extra_recipes_first", []):
        doc = json.load(open(extra, encoding="utf-8"))
        recipes += doc["recipes"]
        for rid, entry in doc.get("registry", {}).items():
            reg[rid] = entry
    removals = []
    for r in json.load(open(CFG["recipes"], encoding="utf-8"))["recipes"]:
        if r["type"] == "remove_first":
            removals.append(r)
            continue
        if any(x in r["source"]["file"] for x in EXCLUDED_SOURCES):
            continue
        recipes.append(r)
    for extra in CFG.get("extra_recipes_last", []):
        doc = json.load(open(extra, encoding="utf-8"))
        recipes += doc["recipes"]
        for rid, entry in doc.get("registry", {}).items():
            reg[rid] = entry
    # ModRecipes.removeFirstRecipeFor(X): drop the first (vanilla) recipe producing X
    for rm in removals:
        tid = (rm.get("target") or {}).get("id")
        for i, r in enumerate(recipes):
            if isinstance(r.get("output"), dict) and r["output"].get("id") == tid and r["source"]["mod"] == "minecraft-1.7.10":
                recipes.pop(i)
                break
    en, fr, lang_origin, lang_filled = load_langs()
    tex = Textures()
    old_items = {i["value"]: i for i in json.load(open(CFG["old_items"], encoding="utf-8"))}
    ah_imgs = set(os.listdir(CFG["ah_img_dir"]))
    ah_imgs_lower = {f.lower() for f in ah_imgs}  # deployment (GitHub Pages) is case-sensitive, Windows is not
    report = {"excluded_recipes": Counter(), "skipped_recipes": [], "items": {}, "lang_filled_from_pala": dict(lang_filled)}

    # lang index for fuzzy matching of unresolved registry ids
    norm_key = defaultdict(list)
    for k in en:
        m = re.match(r"^(item|tile)\.(.+)\.name$", k)
        if m:
            norm_key[re.sub(r"[^a-z0-9]", "", m.group(2).lower())].append(k)

    # tokens of item/tile lang keys, per mod lang file, for the last-resort name match
    key_tokens = []
    for k, origin_mod in lang_origin.items():
        m = re.match(r"^(item|tile)\.(.+)\.name$", k)
        if m:
            key_tokens.append((k[:-5], origin_mod.lower(), set(t for t in re.split(r"[^a-z0-9]+", m.group(2).lower()) if t)))

    def token_match(rid):
        field = rid.rsplit(".", 1)[-1]
        ftoks = set(t for t in re.split(r"[^a-z0-9]+", field.lower()) if t)
        if len(ftoks) < 2:
            return None
        mod_hint = rid.split(".")[0].lower()
        scored = []
        for key, origin_mod, toks in key_tokens:
            if mod_hint not in origin_mod.replace("-", "").replace("_", ""):
                continue
            common = ftoks & toks
            # every field token except at most one must appear, digits must match exactly
            if len(common) >= len(ftoks) - 1 and {t for t in ftoks if t.isdigit()} <= toks and {t for t in toks if t.isdigit()} <= ftoks:
                scored.append((len(common), -len(toks), key))
        scored.sort(reverse=True)
        if scored and (len(scored) == 1 or scored[0][:2] != scored[1][:2]):
            return scored[0][2]
        return None

    items = {}  # site name -> item record
    collisions = {}  # (rid, meta) -> renamed site name
    vanilla = json.load(open(CFG["vanilla_registry"], encoding="utf-8"))
    lang_order = list(en.keys())

    def vanilla_entry(rid, meta):
        name = rid[10:]
        kind = "item" if name in vanilla["item"] else "block" if name in vanilla["block"] else None
        if not kind:
            return None
        v = vanilla[kind][name]
        base = ("tile." if kind == "block" else "item.") + (v["unlocalized"] or name)
        e = reg.setdefault(rid, {"kind": kind, "modid": "minecraft", "registry": name, "unlocalized": v["unlocalized"],
                                 "texture": v["texture"], "names": {}, "synthesized": True})
        if (name, meta) in VANILLA_META_FIXED:
            e["names"][str(meta)] = VANILLA_META_FIXED[(name, meta)]
        elif name in ("fish", "cooked_fished") and meta < len(VANILLA_META[name]):
            e["names"][str(meta)] = "item.fish.%s.%s" % (VANILLA_META[name][meta], "raw" if name == "fish" else "cooked")
        elif name in VANILLA_META and meta < len(VANILLA_META[name]):
            e["names"][str(meta)] = base + "." + VANILLA_META[name][meta]
        else:
            e["names"].setdefault(str(meta), base)
        return e

    def guess_meta_name(r, meta):
        """Unresolved meta naming: use the order of '<base>.<x>' / '<base>_<x>' keys in the lang files."""
        base = ("tile." if r["kind"] == "block" else "item.") + r["unlocalized"]
        base = base.rstrip("._")
        metas_used = sorted(int(k) for k in (r.get("names") or {"0": 1}))
        for sep in ("_", ".", "-"):  # explicit numeric variants first: base_3 / base.3
            k = base + sep + str(meta)
            if k + ".name" in en or (base + sep + "0.name") in en:
                return k
        for sep in (".", "_"):
            pre = base + sep
            variants = []
            for k in lang_order:
                if k.startswith(pre) and k.endswith(".name") and "." not in k[len(pre):-5]:
                    v = k[:-5]
                    if v not in variants:
                        variants.append(v)
            if not variants:
                continue
            offset = max(0, max(metas_used) + 1 - len(variants))
            if offset <= min(metas_used) and 0 <= meta - offset < len(variants):
                return variants[meta - offset]
        return None

    def item_for(rid, meta):
        """Return site item dict for a registry id + meta (creating it once)."""
        if rid.startswith(ABSENT_MODS):
            return None, "mod absent (" + rid.split(":")[0] + ")"
        meta = 0 if meta in (None, "*") or not isinstance(meta, int) else meta
        r = reg.get(rid)
        if rid.startswith("minecraft:") and (r is None or str(meta) not in (r.get("names") or {})):
            r = vanilla_entry(rid, meta)
        if r is None:
            return None, "id absent du registre"
        flags = []
        names = r.get("names") or {}
        full = names.get(str(meta)) or names.get("0")
        unnamed = meta in (r.get("meta_unnamed") or []) or (full or "").endswith(("_", "."))
        if r.get("unlocalized") and (unnamed or (full and full + ".name" not in en and meta > 0)):
            g = guess_meta_name(r, meta)
            if g and g != full:
                full = g
                flags.append("nom de variante deviné (ordre du fichier de langue)")
        elif r.get("unlocalized") and full and full + ".name" not in en and full not in en:
            g = guess_meta_name(r, meta)
            if g and meta == 0 and g != full:
                full = g
                flags.append("nom de variante deviné (ordre du fichier de langue)")
        if not full and not r.get("unlocalized"):
            # fuzzy: field name vs lang keys
            field = rid.rsplit(".", 1)[-1]
            cands = norm_key.get(re.sub(r"[^a-z0-9]", "", field.lower()), [])
            if len(cands) == 1:
                full = cands[0][:-5]
                flags.append("nom deviné (clé de langue approchante)")
            else:
                full = token_match(rid)
                if not full:
                    return None, "nom interne introuvable"
                flags.append("nom deviné (mots communs avec une clé de langue du mod)")
        if not full:
            full = ("tile." if r["kind"] == "block" else "item.") + r["unlocalized"]
        name = site_name(full)
        if rid.startswith("ironchest.") and full.startswith(("tile.ironchest:", "item.ironchest:")):
            name = full.split(":", 1)[1]  # legacy site naming for Iron Chests (IRON, GOLD, DIAMOND...)
        if name in items:
            prev = items[name]
            prev_r = reg.get(prev["_rid"], {})
            same = (prev["_rid"] == rid) or not (
                (rid.startswith("minecraft:") and prev["_rid"].startswith("minecraft:") and prev["_rid"] != rid)
                or (r.get("texture") and prev_r.get("texture") and r.get("texture") != prev_r.get("texture")))
            if same:
                return prev, None
            key2 = (rid, meta)
            if key2 in collisions:
                return items[collisions[key2]], None
            alt = name + "-" + re.sub(r"[._:]", "-", (r.get("registry") or rid.rsplit(".", 1)[-1]))
            report.setdefault("name_collisions", []).append({"name": name, "kept": items[name]["_rid"], "other": rid, "meta": meta, "renamed_to": alt})
            collisions[key2] = alt
            name = alt
            if name in items:
                return items[name], None
            flags.append("nom en collision avec un autre item, renommé")
        # translations
        key = full + ".name"
        base_full = re.sub(r"-\d+$", "", full)
        label = en.get(key) or en.get(full) or en.get(base_full + ".name")
        label2 = fr.get(key) or fr.get(full) or fr.get(base_full + ".name")
        if not label:
            flags.append("pas de traduction EN")
            label = pretty(full)
        if not label2:
            flags.append("pas de traduction FR")
            label2 = label
        # texture
        tex_key = None
        domain = r.get("modid") or ("minecraft" if rid.startswith("minecraft:") else None)
        if rid.startswith("minecraft:"):
            regname = rid[10:]
            if regname in VANILLA_META_TEX:
                folder, lst = VANILLA_META_TEX[regname]
                t = lst[meta] if meta < len(lst) else lst[0]
                tex_key = tex.find("minecraft", t, "item" if folder == "items" else "block")
            if not tex_key:
                t = r.get("texture") or VANILLA_BLOCK_TEX.get(regname)
                tex_key = tex.find("minecraft", t, r["kind"])
        else:
            tex_key = tex.find(domain or "palamod", r.get("texture"), r["kind"])
            if not tex_key and r.get("texture") and not domain:
                for d in ("palamod", "minecraft"):
                    tex_key = tex.find(d, r["texture"], r["kind"])
                    if tex_key:
                        break
            if not tex_key:
                base = re.sub(r"^(item|tile)\.", "", base_full).split(".")[-1]
                for d in ([domain] if domain else []) + ["palamod"]:
                    tex_key = tex.find_by_name(d, base) or tex.find_by_name(d, rid.rsplit(".", 1)[-1])
                    if tex_key:
                        flags.append("texture devinée par nom de fichier")
                        break
        # image: reuse legacy image for the same item when it exists (nicer isometric renders for blocks)
        img, img_src = None, None
        old = old_items.get(name)
        if old and old.get("img") in ah_imgs and old["img"] != UNKNOWN_IMG:
            img, img_src = old["img"], "existante"
        elif tex_key:
            base = os.path.splitext(os.path.basename(tex_key[1]))[0]
            img = base + ".webp"
            if img.lower() in ah_imgs_lower:
                img = tex_key[0] + "_" + base + ".webp"
            img_src = "texture"
        else:
            img, img_src = UNKNOWN_IMG, "aucune"
            flags.append("pas de texture")
        rec = {"value": name, "label": label, "label2": label2, "img": img,
               "_rid": rid, "_meta": meta, "_unloc": full, "_tex": tex_key, "_img_src": img_src, "_flags": flags}
        items[name] = rec
        return rec, None

    def resolve_ing(ing):
        if ing is None:
            return None, None
        if isinstance(ing, dict) and "ore" in ing:
            od = ORE_DICT.get(ing["ore"])
            if not od:
                return None, "OreDict inconnu: " + ing["ore"]
            return item_for(od[0], od[1])
        if isinstance(ing, dict) and "id" in ing:
            return item_for(ing["id"], ing.get("meta", 0))
        return None, "ingrédient non résolu: " + json.dumps(ing, ensure_ascii=False)[:80]

    # ------------------------------------------------------------ convert recipes
    recipe_ids_seen = set()
    candidates = defaultdict(list)  # output name -> list of converted crafts
    for idx, r in enumerate(recipes):
        t = r["type"]
        if t == "customnpcs_carpentry" and r.get("global") is True:
            t = "shaped"
        if t in EXCLUDED_TYPES:
            report["excluded_recipes"][t] += 1
            continue
        table = TABLE_OF.get(t)
        src = "%s:%s" % (r["source"]["file"], r["source"]["line"])
        out = r.get("output")
        if not isinstance(out, dict) or "id" not in out:
            report["skipped_recipes"].append({"source": src, "reason": "sortie non résolue"}); continue
        recipe_ids_seen.add(out["id"])
        out_item, err = item_for(out["id"], out.get("meta", 0))
        if err:
            report["skipped_recipes"].append({"source": src, "reason": "sortie: " + err, "id": out["id"]}); continue
        count = out.get("count", 1)
        if not isinstance(count, int):
            count = 1
        slots = [None] * 9
        problem = None
        if t in ("shaped", "shaped_ore", "custom_shaped"):
            pattern = r.get("pattern") or []
            if not pattern or len(pattern) > 3 or any(len(row) > 3 for row in pattern):
                problem = "motif absent ou > 3x3"
            else:
                for y, row in enumerate(pattern):
                    for x, c in enumerate(row):
                        if c == " ":
                            continue
                        if c not in r.get("key", {}):
                            # undefined key letter: Minecraft leaves that slot empty
                            report.setdefault("undefined_keys", []).append({"source": src, "key": c, "output": out_item["value"]})
                            continue
                        ing, e = resolve_ing(r.get("key", {}).get(c))
                        if e or ing is None:
                            problem = e or "clé manquante " + c; break
                        slots[y * 3 + x] = ing
                    if problem:
                        break
        else:
            if t in ("shapeless", "shapeless_ore"):
                ings = r.get("ingredients") or []
            elif t == "smelting":
                ings = [r.get("input")]
                inp = r.get("input") or {}
                if isinstance(inp, dict) and re.search(r"ore", reg.get(inp.get("id", ""), {}).get("unlocalized") or inp.get("id", ""), re.I):
                    report["excluded_recipes"]["smelting de minerai (lingot = matière de base)"] += 1
                    continue
            else:
                ings = r.get("inputs") or []
            if len(ings) > 9:
                problem = "plus de 9 ingrédients"
            for i, ingd in enumerate(ings[:9]):
                ing, e = resolve_ing(ingd)
                if e or ing is None:
                    problem = e or "ingrédient vide"; break
                slots[i] = ing
        if problem:
            report["skipped_recipes"].append({"source": src, "reason": problem, "output": out_item["value"]}); continue
        if table == "palamachine":
            # PaladiumMachineContainer slot positions, clockwise from the top: 0, 3, 4, 2, 1
            # (the site draws slot1..slot5 clockwise from the top)
            slots = [slots[i] for i in (0, 3, 4, 2, 1)] + slots[5:]
        candidates[out_item["value"]].append({"table": table, "slots": slots, "count": count, "source": src,
                                              "conditional": bool(r.get("conditions")), "idx": idx,
                                              "mod_rank": 0 if r["source"]["mod"].startswith("minecraft") else 1 if r["source"]["mod"].startswith("PalaMod") else 2})

    # ------------------------------------------------------------ pick one recipe per item + break cycles
    chosen = {}
    for name, cands in candidates.items():
        if name in BASE_ITEMS:
            continue
        # same table: vanilla first, then PalaMod (core recipes), then the other mods, in registration order
        cands.sort(key=lambda c: (TABLE_PRIORITY.index(c["table"]), c["mod_rank"], c["idx"]))
        # drop self-referencing recipes (e.g. dye recolor)
        usable = [c for c in cands if all(s is None or s["value"] != name for s in c["slots"])]
        if usable:
            chosen[name] = usable
    report["duplicates"] = {n: len(c) for n, c in chosen.items() if len(c) > 1}

    def deps(name):
        c = chosen.get(name)
        return set() if not c else {s["value"] for s in c[0]["slots"] if s}

    broken = []
    changed = True
    while changed:
        changed = False
        state = {}
        stack_path = []

        def dfs(n):
            nonlocal changed
            state[n] = 1
            stack_path.append(n)
            for d in deps(n):
                if state.get(d) == 1:
                    cyc = stack_path[stack_path.index(d):]
                    # break the recipe with the fewest filled slots (decompression: block -> 9 ingots)
                    victim = min(cyc, key=lambda x: (sum(1 for s in chosen[x][0]["slots"] if s), -chosen[x][0]["count"]))
                    broken.append({"cycle": cyc, "removed_recipe_of": victim, "source": chosen[victim][0]["source"]})
                    chosen[victim].pop(0)
                    if not chosen[victim]:
                        del chosen[victim]
                    changed = True
                    return True
                if state.get(d) is None and dfs(d):
                    return True
            state[n] = 2
            stack_path.pop()
            return False

        for n in list(chosen):
            if state.get(n) is None:
                if dfs(n):
                    break
    report["cycles_broken"] = broken

    # ------------------------------------------------------------ enumerated items (every registered item of every mod)
    if CFG.get("enumerate"):
        for rid, r in list(reg.items()):
            if r.get("error") or not r.get("names"):
                continue
            if rid.startswith("minecraft:") and r.get("kind") == "block" and r.get("registry") in VANILLA_NO_ITEM:
                continue
            for mt in sorted(int(k) for k in r["names"]):
                if mt in (r.get("probed_metas") or []) and (r["names"][str(mt)] + ".name") not in en:
                    continue
                existed = None
                full = r["names"][str(mt)]
                before = set(items)
                rec, err = item_for(rid, mt)
                if rec is None or rec["value"] in before:
                    continue
                rec["_enumerated"] = True
                if "pas de traduction EN" in rec["_flags"] and rec["value"] not in old_items:
                    report.setdefault("dropped_technical", []).append({"name": rec["value"], "rid": rid})
                    del items[rec["value"]]
    # legacy items not reached by the static enumeration (registered through lists/maps/loops):
    # kept only when a current lang key produces exactly the same site name (proof the item still exists)
    by_site = {}
    for k in en:
        mm = re.match(r"^((?:item|tile)\..+)\.name$", k)
        if mm:
            by_site.setdefault(site_name(mm.group(1)), mm.group(1))
    for name, old in old_items.items():
        if name in items or name in set(CFG.get("vanished_items", [])) or name == "air":
            continue
        full = by_site.get(name)
        if not full:
            report.setdefault("legacy_dropped", []).append(name)
            continue
        label = en.get(full + ".name") or old["label"]
        label2 = fr.get(full + ".name") or label
        img = old["img"] if old.get("img") in ah_imgs else UNKNOWN_IMG
        base = full.split(".")[-1]
        tex_key = None
        if img == UNKNOWN_IMG:
            for d in ("palamod", "minecraft"):
                tex_key = tex.find_by_name(d, base)
                if tex_key:
                    b = os.path.splitext(os.path.basename(tex_key[1]))[0]
                    img = b + ".webp" if (b + ".webp").lower() not in ah_imgs_lower else tex_key[0] + "_" + b + ".webp"
                    break
        items[name] = {"value": name, "label": label, "label2": label2, "img": img, "_rid": "lang:" + full, "_meta": 0,
                       "_unloc": full, "_tex": tex_key, "_img_src": "existante" if img == old.get("img") else ("texture" if tex_key else "aucune"),
                       "_flags": ["retrouvé via l'ancien items.json + clé de langue actuelle"], "_enumerated": True}

    # items the user confirmed as removed from the game (had a recipe before, none in current code)
    vanished = set(CFG.get("vanished_items", []))
    used_as_ingredient = {s["value"] for cs in chosen.values() for c in cs[:1] for s in c["slots"] if s}
    for name in sorted(vanished):
        if name in items and name not in used_as_ingredient and name not in chosen:
            report.setdefault("removed_vanished", []).append(name)
            del items[name]

    # ------------------------------------------------------------ outputs
    def site_item(rec):
        return {"item_name": rec["value"], "us_trad": rec["label"], "fr_trad": rec["label2"], "img": rec["img"]}

    crafts = []
    for name in sorted(items, key=str.lower):
        rec = items[name]
        c = chosen.get(name)
        if c:
            c = c[0]
            entry = {"item": site_item(rec), "table": c["table"]}
            for i in range(9):
                entry["slot%d" % (i + 1)] = site_item(c["slots"][i]) if c["slots"][i] else dict(AIR)
            entry["count"] = c["count"]
        else:
            entry = {"item": site_item(rec), "table": "crafting table"}
            for i in range(9):
                entry["slot%d" % (i + 1)] = dict(AIR)
            entry["count"] = 1
        crafts.append(entry)
    out_items = [{k: items[n][k] for k in ("value", "label", "label2", "img")} for n in sorted(items, key=str.lower)]

    todo = {}
    for rec in items.values():
        if rec["_img_src"] == "texture":
            entry = tex.files[rec["_tex"]] | {"texture": "%s:%s" % rec["_tex"]}
            kind = "block" if rec["_unloc"].startswith("tile.") else "item"
            entry["kind"] = kind
            if kind == "block":
                # sibling faces used by the isometric renderer (same naming as misc-scripts/rendererIsometric.js)
                domain, rel = rec["_tex"]
                base = re.sub(r"_(top|side|front)(?=\.png$)", "", rel)
                faces = {}
                for face in ("top", "side", "front"):
                    k = (domain, base[:-4] + "_" + face + ".png")
                    if k in tex.files:
                        faces[face] = tex.files[k]
                if faces:
                    entry["faces"] = faces
            todo[rec["img"]] = entry
    json.dump(out_items, open(os.path.join(OUT, "items.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(crafts, open(os.path.join(OUT, "crafts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump([{"dest": k, **v} for k, v in sorted(todo.items())], open(os.path.join(OUT, "images_todo.json"), "w", encoding="utf-8"), indent=1)

    report["items"] = {n: {"rid": r["_rid"], "meta": r["_meta"], "unlocalized": r["_unloc"], "img_src": r["_img_src"],
                           "texture": "%s:%s" % r["_tex"] if r["_tex"] else None, "flags": r["_flags"]} for n, r in items.items()}
    report["excluded_recipes"] = dict(report["excluded_recipes"])
    report["summary"] = {
        "items": len(items), "crafts_with_recipe": sum(1 for n in items if n in chosen),
        "items_without_recipe": sum(1 for n in items if n not in chosen),
        "img_existing": sum(1 for r in items.values() if r["_img_src"] == "existante"),
        "img_from_texture": len(todo), "img_missing": sum(1 for r in items.values() if r["_img_src"] == "aucune"),
        "no_en": sum(1 for r in items.values() if "pas de traduction EN" in r["_flags"]),
        "no_fr": sum(1 for r in items.values() if "pas de traduction FR" in r["_flags"]),
        "skipped_recipes": len(report["skipped_recipes"]), "cycles_broken": len(broken),
    }
    json.dump(report, open(os.path.join(OUT, "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(report["summary"], indent=1))
    print("excluded:", report["excluded_recipes"])


if __name__ == "__main__":
    main()
