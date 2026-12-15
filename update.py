#!/usr/bin/env python3
import argparse
import base64
import json
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ARCHITECTURE_MAP = [
    (["amd64", "x86_64"], ["amd64"]),
    (["i386", "i686", "i586"], ["i386"]),
    (["ppc", "PowerPC"], ["ppc"]),
    (["arm64"], ["arm64"]),
    (["arm", "armv6", "armv6l"], ["armv6", "armv7"]),
    (["armv7", "armv7l"], ["armv7"]),
]


def compatible_targets(platform):
    if not platform:
        return []

    if platform == "any_arch":
        return list(dict.fromkeys(f"{os}-{target}-{size}"
                for _, targets in ARCHITECTURE_MAP
                for size in ("32", "64")
                for os in ("Windows", "Darwin", "Linux")
                for target in targets))

    os, _, rest = platform.partition("-")
    arch, _, rest = rest.partition("-")
    size = rest.partition("-")[0]

    # Some report "none", we can't use that
    if size not in ("32", "64"):
        return []

    return [f"{os}-{target}-{size}"
            for aliases, targets in ARCHITECTURE_MAP if arch in aliases
            for target in targets]


def get_json(url, attempts=5):
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return json.load(response)
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt)


def get_object_names(server, package_url):
    try:
        info = get_json(f"{server}/info.json?url={urllib.parse.quote(package_url, safe='')}")
        versions = next(iter(sorted(info["result"]["libraries"].items())))[1]
        entry = next(iter(sorted(versions.items())))[1][0]
        return [name for obj in entry.get("objects") or [] if (name := obj["name"].strip())]
    except (OSError, ValueError, LookupError, StopIteration, AttributeError) as error:
        print(f"warning: no object list for {package_url}: {error!r}", file=sys.stderr)
        return []


# ValueTree is (type, [(property, value)], [children])
def tree_xml(tree, indent=0):
    def escape(text):
        out = []
        for c in text:
            if c.isascii() and (c.isalnum() or c in " .,;:-()_+=?!$#@[]/|*%~{}'\\"):
                out.append(c)
            elif c == "&": out.append("&amp;")
            elif c == '"': out.append("&quot;")
            elif c == ">": out.append("&gt;")
            elif c == "<": out.append("&lt;")
            else: out.append(f"&#{ord(c)};")
        return "".join(out)

    name, props, children = tree
    out = [" " * indent, "<", name]
    line_len = 0
    for key, value in props:
        if line_len > 60:
            out.append("\r\n" + " " * (indent + len(name) + 1))
            line_len = 0
        attribute = f' {key}="{escape(value)}"'
        out.append(attribute)
        line_len += len(attribute)

    if not children:
        out.append("/>")
    else:
        out.append(">")
        for child in children:
            out.append("\r\n" + tree_xml(child, indent + 2))
        out.append("\r\n" + " " * indent + f"</{name}>")
    return "".join(out)


def tree_xml_document(tree):
    return '<?xml version="1.0" encoding="UTF-8"?>\r\n\r\n' + tree_xml(tree) + "\r\n"


def compressed_int(value):
    data = value.to_bytes((value.bit_length() + 7) // 8, "little")
    return bytes([len(data)]) + data


def tree_binary(tree):
    def string(text):
        return text.encode() + b"\0"

    name, props, children = tree
    out = [string(name), compressed_int(len(props))]
    for key, value in props:
        encoded = string(value)
        out += [string(key), compressed_int(len(encoded) + 1), b"\5", encoded]
    out.append(compressed_int(len(children)))
    out += [tree_binary(child) for child in children]
    return b"".join(out)


def package_tree(name, versions):
    entries = []
    for v in versions:
        props = [("ID", v["id"]), ("Author", v["author"]), ("Timestamp", v["timestamp"]),
                 ("Description", v["description"]), ("Version", v["version"]), ("URL", v["url"])]
        objects = ("Objects", [], [("Object", [("Name", o)], []) for o in v["objects"]])
        entries.append(("Package", props, [objects]))
    return ("Packages", [("Name", name)], entries)


def main():
    parser = argparse.ArgumentParser(description="Pre-parse deken's package index into per-platform XML and binary trees")
    parser.add_argument("--server", default="https://deken.puredata.info")
    parser.add_argument("--out", default="result", type=Path)
    parser.add_argument("--jobs", default=8, type=int)
    args = parser.parse_args()

    libraries = get_json(f"{args.server}/search.json")["result"]["libraries"]

    entries = []
    for _, versions in sorted(libraries.items()):
        for _, platforms in sorted(versions.items()):
            for p in platforms:
                archs = p.get("archs") or []
                targets = dict.fromkeys(t for arch in archs for t in compatible_targets("any_arch" if arch is None else arch))
                if targets:
                    entries.append((p, list(targets)))

    urls = sorted({p["url"] for p, _ in entries})
    with ThreadPoolExecutor(args.jobs) as pool:
        object_names = dict(zip(urls, pool.map(lambda u: get_object_names(args.server, u), urls)))

    packages = {}
    for p, targets in entries:
        field = {k: p.get(k) or "" for k in ("name", "author", "timestamp", "description", "version", "url")}
        field["objects"] = object_names[p["url"]]
        field["id"] = base64.b64encode("_".join(field[k] for k in ("name", "version", "timestamp", "author")).encode()).decode()
        for target in targets:
            packages.setdefault(target, {}).setdefault(field["name"], []).append(field)

    (args.out / "xml").mkdir(parents=True, exist_ok=True)
    (args.out / "bin").mkdir(parents=True, exist_ok=True)
    for target, library in packages.items():
        for versions in library.values():
            versions.sort(key=lambda v: v["timestamp"], reverse=True)
        tree = (target, [], [package_tree(name, versions) for name, versions in sorted(library.items())])
        (args.out / "xml" / f"{target}.xml").write_bytes(tree_xml_document(tree).encode())
        (args.out / "bin" / f"{target}.bin").write_bytes(tree_binary(tree))


if __name__ == "__main__":
    sys.exit(main())
