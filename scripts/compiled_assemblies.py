#!/usr/bin/env python3
"""Curated-assembly state, read from the private reference-genomes bucket.

refgen-compile writes the curated hap1/hap2 FASTAs to the bucket and records
nothing in the database, so the listing is the only source of truth for what can
actually be submitted. An OG that clears every database gate still cannot be
uploaded until its FASTAs are there: ENA-ref-genomes step 00 rejects it as
assembly_not_compiled, so the readiness funnel calls it 'needs compiling'
instead of 'ready to submit'.

Usage:
    python3 compiled_assemblies.py [listing.txt]   # refresh the listing, then summarise
"""

import re
import subprocess
import sys
from pathlib import Path

REMOTE = 's3://ocom.oceangenomes/analysed-data/reference-genomes'
INCLUDE = '*/assembly_curated/*.fasta.gz'

NEEDS_COMPILING = 'needs compiling'

# fLimFas1.hap1.cur.20240116.fasta.gz
_NAME_RE = re.compile(r'^(?P<tolid>[^.]+)\.(?P<hap>hap[12])\.cur\.(?P<date>\d{8})\.fasta\.gz$')


def fetch(path):
    """Refresh the listing from the bucket. Needs rclone and network access."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ['rclone', 'lsf', '-R', '--files-only', '--include', INCLUDE, REMOTE],
        capture_output=True, text=True, timeout=900,
    )
    if result.returncode != 0:
        raise RuntimeError(f"rclone listing of {REMOTE} failed: {result.stderr.strip()}")
    path.write_text(result.stdout)
    return path


def load(path):
    """Parse a listing into the set of curated FASTA basenames it holds."""
    return {line.strip().rsplit('/', 1)[-1]
            for line in Path(path).read_text().splitlines() if line.strip()}


def expected_names(tol_id, seq_date):
    """The two curated FASTA basenames an OG must have, or () if unnameable."""
    tolid = str(tol_id or '').strip()
    date = str(seq_date or '').strip()
    if not tolid or not date:
        return ()
    return tuple(f"{tolid}.{hap}.cur.20{date}.fasta.gz" for hap in ('hap1', 'hap2'))


def missing(names, tol_id, seq_date):
    """Curated FASTAs this OG still needs; () when both are present."""
    expected = expected_names(tol_id, seq_date)
    if not expected:
        return ()
    return tuple(n for n in expected if n not in names)


def apply_to_ref_rows(rows, names):
    """Re-label ref rows that clear every database gate but are not compiled yet.

    `rows` are REF_SQL records (mutated in place). Only rows with no
    blocking_action and no published assembly are considered: a submitted
    assembly needs no FASTA on disk, and an OG already stuck on an earlier gate
    keeps that gate as its one action.
    """
    relabelled = 0
    for row in rows:
        if row.get('blocking_action') or row.get('assembly_published'):
            continue
        if missing(names, row.get('tol_id'), row.get('ref_seq_date')):
            row['blocking_action'] = NEEDS_COMPILING
            relabelled += 1
    return relabelled


def main():
    path = (Path(sys.argv[1]) if len(sys.argv) > 1
            else Path(__file__).resolve().parent.parent / 'reports' / 'compiled_assemblies_listing.txt')
    print(f"Refreshing listing from {REMOTE} -> {path}")
    fetch(path)
    names = load(path)
    pairs = {}
    for name in names:
        m = _NAME_RE.match(name)
        if m:
            pairs.setdefault((m['tolid'], m['date']), set()).add(m['hap'])
    complete = sum(1 for haps in pairs.values() if haps == {'hap1', 'hap2'})
    print(f"{len(names)} curated FASTA(s): {complete} complete hap1+hap2 pair(s), "
          f"{len(pairs) - complete} with only one haplotype")


if __name__ == '__main__':
    main()
