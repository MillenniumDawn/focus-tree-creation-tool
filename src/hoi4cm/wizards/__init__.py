"""HOI4 Content Maker wizards, one submodule each.

Import a wizard from its own submodule inside the menu callback that opens it.
Importing them here would load all six (~12k lines) on every launch, because
``ui/mod_loading.py`` imports ``_shared`` at module scope.
"""
