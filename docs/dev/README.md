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
- **[perf-385-recovery.md](perf-385-recovery.md)**: bounded background recovery
  writes, callback timings, timer intervals, and memory measurements.
- **[issue-331-autosave.md](issue-331-autosave.md)**: sidebar recovery regression
  reproduction and verification evidence.
- **[testing.md](testing.md)**: fixture/isolation patterns, the headless
  constraint, manual verification checklist.
- **[wizards.md](wizards.md)**: the six wizard modules, `_shared.py`
  caches, the verbatim-extraction convention.

Maintenance rule: any PR that changes architecture, hot paths, or migration
status updates the matching doc in the same PR.
