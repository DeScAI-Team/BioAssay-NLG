#!/usr/bin/env python3
"""
CLI script for Slurm-based parallel extraction of PubChem bioassay data.

Processes all JSON files in an input directory and writes results to a single
JSONL file (one line per assay).

Usage:
    python extract_cli.py --input-dir /path/to/jsons --output /path/to/output.jsonl --db /path/to/cid_sid.db

Exit codes:
    0 - All files processed successfully
    1 - One or more files failed to process
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from cid_sid_db import CidSidDatabase
from aggregator import (
    IndividualTestAggregator,
    build_tid_lookup,
    extract_full_metadata,
    classify_by_activity,
)
from templates import render_assay_with_all_compounds


def get_cids_for_sids_batched(
    db: CidSidDatabase, sids: list[int], batch_size: int = 500
) -> dict[int, Optional[int]]:
    """Query database in batches to get CID for each SID."""
    result = {}
    total = len(sids)
    for i in range(0, total, batch_size):
        batch = sids[i : i + batch_size]
        batch_result = db.get_cids_for_sids(batch)  # Single query for whole batch
        result.update(batch_result)
        # Progress for large lookups
        if total > 5000 and (i + batch_size) % 5000 == 0:
            print(f"    CID lookup: {min(i + batch_size, total)}/{total}...", file=sys.stderr)
    return result


def group_sids_by_cid(
    sid_to_cid: dict[int, Optional[int]]
) -> dict[Optional[int], list[int]]:
    """Group SIDs by their corresponding CID."""
    cid_to_sids: dict[Optional[int], list[int]] = {}
    for sid, cid in sid_to_cid.items():
        if cid not in cid_to_sids:
            cid_to_sids[cid] = []
        cid_to_sids[cid].append(sid)
    return cid_to_sids


def process_single_assay(file_path: Path, output_file, db: CidSidDatabase) -> tuple[bool, Optional[int]]:
    """
    Process a single assay JSON file and append result to output file.

    Args:
        file_path: Path to the assay JSON file
        output_file: Open file handle to append JSONL line
        db: Open database connection

    Returns:
        Tuple of (success: bool, aid: int or None)
    """
    try:
        # Load assay data
        with open(file_path, "r", encoding="utf-8") as f:
            assay_data = json.load(f)

        # Initialize aggregator and get metadata
        aggregator = IndividualTestAggregator(assay_data)
        tid_lookup = build_tid_lookup(assay_data)
        metadata = extract_full_metadata(assay_data)
        aid = metadata.get("aid", "unknown")

        # Get all unique SIDs
        all_sids = list(aggregator.get_all_sids())

        if not all_sids:
            print(f"  SKIP: No SIDs found in {file_path.name}", file=sys.stderr)
            return True, aid  # Not a failure, just empty

        # Lookup CIDs
        sid_to_cid = get_cids_for_sids_batched(db, all_sids)
        cid_to_sids = group_sids_by_cid(sid_to_cid)

        # Filter out unmapped SIDs
        mapped_cids = {cid: sids for cid, sids in cid_to_sids.items() if cid is not None}

        if not mapped_cids:
            print(f"  SKIP: No CIDs found for {file_path.name}", file=sys.stderr)
            return True, aid  # Not a failure, just no mappings

        # Build compound results
        cid_results = []
        for cid, sids in mapped_cids.items():
            aggregated = aggregator.aggregate_for_sids(sids)
            cid_results.append((cid, sids, aggregated))

        # Classify by activity
        active_compounds, inactive_compounds = classify_by_activity(cid_results)

        # Render full assay text
        text = render_assay_with_all_compounds(
            metadata=metadata,
            tid_lookup=tid_lookup,
            cid_results=cid_results,
            active_compounds=active_compounds,
            inactive_compounds=inactive_compounds,
        )

        # Append to output file
        record = {"aid": aid, "text": text}
        output_file.write(json.dumps(record, ensure_ascii=False) + "\n")
        output_file.flush()  # Ensure line is written immediately

        print(
            f"  OK: AID {aid} - {len(cid_results)} compounds "
            f"({len(active_compounds)} active, {len(inactive_compounds)} inactive)",
            file=sys.stderr,
        )
        return True, aid

    except Exception as e:
        print(f"  ERROR: {file_path.name} - {e}", file=sys.stderr)
        return False, None


def main():
    parser = argparse.ArgumentParser(
        description="Extract bioassay data to natural language JSONL files"
    )
    parser.add_argument(
        "-i",
        "--input-dir",
        required=True,
        help="Directory containing assay JSON files",
    )
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        help="Output JSONL file (one line per assay)",
    )
    parser.add_argument(
        "--db",
        required=True,
        help="Path to CID-SID SQLite database",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip input files if output already exists (enables resume)",
    )

    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_path = Path(args.output)
    db_path = args.db

    # Validate input directory
    if not input_dir.exists():
        print(f"ERROR: Input directory not found: {input_dir}", file=sys.stderr)
        sys.exit(1)

    if not input_dir.is_dir():
        print(f"ERROR: Input path is not a directory: {input_dir}", file=sys.stderr)
        sys.exit(1)

    # Validate database
    if not Path(db_path).exists():
        print(f"ERROR: Database not found: {db_path}", file=sys.stderr)
        sys.exit(1)

    # Create output directory if needed
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Find JSON files
    json_files = sorted(input_dir.glob("*.json"))

    if not json_files:
        print(f"ERROR: No JSON files found in {input_dir}", file=sys.stderr)
        sys.exit(1)

    # Build set of already-processed AIDs if --skip-existing and output exists
    processed_aids: set[int] = set()
    if args.skip_existing and output_path.exists():
        with open(output_path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    record = json.loads(line)
                    if "aid" in record:
                        processed_aids.add(record["aid"])
                except json.JSONDecodeError:
                    pass
        if processed_aids:
            print(f"Found {len(processed_aids)} already-processed AIDs in output", file=sys.stderr)

    # Filter files by checking if their stem (assumed to be AID) is already processed
    if args.skip_existing and processed_aids:
        files_to_process = []
        skipped_count = 0
        for json_file in json_files:
            try:
                aid = int(json_file.stem)
                if aid in processed_aids:
                    skipped_count += 1
                    continue
            except ValueError:
                pass  # Non-numeric filename, process it
            files_to_process.append(json_file)
        
        if skipped_count > 0:
            print(f"Skipping {skipped_count} already-processed files", file=sys.stderr)
        json_files = files_to_process
    
    if not json_files:
        print("No files to process (all already done)", file=sys.stderr)
        sys.exit(0)

    print(f"Processing {len(json_files)} files from {input_dir}", file=sys.stderr)
    print(f"Output: {output_path}", file=sys.stderr)
    print(f"Database: {db_path}", file=sys.stderr)
    print("", file=sys.stderr)

    # Process all files
    success_count = 0
    failure_count = 0

    # Open output in append mode to support resume
    with CidSidDatabase(db_path) as db:
        with open(output_path, "a", encoding="utf-8") as out:
            for json_file in json_files:
                print(f"Processing {json_file.name}...", file=sys.stderr)

                success, aid = process_single_assay(json_file, out, db)
                if success:
                    success_count += 1
                else:
                    failure_count += 1

    # Summary
    print("", file=sys.stderr)
    print(f"Complete: {success_count} succeeded, {failure_count} failed", file=sys.stderr)

    # Exit with error if any failures
    sys.exit(1 if failure_count > 0 else 0)


if __name__ == "__main__":
    main()
