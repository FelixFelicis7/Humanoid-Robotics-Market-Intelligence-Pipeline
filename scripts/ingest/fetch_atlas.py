"""
fetch_atlas.py: download the Humanoid Atlas supplier data (TypeScript) and convert it to CSV.

Source: https://github.com/kingjulio8238/humanoid-atlas (MIT License)

Usage (run from the repo root, standard library only):
    python scripts/ingest/fetch_atlas.py datasets/raw/structured/2026-12-28/atlas

Output:
    atlas_relationships.csv   one row per supplier -> customer claim
    atlas_companies.csv       one row per company (id, name, type, country, ...)

The .ts files are parsed as text and never executed. The commit is pinned, so a rerun
gives the same data; change COMMIT to take a newer version.
The relationships carry NO source per row: treat them as leads to verify, not as evidence.
"""
import csv
import re
import sys
import urllib.request
from pathlib import Path

COMMIT = "be296cea851bec508c0974b36a69426f9044eb0d"  # 2026-07-23
BASE = f"https://raw.githubusercontent.com/kingjulio8238/humanoid-atlas/{COMMIT}/src/data"

FILES = {
    "relationships": ["id", "from", "to", "component", "componentCategoryId",
                      "bomPercent", "costPercent", "description"],
    "companies": ["id", "name", "type", "country", "website", "ticker",
                  "marketShare", "description"],
}

TOKEN = re.compile(r"""
    (?P<skip>\s+|//[^\n]*|/\*.*?\*/)
  | (?P<str>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`)
  | (?P<num>-?\d[\d_]*(?:\.\d+)?)
  | (?P<word>[A-Za-z_$][\w$]*)
  | (?P<punct>[{}\[\],:])
""", re.X | re.S)


def tokenize(text):
    pos, tokens = 0, []
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"Unexpected text at {pos}: {text[pos:pos + 60]!r}")
        if m.lastgroup != "skip":
            tokens.append((m.lastgroup, m.group()))
        pos = m.end()
    return tokens


def unquote(s):
    def repl(m):
        e = m.group(1)
        if e[0] == "u":
            return chr(int(e[1:], 16))
        return {"n": "\n", "t": "\t"}.get(e, e)
    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)", repl, s[1:-1], flags=re.S)


def parse_value(tokens, i):
    """Parse one literal starting at tokens[i]; return (value, next index)."""
    kind, tok = tokens[i]
    if kind == "str":
        return unquote(tok), i + 1
    if kind == "num":
        return tok.replace("_", ""), i + 1
    if kind == "word":
        words = {"true": True, "false": False, "null": None, "undefined": None}
        if tok not in words:
            raise ValueError(f"Not a plain literal: {tok}")
        return words[tok], i + 1
    if tok == "[":
        items, i = [], i + 1
        while tokens[i][1] != "]":
            value, i = parse_value(tokens, i)
            items.append(value)
            if tokens[i][1] == ",":
                i += 1
        return items, i + 1
    if tok == "{":
        obj, i = {}, i + 1
        while tokens[i][1] != "}":
            key = unquote(tokens[i][1]) if tokens[i][0] == "str" else tokens[i][1]
            if tokens[i + 1][1] != ":":
                raise ValueError(f"Expected ':' after {key}")
            obj[key], i = parse_value(tokens, i + 2)
            if tokens[i][1] == ",":
                i += 1
        return obj, i + 1
    raise ValueError(f"Unexpected token {tok}")


def read_array(text, name):
    """Return the list assigned to `export const <name>: Type[] = [...]`."""
    m = re.search(rf"export const {name}\b[^=]*=\s*", text)
    if not m:
        raise ValueError(f"'{name}' not found; the file layout may have changed")
    body = text[m.end():]
    end = body.index("\n];") + 2   # the array closes at the start of a line
    return parse_value(tokenize(body[:end]), 0)[0]


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, columns in FILES.items():
        url = f"{BASE}/{name}.ts"
        with urllib.request.urlopen(url, timeout=30) as resp:
            text = resp.read().decode("utf-8")
        rows = read_array(text, name)

        ids = [r["id"] for r in rows]
        if len(ids) != len(set(ids)):
            dup = sorted({i for i in ids if ids.count(i) > 1})
            print(f"WARNING {name}: duplicate ids {dup}")

        path = out / f"atlas_{name}.csv"
        with open(path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, columns + ["source_url"], extrasaction="ignore")
            writer.writeheader()
            for r in rows:
                writer.writerow({**r, "source_url": url})
        print(f"{path}: {len(rows)} rows")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
