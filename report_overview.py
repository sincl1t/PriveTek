"""Numeric source-check counts for history cards; never infer identity or risk."""

STATUSES = ('found', 'possible', 'not_found', 'unavailable', 'uncertain', 'skipped', 'disabled')


def summarize(snapshot):
    """Return only counts from stored coverage, or None when coverage is unknown.

    Counts cover recorded entries; total also includes entries omitted from the
    stored coverage. Those omitted entries are not guessed into a status bucket.
    User ownership decisions and finding-node counts are deliberately ignored.
    """
    if not isinstance(snapshot, dict):
        return None
    coverage = snapshot.get('coverage')
    if not isinstance(coverage, dict) or not isinstance(coverage.get('entries'), list):
        return None
    entries = coverage['entries']
    omitted = coverage.get('omitted', 0)
    if len(entries) > 100 or type(omitted) is not int or not 0 <= omitted <= 100000:
        return None
    counts = dict.fromkeys(STATUSES, 0)
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        status = entry.get('status')
        if not isinstance(status, str) or status not in counts:
            status = 'uncertain'
        counts[status] += 1
    return dict(counts, total=len(entries) + omitted, omitted=omitted)
