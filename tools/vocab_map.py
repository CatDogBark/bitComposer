"""The vocabulary's map, from the code: every table the packs keep (packtables.KEPT), who draws it, what conditions it
and what it conditions in turn; written as a Markdown page with a Mermaid graph, and a check that the hand-written
VOCABULARY.md names every table and nothing else.

    python tools/vocab_map.py --out docs/idiom/vocabulary-map.md
    python tools/vocab_map.py --check docs/idiom/VOCABULARY.md      # exit 1 on drift

The draw sites are read from the writer's source (the whole/ and writer/ packages, harness.py): a table is "drawn by" the function
its name appears in. Which table gives a conditioning its value is a short hand-kept list below (SOURCES); a
conditioning not in it is structural (the part, the bar's meter, the chain's previous outcome)."""
import argparse
import ast
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from bitcomposer.translate import packtables, rhythm  # noqa: E402

SOURCES = {                               # a conditioning -> the tables whose outcome gives it its value in a written song
    "tempo": ["tempos", "balance"],
    "weight": ["balance"],
    "feel": ["feels"],
    "kit": ["kit_pieces", "balance"],
    "form": ["form", "letters"],
    "length": ["lengths"],
    "layer": ["layers", "balance"],
    "kind": ["counter_samples", "layers", "balance"],
    "mode": ["keys"],
    "speed": ["part_speeds"],
    "band": ["balance"],
    "phrases": ["phrase_letters"],
    "contour": ["contours"],
    "relation": ["relations"],
    "shape": ["chords"],                  # the chord's quality, as the chords table's numeral carries it
    "period": ["periods"],
    "tier": ["tone_tiers"],
}
# Three conditionings are one name for several facts, so their source is said table by table (read from each table's
# builder in rhythm/ and from where the writer draws it). `habit` above all: a part's density habit, the tune's echo
# habit, its step habit, its shape habit, its articulation, the form's length habit, the chords' richness, the kit's
# density tier.
_DENSITY = {"rhythm": ["habits", "balance"], "bass": ["bass_habits", "balance"], "part_speeds": ["habits", "bass_habits", "balance"],
            "tune_grain": ["habits", "balance"]}
_KIT = ("drums", "drums" + rhythm.DOUBLE_TABLE, "kit_pieces", "part_textures", "part_entries", "drum_group_habits")   # the kit's own habit, or its tier
_ECHO = ("melody_recall", "half_recall", "recall_continues", "pair_recall", "pair_bar_recall", "recall_sources", "cell_handoffs")
SOURCES_OF = {                            # (a table, one of its conditionings) -> the tables that give it its value, over SOURCES
    **{(t, "habit"): src for t, src in _DENSITY.items()},
    **{(t, "habit"): ["drum_habits", "balance"] for t in _KIT},
    **{(t, "habit"): ["echo_habits"] for t in _ECHO},
    ("moves", "habit"): ["step_habits"], ("relations", "habit"): ["step_habits"],
    ("half_shapes", "habit"): ["shape_habits"],
    ("values", "habit"): ["articulation"],
    ("lengths", "habit"): ["length_habits"],
    ("voicings", "habit"): ["voicing_habits"],
    ("changes", "habit"): [],             # the song's chord motion: no kept table says it
    ("counter_shares", "tune"): ["levels", "balance"],          # the tune's share of the loudest part
    ("counter_pairs", "tune"): ["part_samples", "balance"],     # the tune's sample
}


def sources(table: str, conditioning: str) -> list:
    """The tables whose outcome gives one of a table's conditionings its value; none for a structural one (the part,
    the bar's meter, the chain's previous outcome)."""
    return SOURCES_OF.get((table, conditioning), SOURCES.get(conditioning, []))


CONCEPTS = {"mix_level", "lead", "loudness"}   # VOCABULARY entries that are measures, passes or ideas, not tables
STAGES = [                                # where a table is drawn, by the function that draws it (the writer's source)
    ("plan", "the plan, drawn once a song"), ("writing", "the parts' writing (whole.write hands the table to a writer)"), ("drums", "the drums"), ("bass", "the bass"), ("upper", "the upper parts"),
    ("melody", "the tune"), ("counter", "the counter-line"), ("render", "the samples and the render"),
    ("performance", "the performance (what the player adds to a written song)"), ("harness", "the harness only"),
    ("unused", "counted and kept, read by nothing")]
ROOT = os.path.join(os.path.dirname(HERE), "bitcomposer")
FILES = tuple(sorted(os.path.relpath(f, os.path.join(ROOT, "translate"))      # the writer's source: the whole/ and writer/ packages, the
                     for pat in ("whole/*.py", "writer/*.py", "harness.py", "../performance.py")   # harness, and the performance the product adds
                     for f in glob.glob(os.path.join(ROOT, "translate", pat))))


def _is_models(node) -> bool:
    """Whether an expression is the tables a song is written from: `models`, `ctx.models`, `kit_models`, `(models or {})`,
    `models_or_empty(models)`."""
    if isinstance(node, ast.Name):
        return node.id == "models" or node.id.endswith("_models")
    if isinstance(node, ast.Attribute):
        return node.attr == "models"
    if isinstance(node, ast.BoolOp):
        return _is_models(node.values[0])
    if isinstance(node, ast.Call):
        f = node.func
        return (f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")) == "models_or_empty"
    return False


def _head(node) -> str:
    """The quoted head of a name put together where it is read (`"drums-" + letters`, f"drums-{letters}"), else ""."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
        return node.left.value
    if isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant) and isinstance(node.values[0].value, str):
        return node.values[0].value
    return ""


def _name_positions(tree) -> list:
    """Every place in a module where a table is read off the models by its name: [(the expression that names it, the
    call it is an argument of or None)]. The forms: models[NAME], models.get(NAME) and .setdefault(NAME, ...), NAME in
    models. A quoted word anywhere else (a role, a key of another dict, a context's value, a log's text) is not one."""
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Subscript) and _is_models(n.value):
            out.append(n.slice)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("get", "setdefault") and n.args and _is_models(n.func.value):
            out.append(n.args[0])
        elif isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.In, ast.NotIn)) and _is_models(n.comparators[0]):
            out.append(n.left)
    return out


def _functions(tree):
    """(top-level name, node) for every function of a module, a nested one and a method under its outermost function's
    or its own name: a site is said by the function a reader would look for."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield m.name, m


def _handed(fn, read_here: dict, add) -> None:
    """The tables a function takes off the models (`models["bass"]`, a dict made of `kit_models[name]`) and hands to a
    writer, `writer.bass(song, models["bass"], ...)`: the writer draws from them, and the map says so (`add(table, the
    writer's function)`). Followed through the function's own variables: one that is given a table, or a collection
    holding one, carries it to the call."""
    def tables_in(node, carried) -> set:
        found = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Subscript) and id(n.slice) in read_here:
                found |= read_here[id(n.slice)]
            elif isinstance(n, ast.Name) and n.id in carried:
                found |= carried[n.id]
        return found
    carried, grew = {}, True
    while grew:
        grew = False
        for n in ast.walk(fn):
            target = n.targets[0] if isinstance(n, ast.Assign) and len(n.targets) == 1 else None
            if isinstance(target, ast.Name):
                got = tables_in(n.value, carried)
                if not got <= carried.get(target.id, set()):
                    carried.setdefault(target.id, set()).update(got)
                    grew = True
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "writer":
            for arg in list(n.args) + [k.value for k in n.keywords]:
                for name in tables_in(arg, carried):
                    add(name, n.func.attr)


def draw_sites() -> dict:
    """{table: {(file, function)}} for every place the writer's source reads a table off the models by name.

    A table is read where its name stands in a reading position (_name_positions): as a quoted word, as a constant of
    the module that holds one (own.py's TABLE), as the variable of a loop over quoted words (`all(k in models for k in
    ("rhythm", "voicings"))`), or as a parameter of the function, which makes the function one that takes a table's name:
    then the name is read where the function is called with it (`_draw(models, "tempos", ...)`, `habit_near(...,
    table="bass_habits")`, the tune writer's own `draw_shape("contours", ...)`) and, for a parameter's default, in the
    function itself. Functions are followed by their plain names through every file, to a fixed point, so a function
    that hands its parameter on to `_draw` takes a table's name too."""
    kept = packtables.KEPT
    trees = {f: ast.parse(open(os.path.join(ROOT, "translate", f), encoding="utf-8").read()) for f in FILES}
    takers = {}                                             # a function's plain name -> the parameters that name a table
    shared = {}                                             # a module's constant holding a quoted word, as another module reads it (own_mod.TABLE)
    for tree in trees.values():
        for n in tree.body:
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                for t in n.targets:
                    if isinstance(t, ast.Name) and t.id.isupper():
                        shared.setdefault(t.id, set()).add(n.value.value)
    out = {}

    def scan(record: bool) -> bool:
        grew = False
        for f, tree in trees.items():
            consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                      and isinstance(n.value.value, str) for t in n.targets if isinstance(t, ast.Name)}
            for top, fn in _functions(tree):
                read_here = {}                              # a reading position of this function -> the tables it names
                inner = [n for n in ast.walk(fn) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))]
                for scope in inner:                         # each function on its own, the nested ones too: its own parameters
                    params = [a.arg for a in scope.args.posonlyargs + scope.args.args + scope.args.kwonlyargs]
                    loops = {}                              # a reading position that is a loop's variable -> the quoted words the loop runs over
                    seqs = {t.id: n.value for n in ast.walk(scope) if isinstance(n, ast.Assign) and isinstance(n.value, (ast.Tuple, ast.List, ast.Set))
                            for t in n.targets if isinstance(t, ast.Name)}
                    for n in ast.walk(scope):
                        gens = n.generators if isinstance(n, (ast.GeneratorExp, ast.ListComp, ast.SetComp, ast.DictComp)) else [n] if isinstance(n, ast.For) else []
                        for g in gens:
                            it = seqs.get(g.iter.id) if isinstance(g.iter, ast.Name) else g.iter
                            if isinstance(g.target, ast.Name) and isinstance(it, (ast.Tuple, ast.List, ast.Set)):
                                words = [e.value for e in it.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                                for e in _name_positions(n):     # within this loop alone: another loop may use the same variable
                                    if isinstance(e, ast.Name) and e.id == g.target.id:
                                        loops[id(e)] = words
                    heads = {}                              # a variable made of a quoted head and more ("drums-" + the group's letters) -> the head
                    for n in ast.walk(scope):
                        target = n.targets[0] if isinstance(n, ast.Assign) and len(n.targets) == 1 else n.target if isinstance(n, ast.NamedExpr) else None
                        if isinstance(target, ast.Name) and _head(n.value):
                            heads[target.id] = _head(n.value)
                    positions = _name_positions(scope)
                    for n in ast.walk(scope):               # and the arguments of a call to a function that takes a table's name
                        if isinstance(n, ast.Call):
                            callee = n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", None)
                            for where in takers.get(callee, ()):
                                if isinstance(where, int) and where < len(n.args) and not any(isinstance(a, ast.Starred) for a in n.args[:where + 1]):
                                    positions.append(n.args[where])
                            positions += [k.value for k in n.keywords if k.arg in takers.get(callee, ())]
                    for e in positions:
                        names = []
                        e = e.value if isinstance(e, ast.NamedExpr) else e
                        if _head(e) or (isinstance(e, ast.Name) and e.id in heads):   # the drum groups' tables, named by their letters at the draw
                            head = _head(e) or heads[e.id]
                            names = [k for k in kept if k.startswith(head) and k != head]
                        elif isinstance(e, ast.Constant) and isinstance(e.value, str):
                            names = [e.value]
                        elif id(e) in loops:
                            names = loops[id(e)]
                        elif isinstance(e, ast.Name) and e.id in params and isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            i = params.index(e.id)
                            mine = takers.setdefault(scope.name, set())
                            if not {i, e.id} <= mine:
                                mine |= {i, e.id}
                                grew = True
                            pos = scope.args.posonlyargs + scope.args.args
                            defaults = dict(zip([a.arg for a in pos[len(pos) - len(scope.args.defaults):]], scope.args.defaults))
                            defaults.update({a.arg: d for a, d in zip(scope.args.kwonlyargs, scope.args.kw_defaults) if d is not None})
                            d = defaults.get(e.id)
                            names = [d.value] if isinstance(d, ast.Constant) and isinstance(d.value, str) else []
                        elif isinstance(e, ast.Name) and e.id in consts:
                            names = [consts[e.id]]
                        elif isinstance(e, ast.Attribute) and len(shared.get(e.attr, ())) == 1:   # one module's constant, read from another
                            names = list(shared[e.attr])
                        if record:
                            for name in names:
                                if name in kept:
                                    out.setdefault(name, set()).add((f, top))
                                    read_here.setdefault(id(e), set()).add(name)
                if record:
                    _handed(fn, read_here, lambda name, callee: out.setdefault(name, set()).add((f, callee)))
        return grew

    while scan(False):                                      # first which functions take a table's name, to a fixed point
        pass
    scan(True)
    draw_sites.takers = {name: sorted(str(w) for w in where) for name, where in takers.items()}   # for whoever checks the map against a run
    for name in kept:                                       # a kit bar table kept in double time (round 145) is drawn where the table as read is
        base = name[:-len(rhythm.DOUBLE_TABLE)] if name.endswith(rhythm.DOUBLE_TABLE) else None
        if base in out:
            out.setdefault(name, set()).update(out[base])
    return out


def stage_of(sites: set) -> str:
    """The stage a table is listed under, from where it is read: the writer it is drawn in or handed to (the upper
    parts before the bass: the voice words are drawn in both, and are the chord parts' first), the render where
    render.py alone reads it, the performance where performance.py alone does, else the plan."""
    funcs = {fn for f, fn in sites if f != "harness.py"}
    if not funcs:
        return "harness" if sites else "unused"
    for key, fns in (("drums", {"drums", "drum_groups", "free_drum_envelope", "_free_drum_figures", "kit_value"}),
                     ("upper", {"upper", "stack", "beside_pitch", "interval_weights"}), ("bass", {"bass", "second_bass"}),
                     ("melody", {"melody", "new_cell", "draw_move", "phrase_plan", "_figures"}), ("counter", {"counter"})):
        if funcs & fns:
            return key
    files = {f for f, fn in sites if f != "harness.py"}
    if files <= {"whole/render.py", "whole/measures.py", "../performance.py"} and "whole/render.py" in files:
        return "render"
    if files == {"../performance.py"}:
        return "performance"
    if funcs & {"write"} and not any(fn.startswith("plan") or fn in ("_plan_once", "compose", "habit_near", "drum_entrances", "entrances") for fn in funcs):
        return "writing"
    return "plan"


def trailer(row: dict) -> str:
    """A table's line from the code, as VOCABULARY.md carries it under the word's entry."""
    drawn = "drawn in " + ", ".join(row["drawn_by"]) if row["drawn_by"] else "read by nothing (counted and kept)"
    return f"`{row['name']}`: shape ({', '.join(row['shape'])}); {drawn}" + (f"; conditions {', '.join(row['feeds'])}" if row["feeds"] else "")


TRAILER = re.compile(r"^(\s*)\*(`[^`]+`: shape \(.*)\.\*\s*$")      # a trailer line: one table's line or several, joined by " · "


def trailers(path: str, rows: list, write: bool) -> list:
    """VOCABULARY.md's trailers against the code: [(line number, the table)] for each that is not what trailer() gives.
    With `write`, each is written again from the code, so the page's lines are the tool's and not a copy by hand."""
    by_name = {r["name"]: r for r in rows}
    lines = open(path, encoding="utf-8").read().split("\n")
    stale = []
    for i, line in enumerate(lines):
        m = TRAILER.match(line)
        if not m:
            continue
        names = re.findall(r"`([^`]+)`: shape \(", m.group(2))
        if not names or any(n not in by_name for n in names):
            stale += [(i + 1, n) for n in names if n not in by_name]
            continue
        fresh = f"{m.group(1)}*{' · '.join(trailer(by_name[n]) for n in names)}.*"
        if fresh != line.rstrip():
            stale += [(i + 1, n) for n in names]
            lines[i] = fresh
    if write and stale:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    return stale


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", help="write the map page here")
    ap.add_argument("--check", help="VOCABULARY.md: every table named, nothing else, and each trailer the code's own line")
    ap.add_argument("--trailers", help="VOCABULARY.md: write each table's trailer again from the code")
    a = ap.parse_args(argv)
    sites = draw_sites()
    rows = []
    for name, (module, builder, kwargs, shape, on_floor, mixture, what) in packtables.KEPT.items():
        feeds = sorted({n for n, (_, _, _, sh, *_) in packtables.KEPT.items() if n != name
                        and any(name in sources(n, c) for c in sh)})
        rows.append({"name": name, "module": module, "builder": builder, "shape": list(shape), "what": what,
                     "stage": stage_of(sites.get(name, set())), "drawn_by": sorted({fn for _, fn in sites.get(name, ())}), "feeds": feeds})
    if a.check:
        named, section, lead = set(), "", None
        for line in open(a.check, encoding="utf-8"):     # the entries' own names: the bold words opening a bullet (up to its dash), outside the Terms
            if line.startswith("## "):
                section, lead = line[3:].strip(), None
            elif line.startswith("- **") and section != "Terms":
                lead = ""
            if lead is not None:
                lead += " " + line.strip()
                if " — " in lead or not line.strip():
                    named |= set(re.findall(r"\*\*([a-z_]+(?:-[A-Za-z]+)?)\*\*", lead.split(" — ")[0]))
                    lead = None
        kept = set(packtables.KEPT)
        page_text = open(a.check, encoding="utf-8").read()   # a table kept a second time in double time (round 145) has its base's entry,
        named |= {n for n in kept if n.endswith(rhythm.DOUBLE_TABLE)   # where the page names it there in code type
                  and n[:-len(rhythm.DOUBLE_TABLE)] in named and f"`{n}`" in page_text}
        missing, extra = sorted(kept - named), sorted(named - kept - CONCEPTS)
        if missing:
            print("tables with no VOCABULARY entry:", ", ".join(missing))
        if extra:
            print("VOCABULARY entries naming no table:", ", ".join(extra))
        stale = trailers(a.check, rows, write=False)
        if stale:
            print("trailers that are not the code's line (python tools/vocab_map.py --trailers writes them):",
                  ", ".join(f"{n} (line {i})" for i, n in stale))
        drift = bool(missing or extra or stale)
    else:
        drift = False
    if a.trailers:
        done = trailers(a.trailers, rows, write=True)
        print(f"{a.trailers}: {len(done)} trailers written again")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(page(rows))
        print(f"{a.out}: {len(rows)} tables, {sum(len(r['feeds']) for r in rows)} edges")
    return 1 if drift else 0


def page(rows: list) -> str:
    by_stage = {k: [r for r in rows if r["stage"] == k] for k, _ in STAGES}
    out = ["# The vocabulary's map", "",
           "Generated by `python tools/vocab_map.py --out docs/idiom/vocabulary-map.md` from `packtables.KEPT` and the writer's",
           "source; do not edit by hand. The words themselves, what each counts and why it exists, are in `VOCABULARY.md`;",
           "this page is the index and the wiring: each table's shape (its conditionings), where it is drawn, and which",
           "tables its outcome conditions in turn (`SOURCES` in the tool names which table gives a conditioning its value).", "",
           "## The writing, stage by stage", "",
           "```mermaid", "flowchart LR",
           "  P[the plan: one draw a song] --> D[drums] --> B[bass] --> U[upper parts] --> M[the tune] --> C[the counter-line] --> R[render]", "```", ""]
    for key, title in STAGES:
        rs = by_stage[key]
        if not rs:
            continue
        out += [f"### {title} ({len(rs)})", "", "| table | shape | drawn in | conditions | what it counts |", "|---|---|---|---|---|"]
        for r in rs:
            out.append(f"| `{r['name']}` | {', '.join(r['shape'])} | {', '.join(r['drawn_by']) or '-'} | {', '.join(f'`{x}`' for x in r['feeds']) or '-'} | {r['what']} |")
        out.append("")
    out += ["## What conditions what", "",
            "One graph a stage: the stage's tables, and the tables whose outcome gives one of their conditionings its value",
            "(the label is the conditioning). Structural conditionings (the part, the meter, the chain's previous outcome, a",
            "place) are no edges. A word that feeds many stages (`habits`, `tempos`, the `balance` token) appears in each.", ""]
    nid = lambda n: n.replace("-", "_")   # noqa: E731
    for key, title in STAGES:
        rs = by_stage[key]
        if not rs:
            continue
        edges, srcs = [], set()
        for r in rs:
            for c in r["shape"]:
                for src in sources(r["name"], c):
                    if src in packtables.KEPT and src != r["name"]:
                        edges.append((src, r["name"], c))
                        srcs.add(src)
        out += [f"### {title}", "", "```mermaid", "flowchart LR"]
        mine = {r["name"] for r in rs}
        for src in sorted(srcs - mine):
            out.append(f'  {nid(src)}(["{src}"])')
        out.append(f'  subgraph stage_{key}["{title}"]')
        out += [f'    {nid(r["name"])}["{r["name"]}"]' for r in rs]
        out.append("  end")
        for src, dst, c in sorted(set(edges)):
            out.append(f"  {nid(src)} -- {c} --> {nid(dst)}")
        out += ["```", ""]
    return "\n".join(out)


if __name__ == "__main__":
    raise SystemExit(main())
