"""Regenerate public/data/items.json + crafts.json (and new AH_img images) from the game files.

Usage (from the repository root):
    python -I scripts/craft-data/build_craft_data.py --sources <decompiled mods dir> [--paladium <.paladium dir>]
                                                     [--work-dir <dir>] [--config <config.json>] [--write]

  --sources    folder with one <Mod>-<version>/src per decompiled mod (CFR output)
  --paladium   Paladium game folder (default: %APPDATA%/.paladium); the 1.7.10 jar, assets/, resourcepacks/mods
               (extracted mods with their assets) and mods/*.pala are read from it
  --work-dir   intermediate files, report.md, models-sheet.png (default: scripts/craft-data/.work, git-ignored)
  --config     data decisions only, no paths (default: scripts/craft-data/config.json)
  --write      copy items/crafts JSON into public/data and the new images into public/AH_img
               (existing images are never overwritten)

Without --write nothing in public/ changes. See README.md for the details of each step.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = [sys.executable, "-I"]


def run(*args):
    print("$", " ".join(str(a) for a in args))
    subprocess.run([str(a) for a in args], check=True)


def find_one(root, pattern, what):
    hits = sorted(glob.glob(os.path.join(root, pattern), recursive=True))
    if not hits:
        sys.exit("cannot find %s (%s) under %s" % (what, pattern, root))
    return hits[-1]  # highest version when several mod versions are present


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sources", required=True, help="decompiled mods folder (<Mod>-<version>/src)")
    ap.add_argument("--paladium", default=os.path.join(os.environ.get("APPDATA", ""), ".paladium"),
                    help="Paladium game folder (default: %%APPDATA%%/.paladium)")
    ap.add_argument("--work-dir", default=os.path.join(HERE, ".work"))
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    game = os.path.abspath(a.paladium)
    paths = {
        "decompiled_sources": os.path.abspath(a.sources),
        "vanilla_jar": os.path.join(game, "versions", "1.7.10", "1.7.10.jar"),
        "assets_index": os.path.join(game, "assets", "indexes", "1.7.10.json"),
        "assets_objects": os.path.join(game, "assets", "objects"),
        "resourcepacks_mods": os.path.join(game, "resourcepacks", "mods"),
        "pala_mods": os.path.join(game, "mods"),
    }
    for k, p in paths.items():
        if not os.path.exists(p):
            sys.exit("%s not found: %s" % (k, p))
    return a, paths


def main():
    args, paths = parse_args()
    write = args.write
    cfg = json.load(open(args.config, encoding="utf-8"))
    cfg.update(paths)
    repo = os.path.abspath(os.path.join(HERE, "..", ".."))
    work = os.path.abspath(args.work_dir)
    os.makedirs(work, exist_ok=True)
    w = lambda name: os.path.join(work, name)  # noqa: E731
    src = cfg["decompiled_sources"]

    # 1. recipes from the decompiled mod sources
    run(*PY, os.path.join(HERE, "extract_recipes.py"), src, w("recipes.json"), os.path.join(HERE, "vanilla_map.json"))
    # 2. vanilla registry + vanilla recipes from the 1.7.10 jar bytecode
    run(*PY, os.path.join(HERE, "vanilla_registry.py"), cfg["vanilla_jar"], w("vanilla_registry.json"))
    run(*PY, os.path.join(HERE, "vanilla_recipes.py"), cfg["vanilla_jar"], w("vanilla_registry.json"), w("vanilla_recipes.json"))
    # 3. data-driven mod recipes (enums / maps)
    run(*PY, os.path.join(HERE, "ironchest_recipes.py"),
        os.path.dirname(find_one(src, "*/src/cpw/mods/ironchest/IronChestType.java", "IronChest sources")), w("ironchest_recipes.json"))
    run(*PY, os.path.join(HERE, "concrete_recipes.py"),
        find_one(src, "PalaMod-*/src/**/back2future/lib/EnumDyeColor.java", "PalaMod EnumDyeColor"), w("concrete_recipes.json"))
    # 4. registry: Java field -> unlocalized name / texture (all items of all mods)
    run(*PY, os.path.join(HERE, "registry.py"), cfg["decompiled_sources"],
        ",".join([w("recipes.json"), w("vanilla_recipes.json"), w("ironchest_recipes.json")]),
        w("vanilla_registry.json"), w("registry.json"), "--all")
    # 5. assemble items/crafts with lang files + textures, then the diff report against the current data
    assemble_cfg = {
        "recipes": w("recipes.json"), "registry": w("registry.json"), "vanilla_registry": w("vanilla_registry.json"),
        "extra_recipes_first": [w("vanilla_recipes.json")],
        "extra_recipes_last": [w("ironchest_recipes.json"), w("concrete_recipes.json")],
        "vanilla_jar": cfg["vanilla_jar"], "assets_index": cfg["assets_index"], "assets_objects": cfg["assets_objects"],
        "resourcepacks_mods": cfg["resourcepacks_mods"], "pala_mods": cfg["pala_mods"],
        "old_items": os.path.join(repo, "public", "data", "items.json"),
        "old_crafts": os.path.join(repo, "public", "data", "crafts.json"),
        "ah_img_dir": os.path.join(repo, "public", "AH_img"),
        "out_dir": w("out"), "enumerate": True, "vanished_items": cfg.get("vanished_items", []),
        **({"base_items": cfg["base_items"]} if "base_items" in cfg else {}),
    }
    json.dump(assemble_cfg, open(w("assemble_config.json"), "w", encoding="utf-8"), indent=1)
    run(*PY, os.path.join(HERE, "assemble.py"), w("assemble_config.json"))
    run(*PY, os.path.join(HERE, "diff_report.py"), w("assemble_config.json"))
    # 6. images: stage the PNG textures, convert to WebP with sharp
    shutil.rmtree(w("out/png"), ignore_errors=True)
    shutil.rmtree(w("out/webp"), ignore_errors=True)
    run(*PY, os.path.join(HERE, "stage_images.py"), w("out/images_todo.json"), w("out/png"))
    run("node", os.path.join(HERE, "convert-images.mjs"), w("out/png"), w("out/webp"))
    # 7. 3D items: GeckoLib/Bedrock models rendered with three.js; their image replaces the flat texture / UV map
    run(*PY, os.path.join(HERE, "match_models.py"), cfg["resourcepacks_mods"], cfg["decompiled_sources"],
        w("out/report.json"), w("out/items.json"), w("models.json"))
    # model_excluded: "name" drops every 3D render of the item, "name:geo" only its GeckoLib match (Java model allowed)
    excluded = set(cfg.get("model_excluded", []))
    matches = json.load(open(w("models.json"), encoding="utf-8"))
    matches["matches"] = {k: v for k, v in matches["matches"].items() if k not in excluded and k + ":geo" not in excluded}
    json.dump(matches, open(w("models.json"), "w", encoding="utf-8"), indent=1)
    # Java ModelBase models (Blockbench Java exports) converted to Bedrock geometry for the same renderer
    shutil.rmtree(w("java_geo"), ignore_errors=True)
    run(*PY, os.path.join(HERE, "java_models.py"), cfg["decompiled_sources"], cfg["resourcepacks_mods"], cfg["pala_mods"],
        w("out/report.json"), w("out/items.json"), w("models.json"), w("java_geo"))
    matches = json.load(open(w("models.json"), encoding="utf-8"))
    matches["matches"] = {k: v for k, v in matches["matches"].items() if k not in excluded}
    matches["excluded"] = sorted(excluded)
    json.dump(matches, open(w("models.json"), "w", encoding="utf-8"), indent=1)
    try:
        run("node", os.path.join(HERE, "render-models.mjs"), w("models.json"), w("out/webp"), "128")
    except subprocess.CalledProcessError:
        # headless Chromium / V8 occasionally dies on a long batch: one retry
        run("node", os.path.join(HERE, "render-models.mjs"), w("models.json"), w("out/webp"), "128")
    run("node", os.path.join(HERE, "contact-sheet.mjs"), w("models.json"), w("out/webp"), os.path.join(repo, "public", "AH_img"),
        w("models-sheet.png"))
    imgs = {k: v["img"] for k, v in matches["matches"].items() if os.path.exists(w("out/webp/" + v["img"]))}
    items = json.load(open(w("out/items.json"), encoding="utf-8"))
    for it in items:
        if it["value"] in imgs:
            it["img"] = imgs[it["value"]]
    json.dump(items, open(w("out/items.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    crafts = json.load(open(w("out/crafts.json"), encoding="utf-8"))
    for c in crafts:
        for k in ["item"] + ["slot%d" % i for i in range(1, 10)]:
            if c[k]["item_name"] in imgs:
                c[k]["img"] = imgs[c[k]["item_name"]]
    json.dump(crafts, open(w("out/crafts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("3D renders applied:", len(imgs), "sheet:", w("models-sheet.png"))
    print("report:", w("out/report.md"))

    if write:
        for name in ("items.json", "crafts.json"):
            shutil.copyfile(w("out/" + name), os.path.join(repo, "public", "data", name))
        ah = os.path.join(repo, "public", "AH_img")
        added = 0
        for f in os.listdir(w("out/webp")):
            dest = os.path.join(ah, f)
            if not os.path.exists(dest):
                shutil.copyfile(os.path.join(w("out/webp"), f), dest)
                added += 1
        print("written: items.json, crafts.json, %d new images" % added)


if __name__ == "__main__":
    main()
