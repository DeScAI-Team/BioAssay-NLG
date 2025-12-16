"""
CID-SID Database API for looking up compound/substance mappings.

This module provides an interface to query the CID-SID SQLite database
for bidirectional lookups between PubChem Compound IDs (CID) and Substance IDs (SID).
"""

import sqlite3
from pathlib import Path
from typing import Optional


# Default database path - can be overridden
DEFAULT_DB_PATH = r"D:\DeScAi\bioassay\numbers_output\cid_sid.db"


class CidSidDatabase:
    """
    Interface to the CID-SID mapping database.
    
    Usage:
        db = CidSidDatabase()
        cids = db.get_cids_by_sid(67121)
        sids = db.get_sids_by_cid(12345)
        db.close()
        
    Or with context manager:
        with CidSidDatabase() as db:
            cids = db.get_cids_by_sid(67121)
    """
    
    def __init__(self, db_path: Optional[str | Path] = None):
        """
        Initialize the database connection.
        
        Args:
            db_path: Path to the SQLite database file. 
                     Defaults to DEFAULT_DB_PATH if not provided.
        """
        self.db_path = Path(db_path) if db_path else Path(DEFAULT_DB_PATH)
        self._conn: Optional[sqlite3.Connection] = None
    
    def _get_connection(self) -> sqlite3.Connection:
        """Get or create the database connection."""
        if self._conn is None:
            if not self.db_path.exists():
                raise FileNotFoundError(f"Database not found: {self.db_path}")
            self._conn = sqlite3.connect(str(self.db_path))
        return self._conn
    
    def get_cids_by_sid(self, sid: int) -> list[int]:
        """
        Get all CIDs associated with a given SID.
        
        Args:
            sid: The Substance ID to look up
            
        Returns:
            List of Compound IDs associated with this SID
        """
        conn = self._get_connection()
        cursor = conn.execute(
            "SELECT cid FROM cid_sid WHERE sid = ?",
            (sid,)
        )
        return [row[0] for row in cursor.fetchall()]
    
    def get_sids_by_cid(self, cid: int) -> list[int]:
        """
        Get all SIDs associated with a given CID.
        
        Args:
            cid: The Compound ID to look up
            
        Returns:
            List of Substance IDs associated with this CID
        """
        conn = self._get_connection()
        cursor = conn.execute(
            "SELECT sid FROM cid_sid WHERE cid = ?",
            (cid,)
        )
        return [row[0] for row in cursor.fetchall()]
    
    def get_cid_for_sid(self, sid: int) -> Optional[int]:
        """
        Get the primary CID for a SID (returns first if multiple).
        
        Args:
            sid: The Substance ID to look up
            
        Returns:
            The Compound ID, or None if not found
        """
        cids = self.get_cids_by_sid(sid)
        return cids[0] if cids else None
    
    def get_cids_for_sids(self, sids: list[int]) -> dict[int, Optional[int]]:
        """
        Batch lookup: get CID for each SID in a list.
        
        Args:
            sids: List of Substance IDs to look up
            
        Returns:
            Dict mapping SID -> CID (or None if not found)
        """
        result = {}
        conn = self._get_connection()
        
        # Use a single query with IN clause for efficiency
        if not sids:
            return result
        
        placeholders = ",".join("?" * len(sids))
        cursor = conn.execute(
            f"SELECT sid, cid FROM cid_sid WHERE sid IN ({placeholders})",
            sids
        )
        
        # Build the mapping (take first CID for each SID)
        for sid, cid in cursor.fetchall():
            if sid not in result:
                result[sid] = cid
        
        # Fill in None for SIDs not found
        for sid in sids:
            if sid not in result:
                result[sid] = None
        
        return result
    
    def group_sids_by_cid(self, sids: list[int]) -> dict[Optional[int], list[int]]:
        """
        Group a list of SIDs by their corresponding CID.
        
        Args:
            sids: List of Substance IDs
            
        Returns:
            Dict mapping CID -> list of SIDs (None key for unmapped SIDs)
        """
        sid_to_cid = self.get_cids_for_sids(sids)
        
        cid_to_sids: dict[Optional[int], list[int]] = {}
        for sid, cid in sid_to_cid.items():
            if cid not in cid_to_sids:
                cid_to_sids[cid] = []
            cid_to_sids[cid].append(sid)
        
        return cid_to_sids
    
    def close(self):
        """Close the database connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()
        return False


# Convenience functions for one-off lookups
def get_cid_for_sid(sid: int, db_path: Optional[str] = None) -> Optional[int]:
    """Quick lookup of CID for a single SID."""
    with CidSidDatabase(db_path) as db:
        return db.get_cid_for_sid(sid)


def get_sids_for_cid(cid: int, db_path: Optional[str] = None) -> list[int]:
    """Quick lookup of SIDs for a single CID."""
    with CidSidDatabase(db_path) as db:
        return db.get_sids_by_cid(cid)

