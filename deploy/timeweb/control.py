"""Private operator CLI. No HTTP entry point, no automatic scheduling or deployment."""

import argparse
import os
import sys
import job_store
from edge_cutover import change, CutoverBlocked, generation


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        'action',
        nargs='?',
        default='status',
        choices=('status', 'mirror', 'start', 'invalidate', 'cancel', 'activate'),
    )
    parser.add_argument('--key-id')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--coverage-reviewed', action='store_true')
    args = parser.parse_args()
    if args.action != 'status':
        if not args.apply or not args.key_id:
            parser.error('No change without --apply and --key-id')
        if args.action == 'activate' and not args.coverage_reviewed:
            parser.error('Activation requires a separate coverage review')
        if not os.getenv('EDGE_QUOTA_VERIFY'):
            parser.error('Use the configured operator environment')
    with job_store.connect() as db:
        if args.action == 'status':
            row = db.execute(
                """SELECT phase, covered_since,
                COALESCE(covered_since < clock_timestamp()-interval '65 minutes',FALSE) AS elapsed,
                key_id IS NOT DISTINCT FROM %s AS matches
                FROM privetek_edge_transition WHERE singleton""",
                (generation(args.key_id) if args.key_id else None,),
            ).fetchone()
            if not row:
                raise CutoverBlocked('missing state')
        else:
            row = change(db, args.action, args.key_id)
    print(row)


if __name__ == '__main__':
    try:
        main()
    except CutoverBlocked as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit('Database operation failed. Confirm state with status before retrying.')
