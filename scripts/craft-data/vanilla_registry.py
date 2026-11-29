"""Extract vanilla 1.7.10 item/block registrations (registry name, unlocalized name, texture)
straight from the obfuscated bytecode of Item.registerItems / Block.registerBlocks.

Usage: python -I vanilla_registry.py <1.7.10.jar> <out.json>
"""
import json
import struct
import sys
import zipfile

JAR, OUT = sys.argv[1], sys.argv[2]
ITEM_CLASS, BLOCK_CLASS = "adb.class", "aji.class"  # 1.7.10 obfuscated Item / Block


def parse_class(b):
    pos = 10
    count = struct.unpack(">H", b[8:10])[0]
    cp = [None] * count
    i = 1
    while i < count:
        tag = b[pos]
        if tag == 1:
            ln = struct.unpack(">H", b[pos + 1:pos + 3])[0]
            cp[i] = ("utf8", b[pos + 3:pos + 3 + ln].decode("utf-8", "replace"))
            pos += 3 + ln
        elif tag in (3, 4):
            cp[i] = ("int" if tag == 3 else "float", struct.unpack(">i" if tag == 3 else ">f", b[pos + 1:pos + 5])[0]); pos += 5
        elif tag in (5, 6):
            cp[i] = ("long", None); pos += 9; i += 1
        elif tag in (7, 8, 16):
            cp[i] = ({7: "class", 8: "string", 16: "mtype"}[tag], struct.unpack(">H", b[pos + 1:pos + 3])[0]); pos += 3
        elif tag in (9, 10, 11, 12, 18):
            a, c = struct.unpack(">HH", b[pos + 1:pos + 5])
            cp[i] = ({9: "field", 10: "method", 11: "imethod", 12: "nat", 18: "indy"}[tag], a, c); pos += 5
        elif tag == 15:
            cp[i] = ("mhandle", None); pos += 4
        else:
            raise ValueError("bad cp tag %d" % tag)
        i += 1
    pos += 6
    icount = struct.unpack(">H", b[pos:pos + 2])[0]; pos += 2 + 2 * icount

    def skip_members(pos, keep):
        n = struct.unpack(">H", b[pos:pos + 2])[0]; pos += 2
        out = []
        for _ in range(n):
            _, name_i, desc_i, ac = struct.unpack(">HHHH", b[pos:pos + 8]); pos += 8
            code = None
            for _ in range(ac):
                an, al = struct.unpack(">HI", b[pos:pos + 6])
                if keep and cp[an][1] == "Code":
                    clen = struct.unpack(">I", b[pos + 10:pos + 14])[0]
                    code = b[pos + 14:pos + 14 + clen]
                pos += 6 + al
            out.append((cp[name_i][1], cp[desc_i][1], code))
        return pos, out

    pos, _ = skip_members(pos, False)
    pos, methods = skip_members(pos, True)
    return cp, methods


def utf(cp, i):
    return cp[i][1]


def member_ref(cp, i):
    _, cls_i, nat_i = cp[i]
    _, n, d = cp[nat_i]
    return utf(cp, cp[cls_i][1]), utf(cp, n), utf(cp, d)


# opcode operand lengths (excluding switch/wide special cases)
OPLEN = {0x10: 1, 0x11: 2, 0x12: 1, 0x13: 2, 0x14: 2, 0x15: 1, 0x16: 1, 0x17: 1, 0x18: 1, 0x19: 1,
         0x36: 1, 0x37: 1, 0x38: 1, 0x39: 1, 0x3a: 1, 0x84: 2, 0xa9: 1, 0xbc: 1, 0xbd: 2, 0xc0: 2, 0xc1: 2,
         0xb2: 2, 0xb3: 2, 0xb4: 2, 0xb5: 2, 0xb6: 2, 0xb7: 2, 0xb8: 2, 0xbb: 2, 0xc5: 3, 0xb9: 4, 0xba: 4,
         0xc8: 4, 0xc9: 4}
for op in list(range(0x99, 0xa9)) + [0xc6, 0xc7]:
    OPLEN[op] = 2


def walk(code, cp):
    """Yield simplified instruction events."""
    i, n = 0, len(code)
    while i < n:
        op = code[i]
        if op == 0xaa:  # tableswitch
            p = (i + 4) & ~3
            lo, hi = struct.unpack(">ii", code[p + 4:p + 12])
            i = p + 12 + 4 * (hi - lo + 1); continue
        if op == 0xab:  # lookupswitch
            p = (i + 4) & ~3
            np_ = struct.unpack(">i", code[p + 4:p + 8])[0]
            i = p + 8 + 8 * np_; continue
        if op == 0xc4:  # wide
            i += 6 if code[i + 1] == 0x84 else 4; continue
        ln = OPLEN.get(op, 0)
        if op in (0x12, 0x13):
            idx = code[i + 1] if op == 0x12 else struct.unpack(">H", code[i + 1:i + 3])[0]
            e = cp[idx]
            if e[0] == "string":
                yield ("str", utf(cp, e[1]))
            elif e[0] == "int":
                yield ("int", e[1])
        elif op == 0x10:
            yield ("int", struct.unpack(">b", code[i + 1:i + 2])[0])
        elif op == 0x11:
            yield ("int", struct.unpack(">h", code[i + 1:i + 3])[0])
        elif 0x02 <= op <= 0x08:
            yield ("int", op - 0x03)
        elif op in (0xb6, 0xb7, 0xb8, 0xb9):
            idx = struct.unpack(">H", code[i + 1:i + 3])[0]
            yield ("call", member_ref(cp, idx))
        i += 1 + ln


def extract(jar, clsname, owner):
    cp, methods = parse_class(jar.read(clsname))
    best = None
    for name, desc, code in methods:
        if code and desc == "()V" and code.count(b"\xb6") > 50:
            if best is None or len(code) > len(best):
                best = code
    entries = []
    pending = []  # strings not yet consumed
    calls = []    # (method name, string arg) since last registration
    prev = None
    pair = None  # first (int, str) pair of the segment = (numeric id, registry name)
    for ev in walk(best, cp):
        if ev[0] == "str":
            pending.append(ev[1])
            if pair is None and prev is not None and prev[0] == "int":
                pair = (prev[1], ev[1])
        elif ev[0] == "call":
            cls, name, desc = ev[1]
            if desc.startswith("(ILjava/lang/String;Ljava/lang/Object;)"):
                if pair is None:
                    pair = (None, pending[-1] if pending else None)
                entries.append({"id": pair[0], "registry": pair[1], "calls": calls})
                pending, calls, pair = [], [], None
            elif desc.startswith("(Ljava/lang/String;)") and pending:
                s = pending.pop()
                if pair is not None and s == pair[1] and not pending:
                    pending.append(s)  # never consume the registry name itself
                else:
                    calls.append((name, s))
        prev = ev
    return entries


def main():
    jar = zipfile.ZipFile(JAR)
    lang = {}
    for line in jar.read("assets/minecraft/lang/en_US.lang").decode("utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            lang[k.strip()] = v.strip()
    result = {}
    for kind, cls, prefix in (("item", ITEM_CLASS, "item."), ("block", BLOCK_CLASS, "tile.")):
        entries = extract(jar, cls, kind)
        # figure out which obfuscated setter is setUnlocalizedName: its arg matches lang keys
        score = {}
        for e in entries:
            for m, s in e["calls"]:
                score.setdefault(m, [0, 0])
                score[m][1] += 1
                if prefix + s + ".name" in lang:
                    score[m][0] += 1
        name_m = max(score, key=lambda m: score[m][0])
        tex_m = max((m for m in score if m != name_m), key=lambda m: score[m][1])
        out = {}
        for e in entries:
            d = dict(e["calls"])
            out[e["registry"]] = {"numeric_id": e["id"], "unlocalized": d.get(name_m), "texture": d.get(tex_m)}
        result[kind] = out
        print(kind, len(out), "setName=", name_m, score[name_m], "setTexture=", tex_m, score[tex_m])
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)


if __name__ == "__main__":
    main()
