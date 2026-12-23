# Import worker responsiveness investigation (#326)

No production scheduling or GC change is included. The real batch importer is
already threaded. In three private-Xvfb runs over 114 public MD files (26,245
focuses), a 5 ms Tk timer had maximum intervals 205.6/213.1/225.9 ms and p95
31.4/30.3/31.1 ms. Process-wide GC callbacks overlapped 186.1/193.5/209.7 ms of
the longest intervals; the longest individual collection was 182.9/188.6/209.2 ms.
Imports took 5.11/4.92/5.20 seconds.

A separate diagnostic process disabling cyclic GC during the batch reduced max
timer intervals to 49.5/38.7/42.4 ms and imports to 4.43/4.18/4.57 s. P95 remained
31.1/28.9/31.4 ms. This implicates collection in the worst pauses while leaving
ordinary Python thread contention unresolved. Disabling process-wide GC in the
application risks memory retention and simply moving collection pauses elsewhere;
that is not a safe narrowly justified production fix. No process-worker rewrite
or speculative yielding patch is included. Peak memory of this GC control was
not measured, and pause overlap alone does not isolate every scheduler effect.

```sh
DISPLAY=:99 python scripts/bench_focus_worker.py \
  --focus-dir /path/to/Millennium-Dawn/common/national_focus --out /tmp/worker.json
# Diagnostic only, separate process:
DISPLAY=:99 python scripts/bench_focus_worker.py --disable-gc \
  --focus-dir /path/to/Millennium-Dawn/common/national_focus --out /tmp/worker-control.json
```

Use a private Xvfb server. New models each sample; filesystem caches are
uncontrolled, normally warm from prior runs. Raw timer and GC start/end timestamps
and thread IDs are saved. The three rejected files are the same baseline empty or
non-focus fixtures (`00_titlebar_styles.txt`, `05_aln.txt`, `05_zombies.txt`).

The harness runs `batch_load_trees` in one worker while the main thread services
only the timer. It excludes application progress rendering, model installation,
GFX decoding and presented-frame latency. Normal and diagnostic controls are
separate processes, not randomized paired trials.

## Follow-up: attribution and the fix (2026-12)

MD at `bc8c5098ff`: 115 files, 26,405 focuses, Python 3.14.6, private Xvfb,
fresh process per run, main and branch interleaved, three runs each.

- **Phases.** Parsing is about 90% of the worker: 8.7 to 9.0 s total, with
  0.8 s for building. The slowest files are `05_usa.txt` (381 ms parse, 802
  focuses), `05_czech_republic.txt`, `05_poland.txt` and `05_china.txt`, at
  about 300 ms each. `05_japan.txt` is the one file where building is as slow
  as parsing, at about 150 ms each.
- **Gaps.** Every timer gap over 100 ms overlapped a generation-2 collection.
  The batch triggers three of them, each taking 200 to 290 ms, and they cover
  85 to 93% of each of those gaps. Gaps under 65 ms overlap little or no GC,
  and p95 stays near 40 ms. That residue is the pure-Python parser holding the
  GIL against the Tk thread.
- **Heap.** A full pass walks every tracked object. After the batch, 836k
  objects and 264 MB (traced) were live. Of those, 475k objects and 170 MB were
  the `ParsedFocusTree.focuses_data` and `raw_rewards` the build had already
  consumed. The batch results kept them until adoption, which reads only tree
  metadata.
- **Fix.** Each result keeps `replace(parsed, focuses_data=[], raw_rewards={})`.

| | main | branch |
|---|---:|---:|
| max timer gap | 244 / 229 / 258 ms | 159 / 153 / 145 ms |
| longest gen-2 pass | 218 / 201 / 227 ms | 115 / 105 / 94 ms |
| gen-2 total | 438 / 392 / 459 ms | 250 / 196 / 205 ms |
| peak RSS | 312 MB | 143 MB |
| worker | 8.7 / 8.7 / 9.4 s | 9.2 / 8.5 / 8.5 s |
| p95 gap | 38 to 40 ms | 40 to 41 ms |

The fix does not change p95.

Not adopted: calling `gc.freeze()` after each file and `gc.unfreeze()` at the
end cut the max gap to 52 to 63 ms. However, it only defers the full passes.
Once the app allocates after the load, the next gen-2 pass walks the whole
unfrozen heap on whichever thread triggers it. Keeping a loaded document frozen
permanently would leak the cycles of any tree replaced later.
