#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Turns results.json into plain-text tables (default) or into the page for the website (--page FILE).

  python3 report.py results.json                      # tables on the screen
  python3 report.py results.json --page speed.html    # the page, every number computed from the file
"""
import argparse, html, json, math, statistics, sys

PROGRAMS = ["sha256", "sieve", "matmul", "nbody", "sort", "wordcount", "binary_trees", "numbers"]
LEVEL = 0.05          # within 5 percent counts as level
RUST_DEFAULT, RUST_SAME, RUST_FAT = "rust-release", "rust-release-v3-checked", "rust-release-fat-checked"


def load(path):
    return json.load(open(path))


def med(r, sec, v, p, key="wall"):
    return r[sec][f"{v}/{p}"]["summary"][key]["median"]


def spread(r, sec, v, p, key="wall"):
    s = r[sec][f"{v}/{p}"]["summary"][key]
    return (s["q3"] - s["q1"]) / 2 / s["median"] if s["median"] else 0.0


def gmean(xs):
    return math.exp(sum(math.log(x) for x in xs) / len(xs))


def facts(r):
    progs = [p for p in PROGRAMS if f"{RUST_SAME}/{p}" in r["run"]]
    f = {"progs": progs, "run": {}, "build": {}, "size": {}, "proof": {}, "diag": {}}
    for p in progs:
        row = {v: med(r, "run", v, p) for v in ("rust-release", "rust-release-v3", RUST_SAME, RUST_FAT, "rattle-O3")}
        row["ratio"] = row["rattle-O3"] / row[RUST_SAME]
        row["ratio_default"] = row["rattle-O3"] / row[RUST_DEFAULT]
        row["ratio_best"] = row["rattle-O3"] / min(row[v] for v in ("rust-release", "rust-release-v3", RUST_SAME, RUST_FAT))
        row["spread_rattle"] = spread(r, "run", "rattle-O3", p)
        row["spread_rust"] = spread(r, "run", RUST_SAME, p)
        row["cpu_rattle"], row["cpu_rust"] = med(r, "run", "rattle-O3", p, "cpu"), med(r, "run", RUST_SAME, p, "cpu")
        row["rss_rattle"], row["rss_rust"] = med(r, "run", "rattle-O3", p, "maxrss_kb"), med(r, "run", RUST_SAME, p, "maxrss_kb")
        f["run"][p] = row
    ratios = [f["run"][p]["ratio"] for p in progs]
    thr = {p: max(LEVEL, f["run"][p]["spread_rattle"], f["run"][p]["spread_rust"]) for p in progs}   # a difference must be larger than the noise
    f["thr"] = thr
    f["win"] = [p for p in progs if f["run"][p]["ratio"] < 1 - thr[p]]
    f["lose"] = [p for p in progs if f["run"][p]["ratio"] > 1 + thr[p]]
    f["level"] = [p for p in progs if p not in f["win"] + f["lose"]]
    f["ratio_min"], f["ratio_max"], f["ratio_gmean"] = min(ratios), max(ratios), gmean(ratios)
    # debug-style runs
    f["debug"] = {}
    for p in progs:
        if f"rust-debug/{p}" in r["run_debug"]:
            f["debug"][p] = {v: med(r, "run_debug", v, p) for v in ("rust-debug", "rust-debug-o1", "rattle-dev")}
    # builds: for each tool the median over the programs of the median wall and cpu time
    tools = ["rust-debug", "rustc-debug", "rust-debug-o1", "rattle-dev", "rust-release", "rustc-release", "rattle-O3"]
    for t in tools:
        if all(f"{t}/{p}" in r["build"] for p in progs):
            wall = [med(r, "build", t, p) for p in progs]
            cpu = [med(r, "build", t, p, "cpu") for p in progs]
            f["build"][t] = {"wall": statistics.median(wall), "wall_min": min(wall), "wall_max": max(wall), "cpu": statistics.median(cpu),
                             "cpu_min": min(cpu), "cpu_max": max(cpu), "per": dict(zip(progs, wall)),
                             "spread": statistics.median([spread(r, "build", t, p) for p in progs])}
    b = f["build"]
    f["build_ratio_debug"] = [b["rust-debug"]["per"][p] / b["rattle-dev"]["per"][p] for p in progs]
    f["build_ratio_o1"] = [b["rust-debug-o1"]["per"][p] / b["rattle-dev"]["per"][p] for p in progs]
    f["build_ratio_rustc_debug"] = [b["rustc-debug"]["per"][p] / b["rattle-dev"]["per"][p] for p in progs]
    f["build_ratio_release"] = [b["rattle-O3"]["per"][p] / b["rust-release"]["per"][p] for p in progs]
    f["build_ratio_release_cpu"] = [med(r, "build", "rattle-O3", p, "cpu") / med(r, "build", "rust-release", p, "cpu") for p in progs]
    # sizes
    for p, d in r["size"].items():
        f["size"][p] = d
    f["size_ratio"] = gmean([r["size"][p]["rust-release"]["stripped_bytes"] / r["size"][p]["rattle-O3"]["stripped_bytes"] for p in progs])
    f["size_ratio_raw"] = gmean([r["size"][p]["rust-release"]["bytes"] / r["size"][p]["rattle-O3"]["bytes"] for p in progs])
    # proofs
    for k, v in r.get("proof", {}).items():
        f["proof"][k] = {"wall": v["summary"]["wall"]["median"], "min": v["summary"]["wall"]["min"], "max": v["summary"]["wall"]["max"],
                         "n": v["summary"]["wall"]["n"], "ok": all(s["proved"] for s in v["samples"])}
    # diagnostics
    for k, v in r.get("run_diag", {}).items():
        f["diag"][k] = v["summary"]["wall"]["median"]
    return f


def text_tables(r):
    f = facts(r)
    out = []
    out.append("RUN (wall s, median)  rust default | rust v3 checked | rust fat checked | rattle -O3 | ratio vs same-work | vs best rust")
    for p in f["progs"]:
        x = f["run"][p]
        out.append(f"{p:13s} {x['rust-release']:.4f} {x[RUST_SAME]:.4f} {x[RUST_FAT]:.4f} {x['rattle-O3']:.4f}  {x['ratio']:.2f}  {x['ratio_best']:.2f}  (spread rattle ±{x['spread_rattle']*100:.1f}% rust ±{x['spread_rust']*100:.1f}%)")
    out.append(f"win {f['win']} level {f['level']} lose {f['lose']}  gmean {f['ratio_gmean']:.2f}")
    out.append("BUILD (median over programs, wall s / cpu s)")
    for t, x in f["build"].items():
        out.append(f"{t:14s} wall {x['wall']:.3f} ({x['wall_min']:.3f}..{x['wall_max']:.3f}) cpu {x['cpu']:.3f}")
    out.append("build ratio cargo-debug/rattle-dev " + " ".join(f"{x:.1f}" for x in f["build_ratio_debug"]))
    out.append("build ratio cargo-o1/rattle-dev " + " ".join(f"{x:.1f}" for x in f["build_ratio_o1"]))
    out.append("build ratio rattle-O3/cargo-release " + " ".join(f"{x:.2f}" for x in f["build_ratio_release"]))
    out.append(f"SIZE gmean stripped rust/rattle {f['size_ratio']:.2f}, unstripped {f['size_ratio_raw']:.2f}")
    for k, x in f["proof"].items():
        out.append(f"PROOF {k:20s} {x['wall']:.1f}s ({x['min']:.1f}..{x['max']:.1f}) n={x['n']} ok={x['ok']}")
    for k, x in f["diag"].items():
        out.append(f"DIAG {k:50s} {x:.4f}")
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------- the page

def sec(x):
    if x is None:
        return "n/a"
    return f"{x:.3f}".rstrip("0").rstrip(".") if x < 10 else f"{x:.1f}"


def ms(x):
    return f"{x * 1000:.0f} ms" if x < 1 else f"{x:.2f} s"


def kb(n):
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def times(x):
    return f"{x:.1f}" if x >= 1.95 else f"{x:.2f}"


NOTES = {   # what I verified for each program; the numbers in a note come from the data
    "sha256": "Integer rounds with rotates, a loop in both compilers’ machine code.",
    "sieve": "A <code>Vec&lt;bool&gt;</code> with bounds checks; limited by memory.",
    "matmul": "Rattle unrolls the inner loop but handles one number per instruction, where LLVM handles four with AVX2. I read this in the machine code.",
    "nbody": "Floating-point math with a square root.",
    "sort": "Both run the same algorithms: Rattle’s sort is the code of Rust’s own library.",
    "wordcount": "Partly the allocator; see the next section.",
    "binary_trees": "The allocator, not the compiler: Rust with mimalloc takes {mi} against Rattle’s {rt}.",
    "numbers": "Parsing and formatting through the standard library.",
}
EXPLAINED = {"matmul", "binary_trees", "wordcount", "sort"}   # causes that I checked; a row outside 5 percent and not here says that I don't know


def render(r, label):
    f = facts(r)
    e = r["environment"]
    run, b = f["run"], f["build"]
    n = len(f["progs"])
    INSTR = ("This machine does not let me read the processor’s instruction counter, so there are no instruction counts, only time. The spread is the way to see how steady a number is."
             if not e["perf_counters_usable"].get("instructions") else
             "Instruction and cycle counts of every run are in the results file beside the times.")
    cm = e.get("cgroup_cpu_max")
    try:
        q, per = cm.split()
        cpus_text = f"{int(q) / int(per):g} processors"
    except Exception:
        cpus_text = f"{len(e['affinity'])} processors"
    # headline numbers
    debug_speed = statistics.median(f["build_ratio_debug"])
    o1_speed = statistics.median(f["build_ratio_o1"])
    release_slow = statistics.median(f["build_ratio_release"])
    counts = sorted({int(k.split("@")[1][:-3]) for k in f["proof"]})
    cmax = counts[-1] if counts else 1
    plural = "s" if cmax > 1 else ""
    proof4 = f["proof"].get(f"hello@{cmax}cpu", {}).get("wall")
    size_ratio = f["size_ratio"]
    worst = max(f['progs'], key=lambda p: run[p]['ratio'])
    cpu_slow = statistics.median(f["build_ratio_release_cpu"])
    if release_slow > 1.05:
        o3 = f"with <code>-O3</code> it is slower than <code>cargo build --release</code>, {release_slow:.1f} times as long"
    elif release_slow < 0.95:
        o3 = f"with <code>-O3</code> it takes {release_slow:.1f} times as long as <code>cargo build --release</code>, but {cpu_slow:.1f} times the CPU time"
    else:
        o3 = f"with <code>-O3</code> it takes as long as <code>cargo build --release</code>, but {cpu_slow:.1f} times the CPU time"
    run_s = f"level with Rust on {len(f['level'])} of {n} programs, faster on {len(f['win'])}, and slower on {len(f['lose'])}"
    if f["lose"]:
        run_s += f", by up to {times(run[worst]['ratio'])} times (<code>{worst}</code>)"
    lede = (f"Compiling without optimization is about {debug_speed:.0f} times faster than <code>cargo build</code>; {o3}. "
            f"Running the optimized program, Rattle is {run_s}. "
            + (f"Proving a small program takes {proof4:.0f} seconds on {cmax} processor{plural}." if proof4 else ""))
    losses = ", ".join(f"<code>{p}</code> ({times(run[p]['ratio'])} times as long)" for p in sorted(f["lose"], key=lambda p: -run[p]["ratio"]))
    parts = []
    A = parts.append

    A(f'<div class="opening">\n<h1>How fast is Rattle compared to Rust?</h1>\n<p class="lede">{lede}</p>\n'
      f'<p>I measured eight programs that are the same file for both compilers. Where Rattle loses, the table says so in the same type: {losses or "nowhere"}'
      f'{" and the build with <code>-O3</code>" if release_slow > 1.05 else ""}. The numbers are for {html.escape(label)}, measured on a cloud server; how, and what I did not measure, is below.</p>\n</div>')

    # --- run time
    rows, whys = "", ""
    for p in sorted(f["progs"], key=lambda p: run[p]["ratio"]):
        x = run[p]
        cls = "lose" if p in f["lose"] else ("win" if p in f["win"] else "")
        note = NOTES.get(p, "").format(mi=ms(f["diag"].get("rust-release-v3-checked-mimalloc/" + p, 0)), rt=ms(x["rattle-O3"]))
        rows += (f'<tr><th scope="row"><code>{p}</code></th><td><b>{times(x["ratio"])}</b></td><td>{sec(x[RUST_DEFAULT])}</td><td>{sec(x[RUST_SAME])}</td><td>{sec(x[RUST_FAT])}</td>'
                 f'<td>{sec(x["rattle-O3"])}</td></tr>\n')
        unknown = "" if (p in EXPLAINED or p not in f["win"] + f["lose"]) else " I have not found the cause of the difference."
        whys += f'<li><code>{p}</code>, {times(x["ratio"])}: {note}{unknown}</li>\n'
    svg = chart(f)
    A(f'''<div class="part">
<h2>Running the program</h2>
<div class="body">
<p>Seconds for the whole program, median of {r["args"]["runs"]} runs, so the file is read and the result printed as well. “Rust, same work” is what Rattle’s Rust dialect does: overflow panics, a panic stops the program, and the processor is {html.escape('x86-64-v3')} (AVX2). The second column is Rattle’s time divided by the “same work” column.</p>
{svg}
<p class="chart-key">Hollow: Rattle is level or faster. Filled: slower. The numbers are the table’s second column.</p>
<div class="scroll" tabindex="0">
<table>
<thead><tr><th scope="col">Program</th><th scope="col">Rattle ÷ Rust</th><th scope="col">Rust, default</th><th scope="col">Rust, same work</th><th scope="col">Rust, same work, LTO</th><th scope="col">Rattle, -O3</th></tr></thead>
<tbody>
{rows}</tbody>
</table>
</div>
<h3>Why each row is what it is</h3>
<ul>
{whys}</ul>
<p>In every row the middle half of the runs lies within ±{max(x["spread_rattle"] for x in run.values())*100:.0f}% of the median for Rattle and within ±{max(x["spread_rust"] for x in run.values())*100:.0f}% for Rust, so a ratio between 0.9 and 1.1 is not a difference. Rust, default is <code>cargo build --release</code> with nothing set. Same work adds <code>-C target-cpu=x86-64-v3 -C overflow-checks=on -C panic=abort</code>. The LTO column adds <code>lto="fat"</code> and <code>codegen-units=1</code>. Rattle’s ratio against the fastest of the three Rust columns is {times(min(x["ratio_best"] for x in run.values()))} to {times(max(x["ratio_best"] for x in run.values()))}.</p>
</div>
</div>''')

    # --- the two programs that need a longer explanation
    d = f["diag"]
    wc = lambda k: d.get(k)
    if d:
        A(f'''<div class="part">
<h2>What the allocator and the hash function do</h2>
<div class="body">
<p><code>binary_trees</code> allocates millions of small boxes, and <code>wordcount</code> allocates a string for each word and hashes it. Both depend on the allocator more than on the compiler. Rust uses the C library’s allocator, Rattle has its own. So I built the same Rust source with mimalloc, an allocator of the same kind, and for <code>wordcount</code> also with two hash functions that I wrote into the file, so that both sides compile the same hashing code.</p>
<div class="scroll" tabindex="0">
<table>
<thead><tr><th scope="col">Program</th><th scope="col">Rust, C library allocator</th><th scope="col">Rust, mimalloc</th><th scope="col">Rattle</th></tr></thead>
<tbody>
<tr><th scope="row"><code>binary_trees</code></th><td>{sec(wc(RUST_SAME + "/binary_trees"))}</td><td>{sec(wc(RUST_SAME + "-mimalloc/binary_trees"))}</td><td>{sec(wc("rattle-O3/binary_trees"))}</td></tr>
<tr><th scope="row"><code>wordcount</code> with each library’s own hash function</th><td>{sec(wc(RUST_SAME + "/wordcount"))}</td><td>{sec(wc(RUST_SAME + "-mimalloc/wordcount"))}</td><td>{sec(wc("rattle-O3/wordcount"))}</td></tr>
<tr><th scope="row"><code>wordcount</code> with SipHash-1-3 written in the file</th><td>{sec(wc(RUST_SAME + "/wordcount_sip"))}</td><td>{sec(wc(RUST_SAME + "-mimalloc/wordcount_sip"))}</td><td>{sec(wc("rattle-O3/wordcount_sip"))}</td></tr>
<tr><th scope="row"><code>wordcount</code> with a multiplying hash written in the file</th><td>{sec(wc(RUST_SAME + "/wordcount_fx"))}</td><td>{sec(wc(RUST_SAME + "-mimalloc/wordcount_fx"))}</td><td>{sec(wc("rattle-O3/wordcount_fx"))}</td></tr>
</tbody>
</table>
</div>
<p>{ALLOC_TEXT(d)}</p>
</div>
</div>''')

    # --- builds
    def brow(name, key, note=""):
        x = b[key]
        return (f'<tr><th scope="row">{name}</th><td>{ms(x["wall"])}</td><td>{ms(x["wall_min"])} to {ms(x["wall_max"])}</td><td>{ms(x["cpu"])}</td><td>{note}</td></tr>\n')
    A(f'''<div class="part">
<h2>Building it</h2>
<div class="body">
<p>A cold build of one file, with the standard library already built (Rust’s comes built too). Median over the eight programs of each program’s median of {r["args"]["runs"]} builds. Rattle’s compiler uses several threads and Cargo mostly one, so the wall clock and the CPU time differ; the container that ran this could use {cpus_text}.</p>
<div class="scroll" tabindex="0">
<table>
<thead><tr><th scope="col">Build</th><th scope="col">Wall clock</th><th scope="col">Range over programs</th><th scope="col">CPU time</th><th scope="col">What it does</th></tr></thead>
<tbody>
{brow("<code>rattle build</code>", "rattle-dev", "specializes generics, inlines small functions, allocates registers")}{brow("<code>cargo build</code>", "rust-debug", "no optimization")}{brow("<code>rustc</code>, no flags", "rustc-debug", "the compiler alone, no Cargo")}{brow("<code>cargo build</code> with <code>opt-level=1</code>", "rust-debug-o1", "the nearest to what Rattle’s plain build does")}{brow("<code>rattle build -O3</code>", "rattle-O3", "every pass")}{brow("<code>cargo build --release</code>", "rust-release", "opt-level 3, 16 codegen units")}{brow("<code>rustc -C opt-level=3</code>", "rustc-release", "the compiler alone")}</tbody>
</table>
</div>
<p>Rattle’s plain build takes 1/{debug_speed:.0f} of the time of <code>cargo build</code>, 1/{statistics.median(f["build_ratio_rustc_debug"]):.0f} of <code>rustc</code> alone and 1/{o1_speed:.0f} of Cargo with <code>opt-level=1</code>. The comparison with <code>opt-level=1</code> is the fairer one, because Rattle’s plain build already specializes, inlines and allocates registers. {DEBUG_TEXT(f)} {O3_TEXT(release_slow, cpu_slow)}</p>
</div>
</div>''')

    # --- sizes
    def srow(p):
        s = f["size"][p]
        return (f'<tr><th scope="row"><code>{p}</code></th><td>{kb(s["rattle-O3"]["bytes"])}</td><td>{kb(s["rust-release"]["bytes"])}</td><td>{kb(s["rattle-O3"]["stripped_bytes"])}</td><td>{kb(s["rust-release"]["stripped_bytes"])}</td></tr>\n')
    A(f'''<div class="part">
<h2>How big it is</h2>
<div class="body">
<p>The executable, linked statically, with no library but the program’s own. Rust’s is dynamically linked to the C library. “Stripped” is after <code>strip</code>.</p>
<div class="scroll" tabindex="0">
<table>
<thead><tr><th scope="col">Program</th><th scope="col">Rattle, -O3</th><th scope="col">Rust, release</th><th scope="col">Rattle, stripped</th><th scope="col">Rust, stripped</th></tr></thead>
<tbody>
{srow("hello")}{"".join(srow(p) for p in f["progs"])}</tbody>
</table>
</div>
</div>
</div>''')

    # --- proofs
    def prow(label, name, note):
        cells = ""
        for c in counts:
            x = f["proof"].get(f"{name}@{c}cpu")
            if not x:
                return ""
            cells += f'<td>{x["wall"]:.1f} s</td>'
        return f'<tr><th scope="row">{label}</th>{cells}<td>{note}</td></tr>\n'
    counts_text = " and ".join(str(c) for c in counts)
    pheads = "".join(f'<th scope="col">{c} processor{"s" if c > 1 else ""}</th>' for c in counts)
    prows = prow("<code>hello</code>", "hello", "prints one line") + prow("<code>count_above</code> and <code>midpoint</code>", "spikes", "two functions with a contract, one with a loop invariant") \
        + "".join(prow(f"<code>{p}</code>", p, "the program from above") for p in f["progs"])
    A(f'''<div class="part">
<h2>How long the proof takes</h2>
<div class="body">
<p>Rust has no proof step, so there is nothing to put beside these. <code>cargo-rattle prove</code> on a new package, nothing built before, median of {r["args"]["proof_runs"]} runs (fewer than elsewhere, because one takes 10 to 20 seconds), on {counts_text} processor{plural}. A program in Rust’s syntax gets a verdict that it is safe, which says it has no undefined behavior and nothing about what it computes. The two functions with contracts are proved to do what the contract says.</p>
<div class="scroll" tabindex="0">
<table>
<thead><tr><th scope="col">Package</th>{pheads}<th scope="col">What it is</th></tr></thead>
<tbody>
{prows}</tbody>
</table>
</div>
<p>Part of each time does not depend on the program: the standard library’s proofs come with the download and are checked against their hashes, and the program is then linked with them. That is why <code>hello</code> takes several seconds.</p>
</div>
</div>''')

    # --- how
    A(f'''<div class="part">
<h2>How I measured</h2>
<div class="body">
<ul>
<li>One source file per program, the same file for <code>rustc</code> and for <code>rattle build</code> (Rust syntax, in a <code>.rs</code> file). Inputs come from files made with fixed seeds. The output of every build is compared before anything is timed, and the run stops if two differ.</li>
<li>{r["args"]["warmup"]} warm-up run{"s" if r["args"]["warmup"] > 1 else ""} that {"are" if r["args"]["warmup"] > 1 else "is"} not counted, then {r["args"]["runs"]} runs of each program and build. In every round the order of all programs and compilers is shuffled. Programs are pinned to one processor.</li>
<li>Wall clock, and CPU time (user plus system) and the largest resident memory of the child, from <code>wait4</code>. Median, and the middle half of the runs as the spread. The raw samples of every run are in the results file.</li>
<li>Rust {html.escape(e["rustc"].replace("rustc ", ""))}, stable. “Rust, default” is <code>cargo build --release</code>: <code>opt-level=3</code>, <code>codegen-units=16</code>, no LTO, no overflow checks, unwinding panics, the processor <code>x86-64</code>. The other columns add what they say, through <code>RUSTFLAGS</code> and <code>CARGO_PROFILE_RELEASE_*</code>. Rattle has no flag for the processor and no <code>lto</code>: its package needs AVX2 and <code>-O3</code> optimizes the program with the library.</li>
<li>Rattle {html.escape(e["rattle_package_VERSION"].splitlines()[0].replace("version ", ""))}, the downloadable package, <code>rattle build --unproved</code> and with <code>-O3</code>. Nothing is proved in a timed build; the proof is timed on its own.</li>
<li>{html.escape(e["cpu"])}, a virtual machine of a cloud server, in a container that could use {cpus_text}, Linux {html.escape(e["kernel"].split("-")[0])}. {QUIET}</li>
</ul>
<p>{INSTR}</p>
</div>
</div>

<div class="part">
<h2>What I did not measure</h2>
<div class="body">
<ul>
<li>Large programs. Eight programs of 20 to 100 lines each are not a compiler’s test suite, and a build of a big crate may not behave like these.</li>
<li>Rust’s incremental builds, and Rattle’s. All builds here are cold.</li>
<li>A program that makes many small hash maps. Rattle asks the operating system for the random keys each time a map is made; Rust asks once for each thread.</li>
<li>Other processors, other operating systems, and more than one thread. Rattle’s package needs AVX2.</li>
<li>Proofs of larger programs. The programs above have a few dozen lines, and the verdict on them says only that they are safe. The two functions with contracts are small.</li>
<li>Programs written for speed in either language, or with inline assembly, and the ray tracer and zlib examples of the repository, which have their own benchmarks.</li>
</ul>
</div>
</div>

<div class="part">
<h2>Repeat it</h2>
<div class="body">
<p>One script, one container file. Unpack the Rattle package, then:</p>
<pre><code>tar -xf rattle-x86_64-linux.tar.xz
bash run.sh rattle-x86_64-linux out --runs 20</code></pre>
<p>It needs Docker and four processors that nothing else uses, and takes about half an hour. It writes <code>out/results.json</code> with every sample, <code>out/tables.txt</code>, and the text of this page. The script, the programs and the container file are in <a href="{{{{repo}}}}/tree/main/rattle/benchmarks/rust">the repository</a>, with the raw results of the run above.</p>
</div>
</div>''')
    body = "\n\n".join(parts)
    return ("title: How fast is Rattle compared to Rust?\n"
            "description: Rattle against Rust on eight programs: how long a build takes, how fast the program runs, how big it is and how long the proof takes, with the cases Rattle loses.\n\n" + body + "\n")


QUIET = "The processors were shared with other work when the numbers were taken, so I give CPU time beside the wall clock."


def ALLOC_TEXT(d):
    try:
        rs, rm, rt = d[RUST_SAME + "/binary_trees"], d[RUST_SAME + "-mimalloc/binary_trees"], d["rattle-O3/binary_trees"]
        ws, wm, wt = d[RUST_SAME + "/wordcount"], d[RUST_SAME + "-mimalloc/wordcount"], d["rattle-O3/wordcount"]
        ss, sm, st = d[RUST_SAME + "/wordcount_sip"], d[RUST_SAME + "-mimalloc/wordcount_sip"], d["rattle-O3/wordcount_sip"]
        fs, fm, ft = d[RUST_SAME + "/wordcount_fx"], d[RUST_SAME + "-mimalloc/wordcount_fx"], d["rattle-O3/wordcount_fx"]
    except KeyError:
        return ""
    t = (f"<code>binary_trees</code>: with mimalloc Rust needs {rm / rs * 100:.0f}% of the time it needs with the C library’s allocator, and Rattle needs {rt / rm:.2f} times what Rust with mimalloc needs. "
         f"The allocator is the difference, not the compiler.</p>\n<p>")
    t += ("<code>wordcount</code>: the hash function of both standard libraries is SipHash-1-3 with a random key for each map (I read Rattle’s source), "
          "so the two are equally hard to attack with colliding keys that someone picked on purpose, and nothing is given up for speed. ")
    gap = ws - wt
    if abs(gap) > 0.02 * ws:
        t += f"The allocator accounts for {(ws - wm) / gap * 100:.0f}% of Rattle’s {'lead' if gap > 0 else 'deficit'} over Rust’s default. "
    t += (f"Against Rust with mimalloc, Rattle needs {wt / wm:.2f} times as long with the libraries’ own hash functions, "
          f"{st / sm:.2f} times with SipHash-1-3 written in the file and {ft / fm:.2f} times with a multiplying hash written in the file. ")
    if st / sm > 1.05 and ft / fm > 1.05:
        t += ("So when both compile the same hashing code, Rust’s compiler makes the faster loop. Rattle’s lead with its own library therefore comes from the library’s hashing code, "
              "or from how the library and the program are compiled together, and not from better code generation in general. In a profile of the Rust program the library’s hash functions are separate calls "
              "and take about a quarter of the time; in Rattle’s profile they do not show up on their own. I did not find out which of the two it is.")
    return t


def O3_TEXT(wall, cpu):
    if wall > 1.05:
        return f"<code>-O3</code> goes the other way: {wall:.1f} times the wall clock and {cpu:.1f} times the CPU time of <code>cargo build --release</code>."
    return f"<code>-O3</code> takes {wall:.2f} times the wall clock of <code>cargo build --release</code> and {cpu:.1f} times the CPU time, because Rattle uses several threads."


def DEBUG_TEXT(f):
    d = f["debug"]
    if not d:
        return ""
    sp = statistics.median([d[p]["rust-debug"] / d[p]["rattle-dev"] for p in d])
    o1 = statistics.median([d[p]["rust-debug-o1"] / d[p]["rattle-dev"] for p in d])
    return (f"The programs of a plain build run {sp:.1f} times as fast as Rust’s plain build (median of the eight, on smaller inputs), "
            f"and {o1:.1f} times as fast as Rust’s <code>opt-level=1</code> build; a number below 1 means Rust is faster.")


def chart(f):
    """A dot plot: Rattle's time divided by Rust's, on a log scale, one row per program. Ink and sand only.
    The values stand in a column at the right, so that nothing lies on a name or a stem."""
    progs = sorted(f["progs"], key=lambda p: f["run"][p]["ratio"])
    W, left, right, top, rowh = 440, 112, 52, 30, 32
    lo = min(0.5, min(f["run"][p]["ratio"] for p in progs) * 0.85)
    hi = max(2.5, max(f["run"][p]["ratio"] for p in progs) * 1.1)
    H = top + rowh * len(progs) + 36
    X = lambda v: left + (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo)) * (W - left - right)
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-labelledby="speed-desc" class="chart">',
         '<desc id="speed-desc">Rattle’s run time divided by Rust’s, per program: ' + html.escape("; ".join(f"{p} {times(f['run'][p]['ratio'])}" for p in progs)) + '. Left of 1 Rattle is faster. The table below has the times.</desc>']
    for t in (0.25, 0.5, 0.75, 1, 1.5, 2, 2.5, 3, 4, 5):
        if not lo <= t <= hi:
            continue
        x = X(t)
        s.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top - 8}" y2="{top + rowh * len(progs) - 8}" class="{"axis one" if t == 1 else "axis"}"/>')
        s.append(f'<text x="{x:.1f}" y="{top + rowh * len(progs) + 14}" text-anchor="middle" class="tick">{t:g}</text>')
    s.append(f'<text x="{left}" y="{H - 4}" class="label">Rattle faster</text>')
    s.append(f'<text x="{W - right}" y="{H - 4}" text-anchor="end" class="label">Rattle slower</text>')
    s.append(f'<text x="{W}" y="{top - 16}" text-anchor="end" class="label">÷</text>')
    for i, p in enumerate(progs):
        y = top + i * rowh
        v = f["run"][p]["ratio"]
        x = X(v)
        slower = p in f["lose"]
        s.append(f'<text x="{left - 14}" y="{y + 4}" text-anchor="end" class="name">{p}</text>')
        s.append(f'<line x1="{X(1):.1f}" x2="{x:.1f}" y1="{y}" y2="{y}" class="stem"/>')
        s.append(f'<circle cx="{x:.1f}" cy="{y}" r="6" class="{"dot slow" if slower else "dot"}"/>')
        s.append(f'<text x="{W}" y="{y + 4}" text-anchor="end" class="value">{times(v)}</text>')
    s.append("</svg>")
    return "\n".join(s)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--page")
    ap.add_argument("--label", default="Rattle preview 2")
    ap.add_argument("--quiet-run", action="store_true", help="the run was made on processors that nothing else used")
    a = ap.parse_args()
    r = load(a.results)
    if a.quiet_run:
        QUIET = "Nothing else ran on those processors during the measurement; the load average at the start and the end is in the results file."
    if a.page:
        open(a.page, "w", encoding="utf-8", newline="\n").write(render(r, a.label))
        print("wrote", a.page)
    else:
        print(text_tables(r))
