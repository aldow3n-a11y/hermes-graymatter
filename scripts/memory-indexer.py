#!/usr/bin/env python3
"""
Memory Indexer v2.0 — Tiered
Incrementally indexes memory/*.md files into the graymatter FTS5 SQLite index.
Runs as Step 3 of unified-memory-sync.py after reflection + MEMORY.md update.

Features:
- Incremental: only indexes new or modified files (tracks mtime)
- Deduplication: deletes old entries before re-indexing changed files
- Tiered: classifies content by importance (T1-T4) for search routing
- Depth: timestamp column enables depth-aware search via ctx_search.py
- Source type: marks entries as 'memory' (vs 'skill' from ctx_run.py)

Tier Classification:
- Tier 1: Decisions, lessons learned, critical context
- Tier 2: Active projects, key contacts, priorities
- Tier 3: Session logs, task summaries, how-to notes
- Tier 4: Raw logs, transient updates, minor details
"""

import os
import re
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

# --- Paths ---
WORKSPACE    = Path("/HOME/.hermes/workspace")
MEMORY_DIR   = HERMES_DIR / "memories"
OPENCLAW_DIR = Path("/HOME/.hermes")
DB_PATH      = HERMES_DIR / "context" / "stats.db"

# --- Tier Keywords ---
TIER1_KEYWORDS = [
    'decision', 'decided', 'lesson learned', 'key insight', 'critical',
    'must remember', 'important', 'rule', 'principle', 'policy',
    'security', 'boundary', 'never', 'always'
]

TIER2_KEYWORDS = [
    'project', 'active', 'priority', 'contact', 'goal', 'objective',
    'milestone', 'deliverable', 'commitment', 'agreement', 'contract'
]

TIER3_KEYWORDS = [
    'session', 'task', 'how to', 'guide', 'tutorial', 'workflow',
    'process', 'procedure', 'method', 'approach', 'strategy'
]

# Tier 4 is default (everything else)


def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)

    # Main FTS5 index with tier column
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS fts_index USING fts5(
            skill, command, content, timestamp, tier
        )
    """)

    # Tracking table with tier columns (add columns if missing for migration)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS indexed_files (
            filepath    TEXT PRIMARY KEY,
            mtime       REAL NOT NULL,
            indexed_at  TEXT NOT NULL,
            entry_count INTEGER DEFAULT 0
        )
    """)
    
    # Migration: check for old tier column and recreate if needed
    schema = conn.execute("PRAGMA table_info(indexed_files)").fetchall()
    col_names = [col[1] for col in schema]
    
    if 'tier' in col_names and 'tier_t1' not in col_names:
        # Old schema with single tier column - recreate
        print("  🔄 Migrating indexed_files schema...")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS indexed_files_new (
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
        conn.execute("INSERT OR IGNORE INTO indexed_files_new SELECT filepath, mtime, indexed_at, entry_count, 0, 0, 0, 0 FROM indexed_files")
        conn.execute("DROP TABLE indexed_files")
        conn.execute("ALTER TABLE indexed_files_new RENAME TO indexed_files")
        conn.commit()
        print("  ✅ Schema migration complete")
    else:
        # Add tier columns if missing
        for tier_col in ['tier_t1', 'tier_t2', 'tier_t3', 'tier_t4']:
            if tier_col not in col_names:
                try:
                    conn.execute(f"ALTER TABLE indexed_files ADD COLUMN {tier_col} INTEGER DEFAULT 0")
                except sqlite3.OperationalError:
                    pass

    # Runs stats table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp    TEXT NOT NULL,
            skill        TEXT NOT NULL,
            command      TEXT NOT NULL,
            intent       TEXT,
            raw_bytes    INTEGER,
            summary_bytes INTEGER,
            savings_pct  REAL
        )
    """)

    conn.commit()
    return conn


def get_file_mtime(filepath):
    return os.path.getmtime(filepath)


def classify_tier(content: str, label: str) -> str:
    """
    Classify content into tiers based on keywords and section type.
    Returns 'T1', 'T2', 'T3', or 'T4'.
    """
    content_lower = content.lower()
    label_lower = label.lower()

    # Check for explicit tier markers in label
    if 'decision' in label_lower or 'lesson' in label_lower:
        return 'T1'
    if 'project' in label_lower or 'priority' in label_lower:
        return 'T2'
    if 'session' in label_lower or 'log' in label_lower:
        return 'T3'

    # Keyword scoring
    t1_score = sum(1 for kw in TIER1_KEYWORDS if kw in content_lower)
    t2_score = sum(1 for kw in TIER2_KEYWORDS if kw in content_lower)
    t3_score = sum(1 for kw in TIER3_KEYWORDS if kw in content_lower)

    # Tier 1: High-impact decisions/lessons
    if t1_score >= 2 or any(kw in label_lower for kw in ['decision', 'lesson']):
        return 'T1'

    # Tier 2: Projects, priorities, contacts
    if t2_score >= 2 or any(kw in label_lower for kw in ['project', 'priority', 'contact']):
        return 'T2'

    # Tier 3: Sessions, tasks, guides
    if t3_score >= 1 or any(kw in label_lower for kw in ['session', 'task', 'guide']):
        return 'T3'

    # Tier 4: Default (raw logs, minor updates)
    return 'T4'


def split_into_sections(content, filepath):
    """
    Split a memory file into indexable chunks.
    Each ## section becomes a separate FTS5 entry with tier classification.
    Falls back to chunking by paragraph if no sections found.
    """
    entries = []
    filename = Path(filepath).name

    # Try splitting by ## headers
    sections = re.split(r'\n(?=## )', content)
    for section in sections:
        section = section.strip()
        if len(section) < 30:  # skip tiny stubs
            continue
        # Use first line as the "command" label
        lines = section.split('\n')
        label = lines[0].lstrip('#').strip() or filename
        tier = classify_tier(section, label)
        entries.append((label, section, tier))

    # Fallback: chunk by paragraph if no headers
    if not entries:
        paragraphs = [p.strip() for p in content.split('\n\n') if len(p.strip()) > 50]
        for i, para in enumerate(paragraphs):
            tier = classify_tier(para, f"chunk_{i+1}")
            entries.append((f"chunk_{i+1}", para, tier))

    return entries


def index_file(conn, filepath):
    """Index a single memory file into FTS5. Returns number of entries added."""
    filepath = str(filepath)
    mtime = get_file_mtime(filepath)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Derive timestamp from filename (YYYY-MM-DD or YYYY-MM-DD-HHMM)
    fname = Path(filepath).stem  # e.g. 2026-03-04 or 2026-03-04-1200
    date_match = re.match(r'(\d{4}-\d{2}-\d{2})(?:-(\d{2})(\d{2}))?', fname)
    if date_match:
        date_str = date_match.group(1)
        hour = date_match.group(2) or "00"
        minute = date_match.group(3) or "00"
        ts = f"{date_str}T{hour}:{minute}:00Z"
    else:
        ts = now_iso

    # Delete old FTS entries for this file
    conn.execute("DELETE FROM fts_index WHERE skill = 'memory' AND command LIKE ?",
                 (f"{Path(filepath).name}%",))

    # Read and split content
    try:
        content = Path(filepath).read_text(errors='ignore')
    except Exception as e:
        print(f"  ⚠️  Could not read {Path(filepath).name}: {e}")
        return 0

    entries = split_into_sections(content, filepath)

    # Insert each section with tier
    count = 0
    tier_counts = {'T1': 0, 'T2': 0, 'T3': 0, 'T4': 0}
    for label, text, tier in entries:
        conn.execute(
            "INSERT INTO fts_index (skill, command, content, timestamp, tier) VALUES (?, ?, ?, ?, ?)",
            ("memory", f"{Path(filepath).name} | {label}", text, ts, tier)
        )
        count += 1
        tier_counts[tier] += 1

    # Update tracking table with tier counts
    conn.execute("""
        INSERT OR REPLACE INTO indexed_files (filepath, mtime, indexed_at, entry_count, tier_t1, tier_t2, tier_t3, tier_t4)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (filepath, mtime, now_iso, count, tier_counts['T1'], tier_counts['T2'], tier_counts['T3'], tier_counts['T4']))

    conn.commit()
    return count, tier_counts


def get_memory_files():
    """Get all .md files in memory/ directory, sorted by date."""
    files = []
    for f in MEMORY_DIR.glob("*.md"):
        # Include date files AND named files (ops-business.md, etc.)
        files.append(f)
    return sorted(files)


def run_indexer():
    print(f"--- Memory Indexer v2.0 (Tiered) Start: {datetime.now().isoformat()} ---")

    if not MEMORY_DIR.exists():
        print(f"❌ Memory directory not found: {MEMORY_DIR}")
        return

    conn = get_db()
    files = get_memory_files()
    print(f"📁 Found {len(files)} memory files to check")

    new_count      = 0
    updated_count  = 0
    skipped_count  = 0
    total_entries  = 0
    total_tiers    = {'T1': 0, 'T2': 0, 'T3': 0, 'T4': 0}

    for filepath in files:
        filepath_str = str(filepath)
        current_mtime = get_file_mtime(filepath_str)

        # Check if already indexed at same mtime
        row = conn.execute(
            "SELECT mtime, entry_count FROM indexed_files WHERE filepath = ?",
            (filepath_str,)
        ).fetchone()

        if row and abs(row[0] - current_mtime) < 0.01:
            skipped_count += 1
            continue

        # New or modified — index it
        is_new = row is None
        result = index_file(conn, filepath_str)
        entries, tier_counts = result
        total_entries += entries

        # Accumulate tier counts
        for tier, count in tier_counts.items():
            total_tiers[tier] += count

        if is_new:
            new_count += 1
            print(f"  ✅ NEW     {filepath.name} → {entries} entries (T1:{tier_counts['T1']} T2:{tier_counts['T2']} T3:{tier_counts['T3']} T4:{tier_counts['T4']})")
        else:
            updated_count += 1
            print(f"  🔄 UPDATED {filepath.name} → {entries} entries (was {row[1]})")

    conn.close()

    print(f"\n📊 Summary:")
    print(f"  New files:     {new_count}")
    print(f"  Updated files: {updated_count}")
    print(f"  Skipped:       {skipped_count} (unchanged)")
    print(f"  Total entries: {total_entries} new/updated")
    print(f"  Tier breakdown:")
    print(f"    T1 (Critical): {total_tiers['T1']}")
    print(f"    T2 (Projects): {total_tiers['T2']}")
    print(f"    T3 (Sessions): {total_tiers['T3']}")
    print(f"    T4 (Logs):     {total_tiers['T4']}")
    print(f"✅ Memory indexing complete")


if __name__ == "__main__":
    run_indexer()
