# Developer docs

Dev docs, terse, rationale first. These describe the `hoi4cm` package and
the migration off the monolith, for anyone extending or auditing the code.
Not user-facing. The user guide is the Starlight site in `site/`, published
by `.github/workflows/docs.yml`. A UI change that moves a menu, shortcut or
workflow updates the matching page in `site/src/content/docs/` in the same PR.

- **[architecture.md](architecture.md)**: package map, dataflow, the core
  facade convention, module-level singletons, threading model.
- **[monolith-migration.md](monolith-migration.md)**: the extraction story
  so far, the wiring convention, the migration status table, the extraction
  recipe, what's still deferred and why.
- **[performance.md](performance.md)**: scale targets, the profiling
  harness, the hot-path ledger, GIL guidance, cache inventory.
- Records of single changes, with their measurements. They describe the code as
  it was then and are not updated:
  [callbacks](perf-322-callbacks.md), [recovery snapshots](perf-323-recovery.md),
  [mouse wheel](perf-324-wheel.md), [scene index](perf-325-scene.md),
  [batch load worker](perf-326-worker.md), [icons](perf-327-icons.md),
  [background recovery writes](perf-385-recovery.md),
  [sidebar autosave](issue-331-autosave.md).
- **[testing.md](testing.md)**: fixture/isolation patterns, the headless
  constraint, manual verification checklist.
- **[wizards.md](wizards.md)**: the six wizard modules, `_shared.py`
  caches, the complexity ratchet.

Maintenance rule: any PR that changes architecture, hot paths, or migration
status updates the matching doc in the same PR.
