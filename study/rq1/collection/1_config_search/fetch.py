"""Paper Section 3, Step 1 (config search), part 2: fetch the found config files and repository metadata via GraphQL.

Raw file text can contain API keys, so it goes to RAW_DIR outside the project;
only repository metadata is written next to the script.

Usage: python3 fetch.py DATA_DIR RAW_DIR [SHARD NSHARDS]
Run several shards in parallel; each writes repos.<shard>.jsonl.
"""
import glob, json, os, subprocess, sys, time, zlib

data, raw = sys.argv[1], sys.argv[2]
shard, nshards = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (0, 1)
os.makedirs(raw, exist_ok=True)
hits = {}
for line in open(os.path.join(data, "search_hits.jsonl")):
    h = json.loads(line)
    hits.setdefault((h["repo"], h["path"]), h)
meta_path = os.path.join(data, f"repos.{shard}.jsonl")
seen = set()
for p in glob.glob(os.path.join(data, "repos.*jsonl")):
    for line in open(p):
        m = json.loads(line)
        seen.add((m["repo"], m["path"]))
todo = [h for k, h in sorted(hits.items()) if k not in seen and zlib.crc32(k[0].encode()) % nshards == shard]
print(len(hits), "files,", len(todo), "to fetch", flush=True)

BATCH = 40
FIELDS = ("nameWithOwner isFork isTemplate isArchived stargazerCount createdAt pushedAt "
          "object(expression: %s) { ... on Blob { text byteSize oid } }")
for i in range(0, len(todo), BATCH):
    chunk = todo[i:i + BATCH]
    parts = []
    for j, h in enumerate(chunk):
        owner, name = h["repo"].split("/", 1)
        expr = json.dumps("HEAD:" + h["path"])
        parts.append(f'r{j}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ {FIELDS % expr} }}')
    query = "query {" + " ".join(parts) + "}"
    for attempt in range(5):
        r = subprocess.run(["gh", "api", "graphql", "-f", f"query={query}"], capture_output=True, text=True)
        out = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
        if out.get("data") is not None:
            break
        print("retry:", (r.stderr or r.stdout)[:200], flush=True)
        time.sleep(30 * (attempt + 1))
    res = out.get("data") or {}
    with open(meta_path, "a") as f:
        for j, h in enumerate(chunk):
            d = res.get(f"r{j}")
            m = {"repo": h["repo"], "path": h["path"], "client": h["client"], "found": d is not None}
            if d:
                blob = d.pop("object") or {}
                m.update({k: d[k] for k in ("isFork", "isTemplate", "isArchived", "stargazerCount", "createdAt", "pushedAt")})
                m["oid"] = blob.get("oid")
                if blob.get("text") is not None:
                    open(os.path.join(raw, f"{blob['oid']}.json"), "w").write(blob["text"])
            f.write(json.dumps(m) + "\n")
    print(f"{min(i + BATCH, len(todo))}/{len(todo)}", flush=True)
    time.sleep(1)
print("finished", flush=True)
