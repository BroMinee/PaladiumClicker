"""Vanilla 1.7.10 meta sub-names (shared)."""

COLORS_WOOL = ["white", "orange", "magenta", "lightBlue", "yellow", "lime", "pink", "gray", "silver", "cyan", "purple", "blue", "brown", "green", "red", "black"]
VANILLA_META = {
    # registry name: list of sub-names per meta (unlocalized = base + "." + sub)
    "planks": ["oak", "spruce", "birch", "jungle", "acacia", "big_oak"],
    "wooden_slab": ["oak", "spruce", "birch", "jungle", "acacia", "big_oak"],
    "log": ["oak", "spruce", "birch", "jungle"],
    "log2": ["acacia", "big_oak"],
    "leaves": ["oak", "spruce", "birch", "jungle"],
    "sapling": ["oak", "spruce", "birch", "jungle", "acacia", "roofed_oak"],
    "stonebrick": ["default", "mossy", "cracked", "chiseled"],
    "sandstone": ["default", "chiseled", "smooth"],
    "quartz_block": ["default", "chiseled", "lines"],
    "sand": ["default", "red"],
    "dirt": ["default", "default", "podzol"],
    "stone_slab": ["stone", "sand", "wood", "cobble", "brick", "smoothStoneBrick", "netherBrick", "quartz"],
    "wool": COLORS_WOOL, "carpet": COLORS_WOOL, "stained_hardened_clay": COLORS_WOOL,
    "stained_glass": COLORS_WOOL, "stained_glass_pane": COLORS_WOOL,
    "dye": list(reversed(COLORS_WOOL)),
    "skull": ["skeleton", "wither", "zombie", "char", "creeper"],
    "double_plant": ["sunflower", "syringa", "grass", "fern", "rose", "paeonia"],
    "tallgrass": ["shrub", "grass", "fern"],
    "red_flower": ["poppy", "blueOrchid", "allium", "houstonia", "tulipRed", "tulipOrange", "tulipWhite", "tulipPink", "oxeyeDaisy"],
    "yellow_flower": ["dandelion"],
    "anvil": ["intact", "slightlyDamaged", "veryDamaged"],
    "cobblestone_wall": ["normal", "mossy"],
    "monster_egg": ["stone", "cobble", "brick", "mossybrick", "crackedbrick", "chiseledbrick"],
    "fish": ["cod", "salmon", "clownfish", "pufferfish"],
    "cooked_fished": ["cod", "salmon"],
}
VANILLA_META_FIXED = {("coal", 1): "item.charcoal", ("golden_apple", 1): "item.appleGold"}


