# Rattle against Rust: a benchmark anybody can run again

This folder measures how long a build takes, how fast the program runs, how big it is and how long the proof takes, for Rattle and for `rustc`, on eight programs that are the same `.rs` file for both compilers. The page "How fast is Rattle compared to Rust?" on the website is made from its results.

```sh
tar -xf rattle-x86_64-linux.tar.xz
bash run.sh rattle-x86_64-linux out --runs 20
```

`run.sh` needs Docker and four processors that nothing else uses, and takes about half an hour. It builds the container from `Dockerfile` (current stable Rust, `perf`, Python), runs `bench.py`, and writes `out/results.json` (every sample), `out/tables.txt` and `out/speed.html`.

| File | What it is |
|---|---|
| `bench.py` | The measuring: builds, sizes, run times, allocator diagnostics, proofs. One command at a time, the order shuffled in every round, a warm-up first |
| `gen.py` | The input files, from fixed seeds |
| `report.py` | `results.json` to tables, or to the text of the web page |
| `programs/` | The eight programs, `hello`, and `wordcount_fx` (the same count with a hash function written in the file) |
| `proofs/spikes/` | A package with two functions that have contracts, one with a loop invariant |

What it records: wall clock, CPU time (user plus system) and the largest resident memory of the child, from `wait4`. `perf stat` counts instructions and cycles too where the machine lets a program read the processor's counters; virtual machines often don't, and then only time is recorded, and the results file says so. Rust is built the way a user would (`cargo build`, `cargo build --release`) and with the flags the page names. Rattle is built with `rattle build --unproved` and with `-O3`; the proof is timed on its own, with `cargo-rattle prove`.

Every program's output is compared between all builds before anything is timed.
