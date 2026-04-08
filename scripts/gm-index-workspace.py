#!/usr/bin/env python3
"""
gm-index-workspace — Full workspace indexer for graymatter FTS5

Indexes entire workspace with tiered annotations:
- memory/*.md (D0-D4 depth labels)
- AldoObsidianVault/**/*.md (LYT notes)
- projects/**/*.md (task files)
- skills/**/*.md (skill documentation)
- docs/**/*.md (documentation)

Usage:
  python3 gm-index-workspace.py --full          # Full reindex
  python3 gm-index-workspace.py --verbose       # Show each file
  python3 gm-index-workspace.py --dry-run       # Preview what would be indexed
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
OPENCLAW_DIR = Path("/HOME/.hermes")
DB_PATH      = HERMES_DIR / "context" / "stats.db"

# Directories to index
INDEX_PATHS = {
    "memories": HERMES_DIR / "memories",
    "sessions": HERMES_DIR / "sessions",
    "skills": HERMES_DIR / "skills",
    "workspace": WORKSPACE,
}

# File patterns to skip
SKIP_PATTERNS = [
    r'node_modules',
    r'\.git',
    r'\.next',
    r'dist/',
    r'build/',
    r'__pycache__',
    r'\.pyc$',
    r'package-lock\.json',
    r'pnpm-lock\.yaml',
]

# Tier annotations
TIER_ANNOTATIONS = {
    "memory": "📝 Memory",
    "obsidian": "🧠 LYT Notes",
    "projects": "📋 Tasks",
    "skills": "🔧 Skills",
    "docs": "📚 Docs",
}


# ── DB helpers ─────────────────────────────────────────────────────────────────
def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    
    # Check if fts_index exists and has the right columns
    try:
        conn.execute("SELECT tier, filepath FROM fts_index LIMIT 1")
    except sqlite3.OperationalError:
        # Table doesn't exist or missing columns - recreate
        conn.execute("DROP TABLE IF EXISTS fts_index")
        conn.execute("DROP TABLE IF EXISTS indexed_files")
        print("🔄 Recreating database schema with tier/filepath columns...")
    
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS fts_index USING fts5(
            skill, command, content, timestamp, tier, filepath
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS indexed_files (
            filepath    TEXT PRIMARY KEY,
            mtime       REAL NOT NULL,
            indexed_at  TEXT NOT NULL,
            entry_count INTEGER DEFAULT 0
        )
    """)
    # Add tier column if missing (for backward compatibility)
    try:
        conn.execute("ALTER TABLE indexed_files ADD COLUMN tier TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists
    conn.commit()
    return conn


# ── Depth helper ───────────────────────────────────────────────────────────────
def compute_depth(timestamp_str):
    """Derive depth label from timestamp age (D0-D4)."""
    if not timestamp_str:
        return {"level": -1, "label": "unknown", "age": "unknown"}
    try:
        ts = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        secs = (now - ts).total_seconds()
        mins, hours, days = secs / 60, secs / 3600, secs / 86400
        if hours < 1:
            return {"level": 0, "label": "D0 (minutes)", "age": f"{int(mins)}m ago"}
        elif hours < 24:
            return {"level": 1, "label": "D1 (hours)",   "age": f"{int(hours)}h ago"}
        elif days < 7:
            return {"level": 2, "label": "D2 (days)",    "age": f"{int(days)}d ago"}
        elif days < 30:
            return {"level": 3, "label": "D3 (weeks)",   "age": f"{int(days//7)}w ago"}
        else:
            return {"level": 4, "label": "D4 (months)",  "age": f"{int(days//30)}mo ago"}
    except Exception:
        return {"level": -1, "label": "unknown", "age": "unknown"}


# ── File helpers ───────────────────────────────────────────────────────────────
def should_skip(filepath):
    """Check if file should be skipped based on patterns."""
    fp_str = str(filepath)
    for pattern in SKIP_PATTERNS:
        if re.search(pattern, fp_str):
            return True
    return False


def extract_timestamp(filepath, tier):
    """Extract timestamp from filepath or use mtime."""
    # Try to extract from filename (YYYY-MM-DD pattern)
    m = re.search(r'(\d{4}-\d{2}-\d{2})(?:-(\d{2})(\d{2}))?', filepath.stem)
    if m:
        return f"{m.group(1)}T{m.group(2) or '00'}:{m.group(3) or '00'}:00Z"
    
    # Use file mtime
    try:
        mtime = os.path.getmtime(str(filepath))
        dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def split_sections(content, filepath):
    """Split markdown content into searchable sections."""
    entries = []
    fname = Path(filepath).name
    
    # Split by ## headers
    sections = re.split(r'\n(?=## )', content)
    for s in sections:
        s = s.strip()
        if len(s) < 30:
            continue
        label = s.split('\n')[0].lstrip('#').strip() or fname
        entries.append((label, s))
    
    # If no sections, split by paragraphs
    if not entries:
        for i, p in enumerate([p.strip() for p in content.split('\n\n') if len(p.strip()) > 50]):
            entries.append((f"chunk_{i+1}", p))
    
    return entries


# ── Indexer ────────────────────────────────────────────────────────────────────
def index_tier(conn, tier, path, verbose=False, dry_run=False):
    """Index all markdown files in a tier."""
    if not path.exists():
        print(f"⚠️  {TIER_ANNOTATIONS.get(tier, tier)} not found: {path}")
        return 0, 0, 0
    
    files = sorted(path.rglob("*.md"))
    new_c = updated_c = skipped_c = total_entries = 0
    
    print(f"\n{'='*60}")
    print(f"📂 {TIER_ANNOTATIONS.get(tier, tier)}: {path}")
    print(f"{'='*60}")
    
    for fp in files:
        if should_skip(fp):
            skipped_c += 1
            continue
        
        fp_str = str(fp)
        try:
            mtime = os.path.getmtime(fp_str)
        except Exception:
            skipped_c += 1
            continue
        
        # Check if already indexed (incremental)
        row = conn.execute(
            "SELECT mtime, entry_count FROM indexed_files WHERE filepath = ?",
            (fp_str,)
        ).fetchone()
        
        if row and abs(row[0] - mtime) < 0.01:
            skipped_c += 1
            continue
        
        # Get relative path for command
        try:
            rel_path = fp.relative_to(WORKSPACE)
        except ValueError:
            rel_path = fp
        
        timestamp = extract_timestamp(fp, tier)
        
        if dry_run:
            print(f"  📄 Would index: {rel_path}")
            skipped_c += 1
            continue
        
        # Delete old entries
        conn.execute(
            "DELETE FROM fts_index WHERE skill=? AND filepath=?",
            (tier, fp_str)
        )
        
        # Read and split content
        try:
            content = fp.read_text(errors='ignore')
        except Exception:
            skipped_c += 1
            continue
        
        entries = split_sections(content, fp)
        
        for label, text in entries:
            conn.execute(
                "INSERT INTO fts_index (skill, command, content, timestamp, tier, filepath) VALUES (?,?,?,?,?,?)",
                (tier, f"{rel_path} | {label}", text, timestamp, tier, fp_str)
            )
        
        # Track indexed file
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            "INSERT OR REPLACE INTO indexed_files (filepath, mtime, indexed_at, entry_count, tier) VALUES (?,?,?,?,?)",
            (fp_str, mtime, now_iso, len(entries), tier)
        )
        conn.commit()
        
        total_entries += len(entries)
        
        if row:
            updated_c += 1
            if verbose:
                print(f"  🔄 {rel_path} → {len(entries)} entries")
        else:
            new_c += 1
            if verbose:
                print(f"  ✅ {rel_path} → {len(entries)} entries")
    
    return new_c, updated_c, skipped_c


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Full workspace indexer for graymatter")
    parser.add_argument("--full", action="store_true", help="Force full reindex (ignore mtime)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show each file")
    parser.add_argument("--dry-run", action="store_true", help="Preview what would be indexed")
    parser.add_argument("--tier", choices=list(INDEX_PATHS.keys()), help="Index specific tier only")
    args = parser.parse_args()
    
    if args.full:
        print("🗑️  Clearing existing index...")
        conn = get_db()
        conn.execute("DELETE FROM fts_index")
        conn.execute("DELETE FROM indexed_files")
        conn.commit()
        conn.close()
        print("✅ Index cleared")
    
    conn = get_db()
    
    total_new = total_updated = total_skipped = total_entries = 0
    
    tiers_to_index = [args.tier] if args.tier else list(INDEX_PATHS.keys())
    
    print(f"\n{'='*70}")
    print(f"🔍 GRAYMATTER WORKSPACE INDEXER")
    print(f"{'='*70}")
    print(f"Database: {DB_PATH}")
    print(f"Tiers: {', '.join(tiers_to_index)}")
    print(f"Mode: {'FULL REINDEX' if args.full else 'INCREMENTAL'}")
    if args.dry_run:
        print(f"⚠️  DRY RUN - no changes will be made")
    print(f"{'='*70}")
    
    start_time = time.time()
    
    for tier in tiers_to_index:
        path = INDEX_PATHS[tier]
        new_c, updated_c, skipped_c = index_tier(conn, tier, path, args.verbose, args.dry_run)
        total_new += new_c
        total_updated += updated_c
        total_skipped += skipped_c
    
    elapsed = time.time() - start_time
    conn.close()
    
    print(f"\n{'='*70}")
    print(f"📊 INDEX COMPLETE")
    print(f"{'='*70}")
    print(f"  New files:       {total_new:,}")
    print(f"  Updated files:   {total_updated:,}")
    print(f"  Skipped files:   {total_skipped:,}")
    print(f"  Total entries:   {total_entries:,}")
    print(f"  Elapsed time:    {elapsed:.2f}s")
    print(f"{'='*70}")
    
    if not args.dry_run:
        print(f"\n✅ Index ready! Search with: gm search <query>")


if __name__ == "__main__":
    main()
