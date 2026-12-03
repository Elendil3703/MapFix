"""MapFix Stage 1, Step 5 (second half): turn the recorded output of option probing into the option files.

3a_probe_options.py starts the newest release of each server with candidate options and records every start. This
script reads only that recorded output and writes, in the shapes 4_build_table.py and mapfix/repair.py read:

  switches.json             one server option per server: the probing's `primary` option, plus the fields R10-R12
                            derive
  switch_tool_lists.jsonl   tool lists: the default start, the primary option's `all` value, one row per value in the
                            option's `groups`, and one row for the R10 value (from its start, so that a project value
                            naming the default group is read as the default tools); rows of other options and other
                            values are left out
  other_switches.json       the server's other verified options, listed only, not used
  conversion_log.json       per server: inclusion, rows, and which converter rule fired with which start as evidence

Inclusion: probing status ok, a primary option, and that option brings back at least one removed name.

Converter rules (they change only how a found option is used):
  R10 default value. A tested value of the primary option (a real value: not the bare flag, not the control) whose
      started tool list equals the default start's list and differs from the list under the control value is the
      name of the default. Group option: default_groups [v]; per_tool option: default_value v. Several candidates:
      the alphabetically first, the others logged. No control start: the rule does not fire.
  R11 groups_add_to_default true when there is at least one tested group value (for a per_tool option also the
      tested single-name values) and every one of them started and lists a superset of the default list.
  R12 per_tool stays true only when a successful start of the primary option had a value listing default tool names
      together with removed names, and its list contained every default name of the value and at least one of the
      removed names. Otherwise per_tool false.
This script holds no server, variable or value.

Inputs (recorded probing output, shipped in mapfix/stage1/data/option_probing/):
  SERVERS_DIR/<slug>.json, SERVERS_DIR/<slug>.tools.jsonl   result and verified tool lists per server
  STARTS_DIR/<slug>.starts.jsonl                            every start the probing made
Usage (from the repo root):
  python3 mapfix/stage1/3b_convert_probe_output.py mapfix/stage1/data/option_probing/servers \
      mapfix/stage1/data/option_probing/starts OUT_DIR
"""
import glob, json, os, sys

src, starts_dir, out = sys.argv[1], sys.argv[2], sys.argv[3]
CONTROL = "zz-not-a-value"   # the probing's control value (3a_probe_options.CONTROL)
os.makedirs(out, exist_ok=True)
specs, rows_out, others, log = {}, [], {}, []


def value_of(start, prim):
    """the value of the primary setting this start used, '(bare)' for the flag alone, or None if another start"""
    env, args = start.get("env") or {}, [str(a) for a in start.get("args") or []]
    if prim["kind"] == "env":
        return env[prim["key"]] if not args and list(env) == [prim["key"]] else None
    if env or not args or args[0] != prim["flag"]:
        return None
    return args[1] if len(args) == 2 else "(bare)" if len(args) == 1 else None


for path in sorted(glob.glob(os.path.join(src, "*.json"))):
    d = json.load(open(path))
    sid = d.get("server")
    if not sid:
        continue
    prim = d.get("primary")
    if d.get("status") != "ok" or not prim:
        log.append({"server": sid, "included": False, "why": f"status {d.get('status')}, primary {'yes' if prim else 'none'}"})
        continue
    entry = next((s for s in d.get("switches") or [] if s.get("spec") == prim), None)
    if entry is None:
        log.append({"server": sid, "included": False, "why": "primary not found among the verified switches"})
        continue
    if not entry.get("removed_back"):
        log.append({"server": sid, "included": False, "why": f"primary {entry['setting']} brings back no removed name"})
        continue
    setting = entry["setting"]
    base = os.path.basename(path)[:-len(".json")]
    trows = [json.loads(l) for l in open(os.path.join(src, base + ".tools.jsonl"))]
    default = [r for r in trows if r.get("label") == "default" and not r.get("setting")]
    mine = [r for r in trows if r.get("setting") == setting]
    want = ["all"] + [g for g in prim.get("groups") or [] if g != "all"]
    picked, missing = [], []
    for lab in want:
        got = [r for r in mine if r.get("label") == lab]
        (picked.append(got[0]) if got else missing.append(lab))
    spec = dict(prim)
    rules = {}
    # every start of the primary setting, by value (a later start of the same value replaces an earlier one)
    sp = os.path.join(starts_dir, base + ".starts.jsonl")
    starts = {}
    if os.path.exists(sp):
        for l in open(sp):
            s = json.loads(l)
            v = value_of(s, prim)
            if v is not None:
                starts[v] = s
    D = set(default[0]["tools"]) if default and default[0].get("status") == "ok" else None
    removed = set(d.get("removed_names") or [])
    back = set(entry.get("removed_back") or [])
    join = prim.get("join", ",")
    ok = {v: set(s["tools"]) for v, s in starts.items() if s.get("status") == "ok"}
    ev = lambda v: {"value": v[:120], "status": starts[v].get("status"), "tools": len(starts[v].get("tools") or [])} if v in starts else {"value": v[:120], "start": "none"}
    # R12 (first: it decides whether the switch is a per_tool switch for R10 and R11)
    if prim.get("per_tool"):
        proof = []
        for v, tl in ok.items():
            parts = set(p.strip() for p in v.split(join))
            if D and parts & D and parts & removed and (parts & D) <= tl and parts & removed & tl:
                proof.append(v)
        if proof:
            rules["R12"] = {"per_tool": True, "evidence": [ev(v) for v in sorted(proof)[:3]], "n_starts": len(proof)}
        else:
            spec["per_tool"] = False
            rules["R12"] = {"per_tool": False, "why": "no successful start listed default names together with removed names",
                            "starts_with_both": [ev(v) for v in sorted(starts) if D and set(v.split(join)) & D and set(v.split(join)) & removed][:3]}
    # R10
    if D is not None:
        ctrl = starts.get(CONTROL)
        if ctrl is None:
            rules["R10"] = {"fired": False, "why": "no control start"}
        else:
            ctrl_list = set(ctrl["tools"]) if ctrl.get("status") == "ok" else None
            cands = sorted(v for v, tl in ok.items() if v not in (CONTROL, "(bare)") and tl == D and tl != ctrl_list)
            if cands:
                v = cands[0]
                if spec.get("per_tool"):
                    spec["default_value"] = v
                else:
                    spec["default_groups"] = [v]
                rules["R10"] = {"fired": True, "field": "default_value" if spec.get("per_tool") else "default_groups", "value": v,
                                "evidence": ev(v), "control": {"status": ctrl.get("status"), "tools": len(ctrl.get("tools") or [])},
                                "other_candidates": cands[1:]}
            else:
                rules["R10"] = {"fired": False, "why": "no tested value lists exactly the default while differing from the control",
                                "control": {"status": ctrl.get("status"), "tools": len(ctrl.get("tools") or [])},
                                "bare_flag_equal_default": "(bare)" in ok and ok["(bare)"] == D}
    # R11
    if D is not None:
        tested = [g for g in prim.get("groups") or [] if g in starts]
        if spec.get("per_tool"):
            tested += [v for v in starts if v in removed or v in D]
        res = {v: (v in ok and ok[v] >= D) for v in tested}
        if tested and all(res.values()):
            spec["groups_add_to_default"] = True
            rules["R11"] = {"fired": True, "values": len(tested), "evidence": [ev(v) for v in tested[:4]]}
        else:
            rules["R11"] = {"fired": False, "values": len(tested), "not_superset": sorted(v for v, x in res.items() if not x)[:6]}
    specs[sid] = spec
    # the R10 value is a group (or the per_tool default word) the consumers look up by label: its start becomes a row
    r10 = rules.get("R10") or {}
    if r10.get("fired") and r10["value"] not in [r["label"] for r in picked]:
        s = starts[r10["value"]]
        picked.append({"server": sid, "version": default[0].get("version"), "label": r10["value"], "env": s.get("env") or {},
                       "args": s.get("args") or [], "status": s.get("status"), "network": s.get("network"),
                       "tools": sorted(s.get("tools") or []), "setting": setting})
    for r in default[:1] + picked:
        rows_out.append({k: r[k] for k in ("server", "version", "label", "env", "args", "status", "network", "tools", "setting") if k in r})
    others[sid] = [{"setting": s["setting"], "spec": s["spec"], "removed_back": s.get("removed_back"),
                    "other_gained": s.get("other_gained"), "found_by": s.get("found_by")}
                   for s in d.get("switches") or [] if s is not entry]
    log.append({"server": sid, "included": True, "setting": setting, "removed_back": len(back), "starts_of_setting": len(starts),
                "rows": [r["label"] for r in default[:1] + picked], "missing_rows": missing, "rules": rules,
                "other_switches": [s["setting"] for s in others[sid]]})

json.dump(specs, open(os.path.join(out, "switches.json"), "w"), indent=1, ensure_ascii=False)
with open(os.path.join(out, "switch_tool_lists.jsonl"), "w") as f:
    for r in rows_out:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
json.dump(others, open(os.path.join(out, "other_switches.json"), "w"), indent=1, ensure_ascii=False)
json.dump(log, open(os.path.join(out, "conversion_log.json"), "w"), indent=1, ensure_ascii=False)
for l in log:
    if l["included"]:
        print(l["server"], l["setting"], json.dumps(l["rules"], ensure_ascii=False)[:600])
