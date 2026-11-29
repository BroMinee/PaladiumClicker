"""Compare generated items/crafts with the legacy PaladiumClicker data and write a markdown report.

Usage: python -I diff_report.py <config.json>
"""
import json
import os
import sys
from collections import Counter

CFG = json.load(open(sys.argv[1], encoding="utf-8"))
OUT = CFG["out_dir"]


def load(p):
    return json.load(open(p, encoding="utf-8"))


def ingredients(c):
    cnt = Counter()
    for i in range(1, 10):
        s = c.get("slot%d" % i) or {}
        if s.get("item_name") and s["item_name"] != "air":
            cnt[s["item_name"]] += 1
    return cnt


def main():
    old_items = {i["value"]: i for i in load(CFG["old_items"])}
    new_items = {i["value"]: i for i in load(os.path.join(OUT, "items.json"))}
    old_crafts = {c["item"]["item_name"]: c for c in load(CFG["old_crafts"])}
    new_crafts = {c["item"]["item_name"]: c for c in load(os.path.join(OUT, "crafts.json"))}
    rep = load(os.path.join(OUT, "report.json"))

    common = sorted(set(old_items) & set(new_items))
    only_new = sorted(set(new_items) - set(old_items))
    only_old = sorted(set(old_items) - set(new_items))
    old_craftable = {n for n, c in old_crafts.items() if ingredients(c)}
    lost_craftable = sorted(n for n in only_old if n in old_craftable)

    label_changes, img_changes = [], []
    for n in common:
        o, w = old_items[n], new_items[n]
        if o["label"] != w["label"] or o["label2"] != w["label2"]:
            label_changes.append((n, o["label"], w["label"], o["label2"], w["label2"]))
        if o["img"] != w["img"]:
            img_changes.append((n, o["img"], w["img"]))

    recipe_same = recipe_changed = recipe_added = recipe_removed = 0
    changed_list, removed_list, added_list = [], [], []
    for n in common:
        oc, nc = old_crafts.get(n), new_crafts.get(n)
        oi, ni = (ingredients(oc) if oc else Counter()), (ingredients(nc) if nc else Counter())
        if not oi and not ni:
            continue
        if oi and not ni:
            recipe_removed += 1; removed_list.append((n, oc["table"], dict(oi)))
        elif ni and not oi:
            recipe_added += 1; added_list.append((n, nc["table"], dict(ni)))
        elif oi == ni and oc["table"] == nc["table"]:
            recipe_same += 1
        else:
            recipe_changed += 1; changed_list.append((n, oc["table"], dict(oi), nc["table"], dict(ni), oc["count"], nc["count"]))

    s = rep["summary"]
    L = []
    L.append("# Rapport de régénération des items / crafts\n")
    L.append("## Synthèse\n")
    L.append("| | Ancien | Nouveau |\n|---|---|---|")
    L.append("| Items | %d | %d |" % (len(old_items), len(new_items)))
    L.append("| Items avec recette | %d | %d |" % (len(old_craftable), s["crafts_with_recipe"]))
    L.append("")
    L.append("- Items communs : **%d** · uniquement nouveaux : **%d** · uniquement anciens : **%d** (dont **%d** avaient une recette)" % (len(common), len(only_new), len(only_old), len(lost_craftable)))
    L.append("- Recettes des items communs : %d identiques, %d modifiées, %d ajoutées, %d retirées" % (recipe_same, recipe_changed, recipe_added, recipe_removed))
    L.append("- Images : %d réutilisées depuis AH_img, %d à générer depuis les textures, %d sans texture (unknown.webp)" % (s["img_existing"], s["img_from_texture"], s["img_missing"]))
    L.append("- Traductions manquantes : %d EN, %d FR" % (s["no_en"], s["no_fr"]))
    L.append("- Recettes extraites ignorées : %d · exclues par type : %s" % (s["skipped_recipes"], ", ".join("%s=%d" % kv for kv in rep["excluded_recipes"].items())))
    L.append("- Cycles cassés (compression/décompression) : %d\n" % s["cycles_broken"])

    def table(title, header, rows, limit=400):
        L.append("## %s (%d)\n" % (title, len(rows)))
        if not rows:
            L.append("_aucun_\n"); return
        L.append("| " + " | ".join(header) + " |")
        L.append("|" + "---|" * len(header))
        for r in rows[:limit]:
            L.append("| " + " | ".join(str(x).replace("|", "/") for x in r) + " |")
        if len(rows) > limit:
            L.append("| … %d de plus | |" % (len(rows) - limit))
        L.append("")

    table("Anciens items craftables absents du nouveau fichier", ["item", "table", "ingrédients (ancien)"],
          [(n, old_crafts[n]["table"], ", ".join("%s×%d" % kv for kv in ingredients(old_crafts[n]).items())) for n in lost_craftable])
    table("Recettes modifiées", ["item", "ancien", "nouveau", "count ancien→nouveau"],
          [(n, "%s: %s" % (ot, ", ".join("%s×%d" % kv for kv in oi.items())), "%s: %s" % (nt, ", ".join("%s×%d" % kv for kv in ni.items())), "%s→%s" % (oc, ncnt))
           for n, ot, oi, nt, ni, oc, ncnt in changed_list])
    table("Recettes retirées (l'item existe toujours, sans recette)", ["item", "table", "ingrédients (ancien)"],
          [(n, t, ", ".join("%s×%d" % kv for kv in i.items())) for n, t, i in removed_list])
    table("Recettes ajoutées sur des items existants", ["item", "table", "ingrédients"],
          [(n, t, ", ".join("%s×%d" % kv for kv in i.items())) for n, t, i in added_list])
    table("Nouveaux items", ["item", "EN", "FR", "img", "remarques"],
          [(n, new_items[n]["label"], new_items[n]["label2"], new_items[n]["img"], "; ".join(rep["items"][n]["flags"])) for n in only_new])
    table("Noms modifiés", ["item", "EN ancien", "EN nouveau", "FR ancien", "FR nouveau"], label_changes)
    table("Images modifiées", ["item", "ancienne", "nouvelle"], img_changes)
    table("Items à vérifier (nom/texture devinés ou manquants)", ["item", "remarques"],
          [(n, "; ".join(v["flags"])) for n, v in sorted(rep["items"].items()) if v["flags"]])
    table("Recettes extraites ignorées", ["source", "raison", "sortie"],
          [(x["source"], x["reason"], x.get("output") or x.get("id", "")) for x in rep["skipped_recipes"]])
    table("Cycles cassés", ["recette retirée de", "cycle"],
          [(b["removed_recipe_of"], " → ".join(b["cycle"])) for b in rep["cycles_broken"]])
    table("Items avec plusieurs recettes (seule la première est utilisée)", ["item", "nb recettes"],
          sorted(rep["duplicates"].items()))
    L.append("## Anciens items absents (sans recette) — %d\n" % (len(only_old) - len(lost_craftable)))
    L.append(", ".join("`%s`" % n for n in only_old if n not in old_craftable) + "\n")

    with open(os.path.join(OUT, "report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))
    print("common", len(common), "only_new", len(only_new), "only_old", len(only_old), "lost_craftable", len(lost_craftable))
    print("recipes same/changed/added/removed", recipe_same, recipe_changed, recipe_added, recipe_removed)
    print("label changes", len(label_changes), "img changes", len(img_changes))


if __name__ == "__main__":
    main()
