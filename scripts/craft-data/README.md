# Craft data pipeline

Regenerates `public/data/items.json`, `public/data/crafts.json` and the missing textures in `public/AH_img`
from the game files (decompiled mod sources, mod assets, Minecraft 1.7.10 jar). Nothing is hand-written: every
recipe and item comes from the code, every name from the `.lang` files, every new image from a texture.

```bash
# from the repository root (Python 3.10+, Node with the project's node_modules)
python -I scripts/craft-data/build_craft_data.py --sources <decompiled mods dir>           # dry run -> .work/out + report.md
python -I scripts/craft-data/build_craft_data.py --sources <decompiled mods dir> --write   # copy into public/
```

Run the dry run against the **committed** data: `report.md` compares the generated files with the current
`public/data` (and the legacy-item recovery uses the current `items.json`).

## Parameters

| parameter | what |
|---|---|
| `--sources` (required) | folder with one `<Mod>-<version>/src` per decompiled mod (CFR output) |
| `--paladium` | Paladium game folder, default `%APPDATA%/.paladium`. Read from it: `versions/1.7.10/1.7.10.jar` (vanilla names, textures, recipes, EN lang), `assets/` (vanilla FR lang), `resourcepacks/mods/` (extracted mods with their `assets/`), `mods/*.pala` (zip fallback for lang/textures) |
| `--work-dir` | intermediate files, `report.md`, `models-sheet.png`; default `scripts/craft-data/.work` (git-ignored) |
| `--config` | data decisions, default `scripts/craft-data/config.json` |
| `--write` | copy the result into `public/data` and the new images into `public/AH_img` |

`config.json` holds only data decisions, no paths:

| key | what |
|---|---|
| `vanished_items` | items whose recipe no longer exists in the code and that were confirmed removed from the game |
| `base_items` | optional: raw materials never given a recipe (default: ingots / gems, like the legacy data) |
| `model_excluded` | 3D renders to drop (see step 8) |

## Steps

1. `extract_recipes.py` – static parse of every recipe registration in the mod sources (GameRegistry, ore
   recipes, Paladium machine, grinder, alchemy creator, cauldron…), unrolling simple `for` loops.
2. `vanilla_registry.py`, `vanilla_recipes.py` – read the obfuscated 1.7.10 bytecode: registry name ->
   unlocalized name / texture, and run `CraftingManager` / `FurnaceRecipes` in a tiny JVM interpreter.
3. `ironchest_recipes.py`, `concrete_recipes.py` – data-driven recipes (enums / maps).
4. `registry.py --all` – resolves every Java field holding an Item/Block (`ItemsRegister.PALADIUM_INGOT`, array
   elements, holders…) to its unlocalized name, texture and meta-dependent names by interpreting constructors.
5. `assemble.py` – site names (`item.` dropped, `tile.` kept, `.`/`_` -> `-`), EN/FR labels from the lang files,
   textures, one recipe per item (vanilla > PalaMod > other mods), compression cycles broken, site table format.
6. `diff_report.py` – `report.md`: differences with the current data, items to check, skipped recipes.
7. `stage_images.py` + `convert-images.mjs` – texture PNG -> lossless WebP. Blocks whose texture is 16x16 and
   fully opaque get the isometric render of `misc-scripts/rendererIsometric.js` (same transforms, 96x105 output,
   `_top`/`_side`/`_front` faces, same exclusion list), re-implemented on top of sharp so no `canvas` dependency is
   needed. Everything else (items, transparent or model textures) stays flat; existing images are never replaced.

8. `match_models.py` + `render-models.mjs` – items drawn in game with a GeckoLib/Bedrock model (Lindworm) get a
   3D render instead of their flat texture / UV map: three.js in headless Chromium (Playwright), Blockbench import
   conventions, same 3/4 view as the block renders, 128x128 `model_<domain>_<path>.webp`. Items are matched to
   models by the words of the model path (same mod only), plus `CODE_LINKS` for paths built with a runtime value;
   `java_models.py` does the same for Java `ModelBase` models (Blockbench "Java" exports): the renderer is found
   from the client proxies (`registerItemRenderer`, block -> TileEntity -> `bindTileEntitySpecialRenderer`) or by
   name, the model is parsed and converted to Bedrock geometry; renderers indexed by meta are supported.
   `config.json > model_excluded` lists wrong renders: `"name"` drops every 3D render of the item, `"name:geo"` only
   its GeckoLib match. `contact-sheet.mjs` writes `.work/models-sheet.png` (current image vs render) for review.

Known limits are listed in `report.md` (custom `IRecipe` classes, carpentry/auto-crafter recipes the site cannot
display, names guessed from the lang files, items without texture).
