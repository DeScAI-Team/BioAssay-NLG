"""
Comprehensive SID aggregation that preserves individual test data.

This module aggregates results while keeping each individual test's data
intact for detailed natural language narration.
"""

from typing import Optional
from statistics import mean, stdev
from collections import defaultdict


def extract_value(value_obj: dict) -> Optional[float | int | str]:
    """
    Extract the actual value from a PubChem value object.
    
    Value objects can have fval (float), ival (int), or sval (string).
    """
    if not value_obj:
        return None
    
    if "fval" in value_obj:
        return value_obj["fval"]
    if "ival" in value_obj:
        return value_obj["ival"]
    if "sval" in value_obj:
        return value_obj["sval"]
    
    return None


def build_tid_lookup(assay_data: dict) -> dict:
    """
    Build a lookup table from TID number to TID definition from the assay.
    """
    try:
        results = assay_data["PC_AssaySubmit"]["assay"]["descr"].get("results", [])
        lookup = {}
        for r in results:
            tid = r.get("tid")
            if tid is not None:
                lookup[tid] = {
                    "name": r.get("name", f"TID_{tid}"),
                    "description": " ".join(r.get("description", [])),
                    "type": r.get("type"),
                    "unit": r.get("unit"),
                    "sunit": r.get("sunit"),
                }
        return lookup
    except (KeyError, TypeError):
        return {}


def extract_full_metadata(assay_data: dict) -> dict:
    """
    Extract ALL metadata from the assay, preserving everything.
    """
    metadata = {
        "aid": None,
        "version": None,
        "name": "",
        "db_name": "",
        "description": "",
        "description_list": [],
        "comments_list": [],
        "protocol_list": [],
        "pmids": [],
        "activity_threshold": None,
        "activity_threshold_parsed": None,  # {metric, operator, value}
        "target_info": None,
    }
    
    try:
        descr = assay_data["PC_AssaySubmit"]["assay"]["descr"]
        
        # Basic info
        metadata["aid"] = descr.get("aid", {}).get("id")
        metadata["version"] = descr.get("aid", {}).get("version")
        metadata["name"] = descr.get("name", "")
        
        # Database source
        db_info = descr.get("aid_source", {}).get("db", {})
        metadata["db_name"] = db_info.get("name", "Unknown")
        
        # Full description
        description_list = descr.get("description", [])
        metadata["description_list"] = description_list
        metadata["description"] = "\n".join(description_list)
        
        # Full comments
        comments_list = descr.get("comment", [])
        metadata["comments_list"] = comments_list
        
        # Protocol
        protocol_list = descr.get("protocol", [])
        metadata["protocol_list"] = [p for p in protocol_list if p.strip()]
        
        # Extract PMIDs from xref
        xrefs = descr.get("xref", [])
        for xref_item in xrefs:
            xref = xref_item.get("xref", {})
            if "pmid" in xref:
                metadata["pmids"].append(xref["pmid"])
        
        # Extract and parse activity threshold from comments
        full_comment = " ".join(comments_list).lower()
        
        if "loggi50" in full_comment and "less than" in full_comment:
            import re
            match = re.search(r"loggi50.*less than\s*([\-\d\.]+)", full_comment)
            if match:
                threshold_val = float(match.group(1))
                metadata["activity_threshold"] = f"LogGI50 less than {threshold_val} indicates activity"
                metadata["activity_threshold_parsed"] = {
                    "metric": "LogGI50_M",
                    "operator": "<",
                    "value": threshold_val
                }
        elif "t/c" in full_comment and ">=" in full_comment:
            import re
            match = re.search(r"t/c.*>=\s*(\d+)%?", full_comment)
            if match:
                threshold_val = float(match.group(1))
                metadata["activity_threshold"] = f"treated-to-control ratio of {threshold_val}% or greater indicates activity"
                metadata["activity_threshold_parsed"] = {
                    "metric": "tcprcnt",
                    "operator": ">=",
                    "value": threshold_val
                }
        elif "shift" in full_comment and "3 degrees" in full_comment:
            metadata["activity_threshold"] = "melting temperature shift greater than 3 degrees Celsius indicates binding"
            metadata["activity_threshold_parsed"] = {
                "metric": "Tm_Shift",
                "operator": ">",
                "value": 3.0
            }
        
        # Target info for binding assays
        targets = descr.get("target", [])
        if targets:
            target = targets[0]
            metadata["target_info"] = {
                "name": target.get("name", ""),
                "organism": target.get("organism", {}).get("org", {}).get("taxname", ""),
            }
                
    except (KeyError, TypeError):
        pass
    
    return metadata


class IndividualTestAggregator:
    """
    Aggregates results while preserving individual test data for narration.
    """
    
    def __init__(self, assay_data: dict):
        """
        Initialize the aggregator with assay JSON data.
        """
        self.assay_data = assay_data
        self.tid_lookup = build_tid_lookup(assay_data)
        self.metadata = extract_full_metadata(assay_data)
        
        # Parse all data entries preserving individual tests
        self._parsed_tests = self._parse_all_tests()
    
    def _parse_all_tests(self) -> list[dict]:
        """
        Parse all data entries as individual tests.
        
        Each entry in the data array is treated as a separate test,
        even if they share the same SID.
        """
        tests = []
        
        try:
            data_list = self.assay_data["PC_AssaySubmit"].get("data", [])
        except (KeyError, TypeError):
            return tests
        
        for idx, entry in enumerate(data_list):
            sid = entry.get("sid")
            if sid is None:
                continue
            
            test = {
                "index": idx,
                "sid": sid,
                "outcome": entry.get("outcome", 4),  # 4 = unspecified
                "rank": entry.get("rank"),
                "values": {},  # tid_name -> value
                "values_by_tid": {},  # tid_number -> value
            }
            
            # Parse ALL TID values
            for data_item in entry.get("data", []):
                tid = data_item.get("tid")
                if tid is None:
                    continue
                
                value = extract_value(data_item.get("value"))
                if value is not None:
                    tid_def = self.tid_lookup.get(tid, {})
                    tid_name = tid_def.get("name", f"TID_{tid}")
                    test["values"][tid_name] = value
                    test["values_by_tid"][tid] = value
            
            tests.append(test)
        
        return tests
    
    def get_all_sids(self) -> set[int]:
        """Get all unique SIDs in this assay."""
        return {t["sid"] for t in self._parsed_tests}
    
    def get_tests_for_sids(self, sids: list[int]) -> list[dict]:
        """
        Get all individual tests for specific SIDs.
        
        Args:
            sids: List of Substance IDs
            
        Returns:
            List of individual test dicts
        """
        sid_set = set(sids)
        return [t for t in self._parsed_tests if t["sid"] in sid_set]
    
    def get_all_tests(self) -> list[dict]:
        """Get all individual tests."""
        return self._parsed_tests
    
    def aggregate_for_sids(self, sids: list[int]) -> dict:
        """
        Aggregate results for specific SIDs, keeping individual tests.
        
        Args:
            sids: List of Substance IDs
            
        Returns:
            Dict with individual_tests list and summary statistics
        """
        tests = self.get_tests_for_sids(sids)
        
        if not tests:
            return self._empty_aggregation()
        
        return self._build_aggregation(tests, sids)
    
    def aggregate_all(self) -> dict:
        """Aggregate ALL results, keeping individual tests."""
        if not self._parsed_tests:
            return self._empty_aggregation()
        
        all_sids = list(self.get_all_sids())
        return self._build_aggregation(self._parsed_tests, all_sids)
    
    def _build_aggregation(self, tests: list[dict], sids: list[int]) -> dict:
        """
        Build aggregation with individual tests preserved.
        """
        # Collect all values by TID for statistics
        tid_values: dict[str, list] = defaultdict(list)
        
        for test in tests:
            for tid_name, value in test["values"].items():
                tid_values[tid_name].append(value)
        
        # Compute statistics for each TID
        tid_stats = {}
        for tid_name, values in tid_values.items():
            tid_stats[tid_name] = self._compute_stats(values)
        
        # Outcome counts
        n_active = sum(1 for t in tests if t["outcome"] == 2)
        n_inactive = sum(1 for t in tests if t["outcome"] == 1)
        n_total = len(tests)
        
        return {
            "sids": sids,
            "individual_tests": tests,  # Full individual test data
            "tid_stats": tid_stats,
            "outcome": {
                "n_active": n_active,
                "n_inactive": n_inactive,
                "n_total": n_total,
                "n_unique_sids": len(set(t["sid"] for t in tests)),
            },
        }
    
    def _compute_stats(self, values: list) -> dict:
        """Compute statistics for a list of values."""
        numeric = [v for v in values if isinstance(v, (int, float))]
        
        if not numeric:
            return {
                "mean": None,
                "std": None,
                "min": None,
                "max": None,
                "n": len(values),
                "all_values": values,
            }
        
        n = len(numeric)
        mean_val = mean(numeric)
        std_val = stdev(numeric) if n > 1 else 0.0
        min_val = min(numeric)
        max_val = max(numeric)
        
        return {
            "mean": mean_val,
            "std": std_val,
            "min": min_val,
            "max": max_val,
            "n": n,
            "all_values": values,
        }
    
    def _empty_aggregation(self) -> dict:
        """Return an empty aggregation structure."""
        return {
            "sids": [],
            "individual_tests": [],
            "tid_stats": {},
            "outcome": {
                "n_active": 0,
                "n_inactive": 0,
                "n_total": 0,
                "n_unique_sids": 0,
            },
        }


def classify_by_activity(cid_results: list[tuple[int, list[int], dict]]) -> tuple[list, list]:
    """
    Split compounds into active and inactive based on PubChem outcome field.
    
    PubChem outcome codes:
        1 = inactive
        2 = active
        3 = inconclusive
        4 = unspecified
    
    A compound is considered active if ANY of its tests have outcome=2.
    
    Args:
        cid_results: List of (cid, sids, aggregated_data) tuples
        
    Returns:
        Tuple of (active_compounds, inactive_compounds) where each is a list
        of (cid, sids, aggregated_data) tuples
    """
    active = []
    inactive = []
    
    for cid, sids, aggregated in cid_results:
        # Check if any tests were marked active (outcome=2)
        n_active = aggregated.get("outcome", {}).get("n_active", 0)
        
        if n_active > 0:
            active.append((cid, sids, aggregated))
        else:
            inactive.append((cid, sids, aggregated))
    
    return active, inactive
