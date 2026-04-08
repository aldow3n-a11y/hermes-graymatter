#!/usr/bin/env python3
"""
Hermes Session Indexer — Converts Hermes JSONL sessions to FTS5 index

Indexes Hermes session transcripts (JSONL format) into graymatter FTS5 SQLite index.
Handles the Hermes-specific JSONL format with tool calls, reasoning, and timestamps.

Usage:
  python3 hermes-session-indexer.py              # Incremental index
  python3 hermes-session-indexer.py --full       # Force full reindex
  python3 hermes-session-indexer.py --verbose    # Show each file
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ── Paths ──────────────────────────────────────────────────────────────────────
HERMES_DIR   = Path("/HOME/.hermes")
WORKSPACE    = Path("/HOME/workspace")
SESSIONS_DIR = HERMES_DIR / "sessions"
DB_PATH      = HERMES_DIR / "context" / "stats.db"

# ── DB helpers ─────────────────────────────────────────────────────────────────
def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    
    # FTS5 index with Hermes-specific columns
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS fts_index USING fts5(
            skill, command, content, timestamp, tier, filepath
        )
    """)
    
    # Tracking table for incremental indexing
    conn.execute("""
        CREATE TABLE IF NOT EXISTS indexed_files (
            filepath    TEXT PRIMARY KEY,
            mtime       REAL NOT NULL,
            indexed_at  TEXT NOT NULL,
            entry_count INTEGER DEFAULT 0,
            tier_t1     INTEGER DEFAULT 0,
            tier_t2     INTEGER DEFAULT 0,
            tier_t3     INTEGER DEFAULT 0,
            tier_t4     INTEGER DEFAULT 0
        )
    """)
    
    conn.commit()
    return conn


def classify_tier(content: str) -> str:
    """Classify content into tiers based on keywords."""
    content_lower = content.lower()
    
    TIER1_KEYWORDS = ['decision', 'decided', 'lesson learned', 'key insight', 'critical',
                      'must remember', 'important', 'rule', 'principle', 'policy',
                      'security', 'boundary', 'never', 'always', 'memory:', '§']
    TIER2_KEYWORDS = ['project', 'active', 'priority', 'contact', 'goal', 'objective',
                      'milestone', 'deliverable', 'commitment', 'agreement']
    TIER3_KEYWORDS = ['session', 'task', 'how to', 'guide', 'tutorial', 'workflow',
                      'process', 'procedure', 'method', 'approach', 'strategy']
    
    t1_score = sum(1 for kw in TIER1_KEYWORDS if kw in content_lower)
    t2_score = sum(1 for kw in TIER2_KEYWORDS if kw in content_lower)
    t3_score = sum(1 for kw in TIER3_KEYWORDS if kw in content_lower)
    
    if t1_score >= 2:
        return 'T1'
    if t2_score >= 2:
        return 'T2'
    if t3_score >= 1:
        return 'T3'
    return 'T4'


def extract_session_content(jsonl_path):
    """
    Extract searchable content from Hermes JSONL session file.
    Returns list of (content, timestamp, label) tuples.
    """
    entries = []
    
    # Extract timestamp from filename (YYYYMMDD_HHMMSS_hash.jsonl)
    fname = jsonl_path.stem
    date_match = re.match(r'(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})', fname)
    if date_match:
        file_ts = f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}T{date_match.group(4)}:{date_match.group(5)}:{date_match.group(6)}Z"
    else:
        file_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    
    try:
        with open(jsonl_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
    except Exception as e:
        print(f"  ⚠️  Could not read {jsonl_path.name}: {e}")
        return entries
    
    current_content = []
    current_role = None
    
    for line in lines:
        line = line.strip()
        if not line:
            continue
        
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        
        role = msg.get('role', 'unknown')
        content = msg.get('content', '')
        tool_calls = msg.get('tool_calls', [])
        reasoning = msg.get('reasoning', '')
        
        # Skip tool output lines (too verbose, low value)
        if role == 'tool':
            # Extract key info from tool outputs
            if 'memory' in content.lower() or 'decision' in content.lower() or '§' in content:
                entries.append((content[:2000], file_ts, f"tool:{jsonl_path.stem}"))
            continue
        
        # Build content blocks by role transitions
        if role != current_role and current_content:
            # Save previous block
            full_content = '\n'.join(current_content)
            if len(full_content) > 50:
                entries.append((full_content[:4000], file_ts, f"{current_role}:{jsonl_path.stem}"))
            current_content = []
        
        current_role = role
        
        # Add content
        if content:
            current_content.append(content)
        if reasoning:
            current_content.append(f"[reasoning] {reasoning}")
        
        # Index tool calls separately
        if tool_calls:
            for tc in tool_calls:
                func = tc.get('function', {})
                tool_name = func.get('name', '')
                args = func.get('arguments', '')
                if tool_name and len(tool_name) > 2:
                    tool_entry = f"Tool call: {tool_name}({args})"
                    entries.append((tool_entry, file_ts, f"tool_call:{tool_name}"))
    
    # Don't forget the last block
    if current_content:
        full_content = '\n'.join(current_content)
        if len(full_content) > 50:
            entries.append((full_content[:4000], file_ts, f"{current_role}:{jsonl_path.stem}"))
    
    return entries


def index_session(conn, filepath, force=False):
    """Index a single session file into FTS5."""
    filepath_str = str(filepath)
    current_mtime = os.path.getmtime(filepath_str)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    
    # Check if already indexed
    if not force:
        row = conn.execute(
            "SELECT mtime, entry_count FROM indexed_files WHERE filepath = ?",
            (filepath_str,)
        ).fetchone()
        
        if row and abs(row[0] - current_mtime) < 0.01:
            return None  # Skip unchanged
    
    # Extract timestamp from filename (YYYYMMDD_HHMMSS_hash.jsonl)
    fname = filepath.stem
    date_match = re.match(r'(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})', fname)
    if date_match:
        ts = f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}T{date_match.group(4)}:{date_match.group(5)}:{date_match.group(6)}Z"
    else:
        ts = now_iso
    
    # Delete old entries for this file
    conn.execute("DELETE FROM fts_index WHERE filepath = ?", (filepath_str,))
    
    # Extract and index content
    entries = extract_session_content(filepath)
    
    tier_counts = {'T1': 0, 'T2': 0, 'T3': 0, 'T4': 0}
    count = 0
    
    for content, entry_ts, label in entries:
        tier = classify_tier(content)
        conn.execute(
            "INSERT INTO fts_index (skill, command, content, timestamp, tier, filepath) VALUES (?, ?, ?, ?, ?, ?)",
            ("hermes_session", label, content, entry_ts or ts, tier, filepath_str)
        )
        count += 1
        tier_counts[tier] += 1
    
    # Update tracking
    conn.execute("""
        INSERT OR REPLACE INTO indexed_files (filepath, mtime, indexed_at, entry_count, tier_t1, tier_t2, tier_t3, tier_t4)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (filepath_str, current_mtime, now_iso, count, tier_counts['T1'], tier_counts['T2'], tier_counts['T3'], tier_counts['T4']))
    
    conn.commit()
    return count, tier_counts


def run_indexer(force=False, verbose=False):
    print(f"--- Hermes Session Indexer Start: {datetime.now().isoformat()} ---")
    
    if not SESSIONS_DIR.exists():
        print(f"❌ Sessions directory not found: {SESSIONS_DIR}")
        return
    
    conn = get_db()
    session_files = sorted(SESSIONS_DIR.glob("*.jsonl"))
    print(f"📁 Found {len(session_files)} session files to check")
    
    new_count = 0
    updated_count = 0
    skipped_count = 0
    total_entries = 0
    total_tiers = {'T1': 0, 'T2': 0, 'T3': 0, 'T4': 0}
    
    for filepath in session_files:
        result = index_session(conn, filepath, force=force)
        
        if result is None:
            skipped_count += 1
            if verbose:
                print(f"  ⏭️  SKIPPED {filepath.name} (unchanged)")
            continue
        
        entries, tier_counts = result
        total_entries += entries
        
        for tier, count in tier_counts.items():
            total_tiers[tier] += count
        
        is_new = entries > 0 and skipped_count == 0
        if is_new:
            new_count += 1
            print(f"  ✅ NEW     {filepath.name} → {entries} entries (T1:{tier_counts['T1']} T2:{tier_counts['T2']} T3:{tier_counts['T3']} T4:{tier_counts['T4']})")
        else:
            updated_count += 1
            print(f"  🔄 UPDATED {filepath.name} → {entries} entries")
    
    conn.close()
    
    print(f"\n📊 Summary:")
    print(f"  New files:     {new_count}")
    print(f"  Updated files: {updated_count}")
    print(f"  Skipped:       {skipped_count} (unchanged)")
    print(f"  Total entries: {total_entries}")
    print(f"  Tier breakdown:")
    print(f"    T1 (Critical): {total_tiers['T1']}")
    print(f"    T2 (Projects): {total_tiers['T2']}")
    print(f"    T3 (Sessions): {total_tiers['T3']}")
    print(f"    T4 (Logs):     {total_tiers['T4']}")
    print(f"✅ Hermes session indexing complete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Index Hermes sessions into FTS5")
    parser.add_argument("--full", action="store_true", help="Force full reindex")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")
    args = parser.parse_args()
    
    run_indexer(force=args.full, verbose=args.verbose)
