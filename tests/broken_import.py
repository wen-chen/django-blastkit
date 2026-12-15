"""A module that fails while it is imported, like a site module with a bad setting."""

raise RuntimeError("broken at import")
