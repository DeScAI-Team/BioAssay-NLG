"""
Assay type detection and TID role classification.

This module identifies assay families from JSON metadata and maps TIDs to their
semantic roles (primary result, alternate unit, metadata, condition, descriptive).
"""

from enum import Enum
from dataclasses import dataclass
from typing import Optional


class AssayType(Enum):
    """Known assay type families."""
    NCI_CELL_LINE = "nci_cell_line"
    NCI_IN_VIVO = "nci_in_vivo"
    SGC_BINDING = "sgc_binding"
    GENERIC = "generic"


class TIDRole(Enum):
    """Semantic roles for TID fields."""
    PRIMARY = "primary"          # Main result metric (always include)
    ALTERNATE_UNIT = "alt_unit"  # Same metric, different unit (skip)
    METADATA = "metadata"        # Quality indicators (n, stddev)
    CONDITION = "condition"      # Experimental parameters
    DESCRIPTIVE = "descriptive"  # Supplementary text info
    UNKNOWN = "unknown"          # Fallback for unrecognized TIDs


@dataclass
class TIDMapping:
    """Mapping of TID name to its role and optional canonical name."""
    role: TIDRole
    canonical_name: Optional[str] = None  # Human-readable name for output
    unit: Optional[str] = None            # Unit string for output


# TID mappings for NCI Cell Line assays
NCI_CELL_LINE_TIDS = {
    # Primary results (Molar units preferred)
    "LogGI50_M": TIDMapping(TIDRole.PRIMARY, "LogGI50", "M"),
    "LogTGI_M": TIDMapping(TIDRole.PRIMARY, "LogTGI", "M"),
    "LogLC50_M": TIDMapping(TIDRole.PRIMARY, "LogLC50", "M"),
    
    # Alternate units (skip these)
    "LogGI50_u": TIDMapping(TIDRole.ALTERNATE_UNIT),
    "LogGI50_V": TIDMapping(TIDRole.ALTERNATE_UNIT),
    "LogTGI_u": TIDMapping(TIDRole.ALTERNATE_UNIT),
    "LogTGI_V": TIDMapping(TIDRole.ALTERNATE_UNIT),
    "LogLC50_u": TIDMapping(TIDRole.ALTERNATE_UNIT),
    "LogLC50_V": TIDMapping(TIDRole.ALTERNATE_UNIT),
    
    # Metadata (quality indicators)
    "IndnGI50": TIDMapping(TIDRole.METADATA, "n_tests_GI50", None),
    "StddevGI50": TIDMapping(TIDRole.METADATA, "stddev_GI50", None),
    "IndnTGI": TIDMapping(TIDRole.METADATA, "n_tests_TGI", None),
    "StddevTGI": TIDMapping(TIDRole.METADATA, "stddev_TGI", None),
    "IndnLC50": TIDMapping(TIDRole.METADATA, "n_tests_LC50", None),
    "StddevLC50": TIDMapping(TIDRole.METADATA, "stddev_LC50", None),
}

# TID mappings for NCI In Vivo assays
NCI_IN_VIVO_TIDS = {
    # Primary result
    "tcprcnt": TIDMapping(TIDRole.PRIMARY, "T/C_ratio", "%"),
    
    # Experimental conditions
    "schedule": TIDMapping(TIDRole.CONDITION, "dosing_schedule", None),
    "endpoint": TIDMapping(TIDRole.CONDITION, "endpoint_measured", None),
    "vehicle": TIDMapping(TIDRole.CONDITION, "vehicle", None),
    "dose": TIDMapping(TIDRole.CONDITION, "dose", None),
    
    # Descriptive
    "toxicity": TIDMapping(TIDRole.DESCRIPTIVE, "toxicity_observation", None),
}

# TID mappings for SGC Binding assays (DSF)
# These have repeating patterns for expt1-4
SGC_BINDING_TIDS = {}
for i in range(1, 5):
    prefix = f"expt{i}_"
    SGC_BINDING_TIDS.update({
        f"{prefix}Tm_Shift": TIDMapping(
            TIDRole.PRIMARY if i == 1 else TIDRole.ALTERNATE_UNIT,
            "Tm_shift" if i == 1 else None,
            "°C"
        ),
        f"{prefix}Compound_Concentration": TIDMapping(
            TIDRole.CONDITION if i == 1 else TIDRole.ALTERNATE_UNIT,
            "compound_concentration" if i == 1 else None,
            "µM"
        ),
        f"{prefix}Protein_Concentration": TIDMapping(
            TIDRole.CONDITION if i == 1 else TIDRole.ALTERNATE_UNIT,
            "protein_concentration" if i == 1 else None,
            "µM"
        ),
        f"{prefix}Buffer_pH_Salt": TIDMapping(
            TIDRole.CONDITION if i == 1 else TIDRole.ALTERNATE_UNIT,
            "buffer_conditions" if i == 1 else None,
            None
        ),
        f"{prefix}Method": TIDMapping(
            TIDRole.DESCRIPTIVE if i == 1 else TIDRole.ALTERNATE_UNIT,
            "method" if i == 1 else None,
            None
        ),
    })


# Master mapping of assay types to their TID definitions
ASSAY_TID_MAPPINGS = {
    AssayType.NCI_CELL_LINE: NCI_CELL_LINE_TIDS,
    AssayType.NCI_IN_VIVO: NCI_IN_VIVO_TIDS,
    AssayType.SGC_BINDING: SGC_BINDING_TIDS,
}


def detect_assay_type(assay_data: dict) -> AssayType:
    """
    Detect the assay type from JSON metadata.
    
    Args:
        assay_data: The full PC_AssaySubmit JSON structure
        
    Returns:
        AssayType enum indicating the detected family
    """
    try:
        descr = assay_data["PC_AssaySubmit"]["assay"]["descr"]
        db_name = descr.get("aid_source", {}).get("db", {}).get("name", "")
        assay_name = descr.get("name", "").lower()
        description = " ".join(descr.get("description", [])).lower()
        
        # Check for NCI assays
        if db_name == "DTP/NCI":
            if "cell line" in assay_name and "growth inhibition" in assay_name:
                return AssayType.NCI_CELL_LINE
            if "in vivo" in assay_name:
                return AssayType.NCI_IN_VIVO
        
        # Check for SGC binding assays
        if db_name == "SGCOxCompounds":
            if "dsf" in description or "differential scanning fluorimetry" in description:
                return AssayType.SGC_BINDING
        
        # Fallback to generic
        return AssayType.GENERIC
        
    except (KeyError, TypeError):
        return AssayType.GENERIC


def get_tid_mapping(assay_type: AssayType, tid_name: str) -> TIDMapping:
    """
    Get the TID mapping for a specific TID name within an assay type.
    
    Args:
        assay_type: The detected assay type
        tid_name: The name of the TID field
        
    Returns:
        TIDMapping with role and metadata, or UNKNOWN role if not found
    """
    if assay_type in ASSAY_TID_MAPPINGS:
        mappings = ASSAY_TID_MAPPINGS[assay_type]
        if tid_name in mappings:
            return mappings[tid_name]
    
    return TIDMapping(TIDRole.UNKNOWN, tid_name, None)


def build_tid_lookup(assay_data: dict) -> dict:
    """
    Build a lookup table from TID number to TID definition from the assay.
    
    Args:
        assay_data: The full PC_AssaySubmit JSON structure
        
    Returns:
        Dict mapping tid (int) to {name, description, type, unit, sunit}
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


def extract_assay_metadata(assay_data: dict) -> dict:
    """
    Extract key metadata from the assay for template rendering.
    
    Args:
        assay_data: The full PC_AssaySubmit JSON structure
        
    Returns:
        Dict with aid, name, description, cell_line, tumor_model, target, etc.
    """
    metadata = {
        "aid": None,
        "version": None,
        "name": "",
        "description": "",
        "comment": "",
        "cell_line": None,
        "cancer_type": None,
        "tumor_model": None,
        "mouse_strain": None,
        "target_protein": None,
        "organism": None,
        "activity_threshold": None,
        "pmids": [],
    }
    
    try:
        descr = assay_data["PC_AssaySubmit"]["assay"]["descr"]
        
        # Basic info
        metadata["aid"] = descr.get("aid", {}).get("id")
        metadata["version"] = descr.get("aid", {}).get("version")
        metadata["name"] = descr.get("name", "")
        metadata["description"] = " ".join(descr.get("description", []))
        metadata["comment"] = " ".join(descr.get("comment", []))
        
        # Extract cell line info from NCI cell line assays
        name = metadata["name"]
        if "cell line" in name.lower():
            # Pattern: "Data for the XXX YYY cell line"
            # e.g., "Data for the M19-MEL Melanoma cell line"
            # e.g., "Data for the NCI-H23 Non-Small Cell Lung cell line"
            import re
            # Match cell line name (alphanumeric with hyphens) followed by cancer type (words, possibly hyphenated)
            match = re.search(r"Data for the ([A-Za-z0-9\-/]+)\s+(.+?)\s+(?:tumor\s+)?cell line", name, re.IGNORECASE)
            if match:
                metadata["cell_line"] = match.group(1)
                metadata["cancer_type"] = match.group(2).strip()
        
        # Extract tumor model info from NCI in vivo assays
        if "in vivo" in name.lower():
            import re
            # Pattern: "tumor model XXX in YYY mice"
            match = re.search(r"tumor model\s+(.+?)\s+in\s+([A-Za-z0-9/\(\)\s]+)\s+mice", name, re.IGNORECASE)
            if match:
                metadata["tumor_model"] = match.group(1).strip()
                metadata["mouse_strain"] = match.group(2).strip()
        
        # Extract target info from SGC assays
        targets = descr.get("target", [])
        if targets:
            target = targets[0]
            metadata["target_protein"] = target.get("name", "")
            org = target.get("organism", {}).get("org", {})
            metadata["organism"] = org.get("common") or org.get("taxname", "")
        
        # Extract activity threshold from comments
        comment = metadata["comment"].lower()
        if "loggi50" in comment and "less than" in comment:
            import re
            match = re.search(r"loggi50.*less than\s*([\-\d\.]+)", comment)
            if match:
                metadata["activity_threshold"] = f"LogGI50 < {match.group(1)} M"
        elif "t/c" in comment and ">=" in comment:
            import re
            match = re.search(r"t/c.*>=\s*(\d+)%", comment)
            if match:
                metadata["activity_threshold"] = f"T/C >= {match.group(1)}%"
        elif "shift" in comment and "3 degrees" in comment:
            metadata["activity_threshold"] = "Tm shift > 3°C"
        
        # Extract PMIDs
        xrefs = descr.get("xref", [])
        for xref in xrefs:
            pmid = xref.get("xref", {}).get("pmid")
            if pmid:
                metadata["pmids"].append(pmid)
                
    except (KeyError, TypeError):
        pass
    
    return metadata

