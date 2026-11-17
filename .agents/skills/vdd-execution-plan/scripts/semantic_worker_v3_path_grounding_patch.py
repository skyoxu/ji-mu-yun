"""ADR-0041: caller-selected source-bound path projections, with no defaults."""
from task_bindings import apply


def ground_v3_paths(root, payload, value):
    # Preserve the independent caller-scope freshness guard even without a
    # selected task binding. Metadata cannot bypass changed source inputs.
    import semantic_phase_source_scope as phase_scope
    phase_scope.current(root)
    return apply(root, payload, value)
