#!/usr/bin/env python3
"""
PubChem Bioassay Streaming Pipeline

Downloads bioassay zips from NCBI FTP, extracts JSONs, batches them,
sends to extraction API, verifies results, and cleans up.

Features robust resume functionality:
- Tracks completed zips in a state file
- Auto-resumes from last completed zip
- Recovers pending batches from interrupted runs
- Skips already-processed zips
"""

import argparse
import gzip
import json
import os
import re
import shutil
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

import requests
from tqdm import tqdm

# Configuration
FTP_BASE_URL = "https://ftp.ncbi.nlm.nih.gov/pubchem/Bioassay/JSON/"
API_BASE_URL = "http://localhost:8000"
DEFAULT_BATCH_SIZE = 100
DEFAULT_WORKERS = 6
POLL_INTERVAL = 5  # seconds
STATE_FILE = "streamer_state.json"


class BioassayStreamer:
    """Streams PubChem bioassay data through extraction pipeline."""

    def __init__(
        self,
        base_dir: Path,
        api_url: str = API_BASE_URL,
        batch_size: int = DEFAULT_BATCH_SIZE,
        workers: int = DEFAULT_WORKERS,
    ):
        self.base_dir = Path(base_dir)
        self.api_url = api_url
        self.batch_size = batch_size
        self.workers = workers

        # Directory structure
        self.processing_dir = self.base_dir / "in" / "processing"
        self.processing_in = self.processing_dir / "in"
        self.processing_out = self.processing_dir / "out"
        self.stream_dir = self.base_dir / "in" / "stream"
        self.output_dir = self.base_dir / "out"

        # Ensure directories exist
        for d in [self.processing_in, self.processing_out, self.stream_dir, self.output_dir]:
            d.mkdir(parents=True, exist_ok=True)

        # State file for resume functionality
        self.state_file = self.base_dir / STATE_FILE

        # Track batch number
        self.batch_counter = self._get_next_batch_number()

        # Track files for cleanup per batch
        self.batch_source_files: dict[str, list[Path]] = {}
        
        # Track which zip each batch came from
        self.batch_to_zip: dict[str, str] = {}

    def _get_next_batch_number(self) -> int:
        """Find the next available batch number."""
        existing = list(self.stream_dir.glob("batch_*"))
        existing_out = list(self.output_dir.glob("batch_*.jsonl"))
        
        max_num = 0
        for p in existing + existing_out:
            match = re.search(r"batch_(\d+)", p.name)
            if match:
                max_num = max(max_num, int(match.group(1)))
        
        return max_num + 1

    def load_state(self) -> dict:
        """Load progress state from file."""
        if self.state_file.exists():
            try:
                with open(self.state_file, "r") as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return {
            "completed_zips": [],
            "partially_completed_zips": {},  # zip_name -> list of completed AIDs
            "last_completed_zip": None,
            "last_completed_aid": None,
            "total_batches_processed": 0,
            "total_assays_processed": 0,
            "started_at": None,
            "last_updated": None,
        }

    def save_state(self, state: dict):
        """Save progress state to file."""
        state["last_updated"] = datetime.now().isoformat()
        with open(self.state_file, "w") as f:
            json.dump(state, f, indent=2)

    def mark_zip_complete(self, zip_name: str, state: dict, assay_count: int = 0):
        """Mark a zip file as fully processed."""
        if zip_name not in state["completed_zips"]:
            state["completed_zips"].append(zip_name)
        # Remove from partial if it was there
        if zip_name in state.get("partially_completed_zips", {}):
            del state["partially_completed_zips"][zip_name]
        state["last_completed_zip"] = zip_name
        state["total_assays_processed"] = state.get("total_assays_processed", 0) + assay_count
        self.save_state(state)

    def mark_aids_complete(self, aids: list[int], zip_name: str, state: dict):
        """Mark specific AIDs as completed for a zip (partial progress)."""
        if "partially_completed_zips" not in state:
            state["partially_completed_zips"] = {}
        
        if zip_name not in state["partially_completed_zips"]:
            state["partially_completed_zips"][zip_name] = []
        
        state["partially_completed_zips"][zip_name].extend(aids)
        # Keep unique
        state["partially_completed_zips"][zip_name] = list(set(state["partially_completed_zips"][zip_name]))
        
        if aids:
            state["last_completed_aid"] = max(aids)
        
        self.save_state(state)

    def get_completed_aids(self, state: dict) -> set[int]:
        """Get all AIDs that have been successfully processed."""
        completed_aids = set()
        
        # Scan all output JSONL files
        for jsonl_file in self.output_dir.glob("*.jsonl"):
            try:
                with open(jsonl_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                            if "aid" in obj:
                                completed_aids.add(obj["aid"])
                        except json.JSONDecodeError:
                            continue
            except IOError:
                continue
        
        return completed_aids

    def get_aid_from_json(self, json_path: Path) -> Optional[int]:
        """Extract AID from a JSON file without fully parsing it."""
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                # Read first chunk to find AID
                content = f.read(10000)  # First 10KB should contain AID
                
            # Look for "aid" field - PubChem format has it near the start
            # Pattern: "aid": { "id": 123 } or similar
            match = re.search(r'"aid"\s*:\s*\{\s*"id"\s*:\s*(\d+)', content)
            if match:
                return int(match.group(1))
            
            # Alternative: direct "aid": 123
            match = re.search(r'"aid"\s*:\s*(\d+)', content)
            if match:
                return int(match.group(1))
                
        except (IOError, ValueError):
            pass
        
        return None

    def get_zip_aid_range(self, zip_name: str) -> tuple[int, int]:
        """Extract AID range from zip filename like 0000001_0001000.zip -> (1, 1000)."""
        match = re.match(r'(\d+)_(\d+)\.zip', zip_name)
        if match:
            return int(match.group(1)), int(match.group(2))
        return 0, 0

    def is_zip_fully_processed(self, zip_name: str, completed_aids: set[int]) -> bool:
        """Check if all AIDs in a zip's range have been processed."""
        start, end = self.get_zip_aid_range(zip_name)
        if start == 0:
            return False
        
        # Check if we have ANY aid in this range completed
        # If we have a significant portion, we'll still need to process the rest
        range_aids = set(range(start, end + 1))
        completed_in_range = range_aids & completed_aids
        
        # Consider "fully processed" if we have at least 90% of the range
        # (some AIDs in the range may not exist as actual assays)
        coverage = len(completed_in_range) / len(range_aids) if range_aids else 0
        
        return coverage >= 0.90

    def filter_already_processed(self, json_files: list[Path], completed_aids: set[int]) -> list[Path]:
        """Filter out JSON files that have already been processed."""
        if not completed_aids:
            return json_files
        
        filtered = []
        skipped = 0
        
        for json_path in json_files:
            aid = self.get_aid_from_json(json_path)
            if aid is not None and aid in completed_aids:
                # Already processed, delete the file
                try:
                    json_path.unlink()
                except IOError:
                    pass
                skipped += 1
            else:
                filtered.append(json_path)
        
        if skipped > 0:
            print(f"  Skipped {skipped} already-processed assays")
        
        return filtered

    def get_pending_batches(self) -> list[tuple[str, Path]]:
        """Find batch folders that haven't been processed yet."""
        pending = []
        for batch_dir in sorted(self.stream_dir.glob("batch_*")):
            if batch_dir.is_dir():
                batch_name = batch_dir.name
                output_file = self.output_dir / f"{batch_name}.jsonl"
                # Check if output exists and is valid
                if not output_file.exists():
                    pending.append((batch_name, batch_dir))
                else:
                    is_valid, _ = self.verify_output(output_file)
                    if not is_valid:
                        pending.append((batch_name, batch_dir))
        return pending

    def get_pending_jsons_from_processing(self) -> list[Path]:
        """Recover any JSONs left in processing/out from interrupted run."""
        return list(self.processing_out.glob("*.json"))

    def find_resume_point(self, zip_files: list[str], state: dict) -> int:
        """Find the index to resume from based on completed zips."""
        completed = set(state.get("completed_zips", []))
        
        if not completed:
            return 0
        
        # Find the first zip that hasn't been completed
        for i, zip_name in enumerate(zip_files):
            if zip_name not in completed:
                return i
        
        # All zips completed
        return len(zip_files)

    def fetch_zip_list(self) -> list[str]:
        """Fetch list of zip files from FTP server."""
        print("Fetching zip file list from NCBI FTP...")
        
        response = requests.get(FTP_BASE_URL, timeout=60)
        response.raise_for_status()
        
        # Parse HTML directory listing for zip files
        # Pattern matches: href="0000001_0001000.zip" or URL-encoded versions
        pattern = r'href="([^"]+\.zip)"'
        matches = re.findall(pattern, response.text)
        
        # Decode URL-encoded filenames and sort
        zip_files = sorted(set(unquote(m) for m in matches))
        
        print(f"Found {len(zip_files)} zip files")
        return zip_files

    def is_valid_zip(self, zip_path: Path) -> bool:
        """Check if a file is a valid zip archive."""
        if not zip_path.exists():
            return False
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                # Try to read the file list - this validates the zip
                zf.namelist()
            return True
        except (zipfile.BadZipFile, IOError):
            return False

    def download_zip(self, zip_name: str, force: bool = False) -> Path:
        """Download a zip file from FTP server."""
        url = FTP_BASE_URL + zip_name
        dest = self.processing_dir / zip_name
        
        if dest.exists() and not force:
            # Validate existing zip
            if self.is_valid_zip(dest):
                print(f"  Zip already exists: {zip_name}")
                return dest
            else:
                print(f"  Existing zip is corrupted, re-downloading: {zip_name}")
                dest.unlink()
        
        print(f"  Downloading {zip_name}...")
        
        response = requests.get(url, stream=True, timeout=300)
        response.raise_for_status()
        
        total_size = int(response.headers.get("content-length", 0))
        
        with open(dest, "wb") as f:
            with tqdm(total=total_size, unit="B", unit_scale=True, desc=zip_name) as pbar:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
                    pbar.update(len(chunk))
        
        # Validate downloaded zip
        if not self.is_valid_zip(dest):
            print(f"  ✗ Downloaded zip is corrupted: {zip_name}")
            dest.unlink()
            raise ValueError(f"Downloaded zip is corrupted: {zip_name}")
        
        return dest

    def extract_zip(self, zip_path: Path) -> Path:
        """Extract zip file to processing/in directory."""
        print(f"  Extracting {zip_path.name}...")
        
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(self.processing_in)
        
        # The zip contains a folder with the same name (without .zip)
        folder_name = zip_path.stem
        extracted_dir = self.processing_in / folder_name
        
        if not extracted_dir.exists():
            # Sometimes the folder might have a different name, find it
            dirs = [d for d in self.processing_in.iterdir() if d.is_dir()]
            if dirs:
                extracted_dir = dirs[0]
        
        return extracted_dir

    def extract_gzip_files(self, extracted_dir: Path) -> list[Path]:
        """Extract all .json.gz files to processing/out."""
        json_files = []
        gz_files = list(extracted_dir.glob("*.json.gz"))
        
        print(f"  Extracting {len(gz_files)} json.gz files...")
        
        for gz_path in tqdm(gz_files, desc="Gunzipping", leave=False):
            json_name = gz_path.stem  # removes .gz
            json_path = self.processing_out / json_name
            
            with gzip.open(gz_path, "rb") as f_in:
                with open(json_path, "wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
            
            json_files.append(json_path)
        
        return json_files

    def create_batch(self, json_files: list[Path]) -> tuple[str, Path]:
        """Move JSON files to a new batch folder."""
        batch_name = f"batch_{self.batch_counter:04d}"
        batch_dir = self.stream_dir / batch_name
        batch_dir.mkdir(exist_ok=True)
        
        # Track source files for this batch
        self.batch_source_files[batch_name] = []
        
        for json_path in json_files:
            dest = batch_dir / json_path.name
            shutil.move(str(json_path), str(dest))
            self.batch_source_files[batch_name].append(dest)
        
        self.batch_counter += 1
        return batch_name, batch_dir

    def submit_batch_to_api(self, batch_name: str, batch_dir: Path) -> str:
        """Submit a batch to the extraction API."""
        output_file = self.output_dir / f"{batch_name}.jsonl"
        
        payload = {
            "input_dir": str(batch_dir.absolute()),
            "output_file": str(output_file.absolute()),
            "workers": self.workers,
        }
        
        print(f"  Submitting {batch_name} to API...")
        
        response = requests.post(
            f"{self.api_url}/extract",
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        
        result = response.json()
        job_id = result["job_id"]
        print(f"  Job {job_id} started: {result.get('total_files', 0)} files")
        
        return job_id

    def wait_for_job(self, job_id: str) -> dict:
        """Poll API until job completes."""
        while True:
            response = requests.get(f"{self.api_url}/status/{job_id}", timeout=30)
            response.raise_for_status()
            
            status = response.json()
            
            completed = status.get("completed", 0)
            total = status.get("total_files", 0)
            failed = status.get("failed", 0)
            job_status = status.get("status", "unknown")
            
            print(f"    Progress: {completed}/{total} complete, {failed} failed - {job_status}")
            
            if job_status in ("complete", "failed"):
                return status
            
            time.sleep(POLL_INTERVAL)

    def verify_output(self, output_path: Path) -> tuple[bool, str]:
        """Verify JSONL output has correct format."""
        if not output_path.exists():
            return False, f"Output file not found: {output_path}"
        
        if output_path.stat().st_size == 0:
            return False, "Output file is empty"
        
        line_count = 0
        try:
            with open(output_path, "r", encoding="utf-8") as f:
                for line_num, line in enumerate(f, 1):
                    line = line.strip()
                    if not line:
                        continue
                    
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError as e:
                        return False, f"Line {line_num}: Invalid JSON - {e}"
                    
                    if "aid" not in obj:
                        return False, f"Line {line_num}: Missing 'aid' field"
                    
                    if not isinstance(obj["aid"], int):
                        return False, f"Line {line_num}: 'aid' is not an integer"
                    
                    if "text" not in obj:
                        return False, f"Line {line_num}: Missing 'text' field"
                    
                    if not isinstance(obj["text"], str):
                        return False, f"Line {line_num}: 'text' is not a string"
                    
                    line_count += 1
        
        except Exception as e:
            return False, f"Error reading file: {e}"
        
        if line_count == 0:
            return False, "No valid JSONL entries found"
        
        return True, f"Verified {line_count} entries"

    def cleanup_batch(self, batch_name: str, zip_path: Optional[Path] = None, extracted_dir: Optional[Path] = None):
        """Delete source files after successful verification."""
        print(f"  Cleaning up {batch_name}...")
        
        # Delete the batch folder in stream/
        batch_dir = self.stream_dir / batch_name
        if batch_dir.exists():
            shutil.rmtree(batch_dir)
        
        # Delete extracted folder (contains .json.gz files)
        if extracted_dir and extracted_dir.exists():
            shutil.rmtree(extracted_dir)
        
        # Delete the zip file
        if zip_path and zip_path.exists():
            zip_path.unlink()
        
        # Clean up tracking
        if batch_name in self.batch_source_files:
            del self.batch_source_files[batch_name]
        
        if batch_name in self.batch_to_zip:
            del self.batch_to_zip[batch_name]
        
        print(f"  Cleanup complete for {batch_name}")

    def process_zip(
        self,
        zip_name: str,
        pending_jsons: list[Path],
        pending_cleanup: list[tuple[Path, Path]],
        completed_aids: set[int],
    ) -> tuple[list[Path], list[tuple[Path, Path]]]:
        """
        Process a single zip file.
        Returns updated pending_jsons and pending_cleanup lists.
        """
        print(f"\nProcessing {zip_name}...")
        
        # Download
        zip_path = self.download_zip(zip_name)
        
        # Extract zip
        extracted_dir = self.extract_zip(zip_path)
        
        # Extract gzip files
        json_files = self.extract_gzip_files(extracted_dir)
        
        # Filter out already-processed files
        json_files = self.filter_already_processed(json_files, completed_aids)
        
        # Add to pending
        pending_jsons.extend(json_files)
        pending_cleanup.append((zip_path, extracted_dir))
        
        return pending_jsons, pending_cleanup

    def get_aids_from_output(self, output_path: Path) -> list[int]:
        """Extract all AIDs from an output JSONL file."""
        aids = []
        try:
            with open(output_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if "aid" in obj:
                            aids.append(obj["aid"])
                    except json.JSONDecodeError:
                        continue
        except IOError:
            pass
        return aids

    def process_batches(
        self,
        pending_jsons: list[Path],
        pending_cleanup: list[tuple[Path, Path]],
        state: dict,
        completed_aids: set[int],
        current_zip: Optional[str] = None,
        force: bool = False,
    ) -> tuple[list[Path], list[tuple[Path, Path]], set[int]]:
        """
        Create and process batches from pending JSONs.
        If force=True, process remaining JSONs even if < batch_size.
        Returns updated pending_jsons, pending_cleanup, and completed_aids.
        """
        while len(pending_jsons) >= self.batch_size or (force and pending_jsons):
            # Take batch_size JSONs (or all remaining if force)
            batch_jsons = pending_jsons[:self.batch_size]
            pending_jsons = pending_jsons[self.batch_size:]
            
            # Create batch
            batch_name, batch_dir = self.create_batch(batch_jsons)
            if current_zip:
                self.batch_to_zip[batch_name] = current_zip
            print(f"\nCreated {batch_name} with {len(batch_jsons)} files")
            
            # Submit to API
            try:
                job_id = self.submit_batch_to_api(batch_name, batch_dir)
                
                # Wait for completion
                result = self.wait_for_job(job_id)
                
                # Verify output
                output_path = self.output_dir / f"{batch_name}.jsonl"
                is_valid, message = self.verify_output(output_path)
                
                if is_valid:
                    print(f"  ✓ Verification passed: {message}")
                    
                    # Extract AIDs from output for tracking
                    batch_aids = self.get_aids_from_output(output_path)
                    completed_aids.update(batch_aids)
                    
                    # Update state with completed AIDs
                    state["total_batches_processed"] = state.get("total_batches_processed", 0) + 1
                    state["total_assays_processed"] = state.get("total_assays_processed", 0) + len(batch_aids)
                    if batch_aids:
                        state["last_completed_aid"] = max(batch_aids)
                    
                    # Track partial progress for current zip
                    if current_zip:
                        self.mark_aids_complete(batch_aids, current_zip, state)
                    
                    # Only cleanup batch folder, keep zip/extracted until zip is fully done
                    self.cleanup_batch(batch_name)
                    
                    self.save_state(state)
                else:
                    print(f"  ✗ Verification failed: {message}")
                    print("  Keeping source files for debugging")
                    
            except requests.RequestException as e:
                print(f"  ✗ API error: {e}")
                print("  Keeping source files for debugging")
        
        return pending_jsons, pending_cleanup, completed_aids

    def process_pending_batch(self, batch_name: str, batch_dir: Path, state: dict) -> bool:
        """Process a single pending batch (for recovery)."""
        print(f"\nRecovering {batch_name}...")
        
        try:
            job_id = self.submit_batch_to_api(batch_name, batch_dir)
            result = self.wait_for_job(job_id)
            
            output_path = self.output_dir / f"{batch_name}.jsonl"
            is_valid, message = self.verify_output(output_path)
            
            if is_valid:
                print(f"  ✓ Verification passed: {message}")
                state["total_batches_processed"] = state.get("total_batches_processed", 0) + 1
                self.save_state(state)
                
                # Cleanup batch folder
                self.cleanup_batch(batch_name)
                return True
            else:
                print(f"  ✗ Verification failed: {message}")
                return False
                
        except requests.RequestException as e:
            print(f"  ✗ API error: {e}")
            return False

    def cleanup_completed_zip(self, zip_path: Path, extracted_dir: Path):
        """Clean up a fully processed zip and its extracted folder."""
        print(f"  Cleaning up completed zip: {zip_path.name}")
        
        if extracted_dir and extracted_dir.exists():
            shutil.rmtree(extracted_dir)
        
        if zip_path and zip_path.exists():
            zip_path.unlink()

    def run(self, start_zip: int = 1, end_zip: Optional[int] = None, auto_resume: bool = True):
        """Run the streaming pipeline."""
        # Load state
        state = self.load_state()
        
        if state.get("started_at") is None:
            state["started_at"] = datetime.now().isoformat()
            self.save_state(state)
        
        # Fetch zip list
        zip_files = self.fetch_zip_list()
        
        # Apply range filter
        # Zip files are named like 0000001_0001000.zip
        # We use 1-based index for user convenience
        start_idx = start_zip - 1
        end_idx = end_zip if end_zip else len(zip_files)
        
        zip_files = zip_files[start_idx:end_idx]
        
        if not zip_files:
            print("No zip files to process in specified range")
            return
        
        # Load completed AIDs from output files for mid-zip resume
        print("\nScanning output files for completed AIDs...")
        completed_aids = self.get_completed_aids(state)
        print(f"Found {len(completed_aids)} already-processed AIDs")
        
        # Check for resume point
        completed_zips = set(state.get("completed_zips", []))
        partially_completed = state.get("partially_completed_zips", {})
        
        if auto_resume and (completed_zips or completed_aids):
            # Filter out fully completed zips
            original_count = len(zip_files)
            zip_files = [z for z in zip_files if z not in completed_zips]
            skipped = original_count - len(zip_files)
            
            print(f"\n=== RESUMING ===")
            if skipped > 0:
                print(f"Skipping {skipped} fully-completed zips")
            print(f"Last completed zip: {state.get('last_completed_zip', 'None')}")
            print(f"Last completed AID: {state.get('last_completed_aid', 'None')}")
            print(f"Total batches processed so far: {state.get('total_batches_processed', 0)}")
            print(f"Total assays processed so far: {state.get('total_assays_processed', 0)}")
            
            # Show partial progress
            if partially_completed:
                for zip_name, aids in partially_completed.items():
                    if zip_name in [z for z in zip_files]:
                        print(f"  {zip_name}: {len(aids)} AIDs already done, will resume")
        
        # Check for pending batches from interrupted run
        pending_batches = self.get_pending_batches()
        if pending_batches:
            print(f"\n=== RECOVERING {len(pending_batches)} PENDING BATCHES ===")
            for batch_name, batch_dir in pending_batches:
                self.process_pending_batch(batch_name, batch_dir, state)
            # Refresh completed AIDs after recovery
            completed_aids = self.get_completed_aids(state)
        
        # Check for orphaned JSONs in processing/out
        orphaned_jsons = self.get_pending_jsons_from_processing()
        if orphaned_jsons:
            print(f"\n=== FOUND {len(orphaned_jsons)} ORPHANED JSONs ===")
            # Filter out already-processed orphans
            orphaned_jsons = self.filter_already_processed(orphaned_jsons, completed_aids)
            if orphaned_jsons:
                print(f"  {len(orphaned_jsons)} need processing")
        
        if not zip_files and not orphaned_jsons:
            print("\nAll zips in range already processed!")
            print(f"Total batches: {state.get('total_batches_processed', 0)}")
            print(f"Total assays: {state.get('total_assays_processed', 0)}")
            return
        
        # Filter out zips that are fully processed based on AID coverage
        zips_to_process = []
        skipped_full = 0
        for zip_name in zip_files:
            if self.is_zip_fully_processed(zip_name, completed_aids):
                skipped_full += 1
                # Mark as complete in state if not already
                if zip_name not in state.get("completed_zips", []):
                    self.mark_zip_complete(zip_name, state)
            else:
                zips_to_process.append(zip_name)
        
        if skipped_full > 0:
            print(f"Skipping {skipped_full} zips with 90%+ AID coverage")
        
        zip_files = zips_to_process
        
        print(f"\nWill process {len(zip_files)} zip files")
        if zip_files:
            print(f"Range: {zip_files[0]} to {zip_files[-1]}")
        
        # Track pending items (start with orphaned JSONs)
        pending_jsons: list[Path] = orphaned_jsons
        pending_cleanup: list[tuple[Path, Path]] = []
        
        # Use thread pool for parallel downloading
        with ThreadPoolExecutor(max_workers=2) as executor:
            download_future = None
            
            for i, zip_name in enumerate(zip_files):
                # Double-check this zip still needs processing
                if self.is_zip_fully_processed(zip_name, completed_aids):
                    print(f"\nSkipping {zip_name} (already processed)")
                    continue
                
                # Start downloading next zip in background (skip if already processed)
                if i + 1 < len(zip_files):
                    next_zip = zip_files[i + 1]
                    if not self.is_zip_fully_processed(next_zip, completed_aids):
                        download_future = executor.submit(self.download_zip, next_zip)
                    else:
                        download_future = None
                
                # Process current zip
                pending_jsons, pending_cleanup = self.process_zip(
                    zip_name, pending_jsons, pending_cleanup, completed_aids
                )
                
                # Process any complete batches
                pending_jsons, pending_cleanup, completed_aids = self.process_batches(
                    pending_jsons, pending_cleanup, state, completed_aids, current_zip=zip_name
                )
                
                # Check if this zip is now fully processed (no more pending JSONs from it)
                # and clean it up
                if not pending_jsons:
                    for zip_path, extracted_dir in pending_cleanup:
                        if zip_path.name == zip_name:
                            self.mark_zip_complete(zip_name, state)
                            self.cleanup_completed_zip(zip_path, extracted_dir)
                    pending_cleanup = [(z, e) for z, e in pending_cleanup if z.name != zip_name]
                
                # Wait for background download if needed
                if download_future:
                    try:
                        download_future.result()
                    except Exception as e:
                        print(f"Background download error: {e}")
        
        # Process remaining JSONs
        if pending_jsons:
            print(f"\nProcessing final batch with {len(pending_jsons)} remaining files...")
            pending_jsons, pending_cleanup, completed_aids = self.process_batches(
                pending_jsons, pending_cleanup, state, completed_aids, force=True
            )
        
        # Cleanup any remaining pending cleanup items
        for zip_path, extracted_dir in pending_cleanup:
            self.mark_zip_complete(zip_path.name, state)
            self.cleanup_completed_zip(zip_path, extracted_dir)
        
        # Final state update
        state = self.load_state()
        print("\n" + "=" * 50)
        print("Pipeline complete!")
        print(f"Output files in: {self.output_dir}")
        print(f"Total batches processed: {state.get('total_batches_processed', 0)}")
        print(f"Total assays processed: {state.get('total_assays_processed', 0)}")


def main():
    parser = argparse.ArgumentParser(
        description="Stream PubChem bioassay data through extraction pipeline"
    )
    parser.add_argument(
        "--start-zip",
        type=int,
        default=1,
        help="Start from this zip file number (1-based, default: 1)",
    )
    parser.add_argument(
        "--end-zip",
        type=int,
        default=None,
        help="End at this zip file number (inclusive, default: all)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Number of JSONs per batch (default: {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=f"Number of API workers (default: {DEFAULT_WORKERS})",
    )
    parser.add_argument(
        "--api-url",
        type=str,
        default=API_BASE_URL,
        help=f"Extraction API URL (default: {API_BASE_URL})",
    )
    parser.add_argument(
        "--base-dir",
        type=str,
        default=".",
        help="Base directory for in/out folders (default: current directory)",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="Don't auto-resume from previous run (start fresh)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset progress state and start completely fresh",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Show current progress status and exit",
    )
    
    args = parser.parse_args()
    
    streamer = BioassayStreamer(
        base_dir=Path(args.base_dir),
        api_url=args.api_url,
        batch_size=args.batch_size,
        workers=args.workers,
    )
    
    # Handle --status flag
    if args.status:
        state = streamer.load_state()
        print("\n=== STREAMER STATUS ===")
        print(f"State file: {streamer.state_file}")
        print(f"Started at: {state.get('started_at', 'Never')}")
        print(f"Last updated: {state.get('last_updated', 'Never')}")
        print(f"Completed zips: {len(state.get('completed_zips', []))}")
        print(f"Last completed zip: {state.get('last_completed_zip', 'None')}")
        print(f"Last completed AID: {state.get('last_completed_aid', 'None')}")
        print(f"Total batches processed: {state.get('total_batches_processed', 0)}")
        print(f"Total assays processed: {state.get('total_assays_processed', 0)}")
        
        # Show partially completed zips
        partial = state.get("partially_completed_zips", {})
        if partial:
            print(f"\nPartially completed zips: {len(partial)}")
            for zip_name, aids in partial.items():
                print(f"  {zip_name}: {len(aids)} AIDs done")
        
        # Count AIDs from output files
        print("\nScanning output files...")
        completed_aids = streamer.get_completed_aids(state)
        print(f"Total unique AIDs in output: {len(completed_aids)}")
        if completed_aids:
            print(f"AID range: {min(completed_aids)} - {max(completed_aids)}")
        
        # Check for pending work
        pending_batches = streamer.get_pending_batches()
        orphaned_jsons = streamer.get_pending_jsons_from_processing()
        print(f"\nPending batches to recover: {len(pending_batches)}")
        print(f"Orphaned JSONs to recover: {len(orphaned_jsons)}")
        
        sys.exit(0)
    
    # Handle --reset flag
    if args.reset:
        if streamer.state_file.exists():
            streamer.state_file.unlink()
            print("Progress state reset.")
        else:
            print("No state file to reset.")
    
    try:
        streamer.run(
            start_zip=args.start_zip,
            end_zip=args.end_zip,
            auto_resume=not args.no_resume,
        )
    except KeyboardInterrupt:
        print("\n\nInterrupted by user")
        print("Progress saved. Run again to resume.")
        sys.exit(1)
    except Exception as e:
        print(f"\nError: {e}")
        print("Progress saved. Run again to resume.")
        sys.exit(1)


if __name__ == "__main__":
    main()

