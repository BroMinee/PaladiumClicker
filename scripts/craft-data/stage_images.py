"""Copy/extract every texture listed in images_todo.json into a staging folder.

Usage: python -I stage_images.py <images_todo.json> <staging dir>
Writes <dest>.png (+ <dest>__top/__side/__front.png for block faces) and manifest.json for convert-images.mjs.
"""
import json
import os
import shutil
import sys
import zipfile

todo_path, staging = sys.argv[1:3]
os.makedirs(staging, exist_ok=True)
zips = {}


def stage(desc, dest):
    if "file" in desc:
        shutil.copyfile(desc["file"], dest)
    else:
        z = zips.get(desc["zip"]) or zips.setdefault(desc["zip"], zipfile.ZipFile(desc["zip"]))
        with open(dest, "wb") as fh:
            fh.write(z.read(desc["member"]))


manifest = []
for t in json.load(open(todo_path, encoding="utf-8")):
    stem = os.path.splitext(t["dest"])[0]
    entry = {"dest": t["dest"], "kind": t.get("kind", "item"), "texture": t.get("texture", ""),
             "main": stem + ".png", "faces": {}}
    stage(t, os.path.join(staging, entry["main"]))
    for face, desc in (t.get("faces") or {}).items():
        name = "%s__%s.png" % (stem, face)
        stage(desc, os.path.join(staging, name))
        entry["faces"][face] = name
    manifest.append(entry)
json.dump(manifest, open(os.path.join(staging, "manifest.json"), "w", encoding="utf-8"), indent=1)
print("staged", len(manifest), "blocks", sum(1 for m in manifest if m["kind"] == "block"))
