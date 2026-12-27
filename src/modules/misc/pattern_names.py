def resolve_pattern_name(requested, available):
    """Match a stored pattern name against the supplied spellings without changing the ID."""
    if not isinstance(requested, str):
        return None
    if requested in available:
        return requested
    folded = requested.casefold()
    return min((name for name in available if name.casefold() == folded), default=None)
