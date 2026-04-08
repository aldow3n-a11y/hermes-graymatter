#!/usr/bin/env python3
"""
gm — graymatter CLI for Hermes v1.0
All-in-one memory management for Hermes agents.

Commands:
  gm sync              Run full pipeline (session-to-log → reflect → index)
  gm search <query>    Search FTS5 index with depth-aware results
  gm index             Incremental index of sessions and memories
  gm status            Show index stats
  gm reflect           Run reflection on sessions

Usage:
  python3 gm.py sync
  python3 gm.py search "memory architecture"
  python3 gm.py search "alibaba" --limit 5
  python3 gm.py index
  python3 gm.py status
"""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ── Paths ──────────────────────────────────────────────────────────────────────
HERMES_DIR   = Path("/HOME/.hermes")
WORKSPACE    = Path("/HOME/workspace")
MEMORY_DIR   = HERMES_DIR / "memories"
SESSIONS_DIR = HERMES_DIR / "sessions"
SCRIPTS_DIR  = HERMES_DIR.parent / "workspace" / "hermes-graymatter" / "scripts"
DB_PATH      = HERMES_DIR / "context" / "stats.db"
REFLECT_DIR  = HERMES_DIR / "reflections"

# ── DB helpers ─────────────────────────────────────────────────────────────────
def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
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
            entry_count INTEGER DEFAULT 0,
            tier_t1     INTEGER DEFAULT 0,
            tier_t2     INTEGER DEFAULT 0,
            tier_t3     INTEGER DEFAULT 0,
            tier_t4     INTEGER DEFAULT 0
        )
    """)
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


# ── Commands ───────────────────────────────────────────────────────────────────
def cmd_search(query, limit=10, source=None, json_output=False):
    """Search the FTS5 index with depth-aware results."""
    conn = get_db()
    
    if source:
        sql = """
            SELECT skill, command, content, timestamp, tier, filepath
            FROM fts_index
            WHERE fts_index MATCH ? AND skill = ?
            ORDER BY rank
            LIMIT ?
        """
        params = (query, source, limit)
    else:
        sql = """
            SELECT skill, command, content, timestamp, tier, filepath
            FROM fts_index
            WHERE fts_index MATCH ?
            ORDER BY rank
            LIMIT ?
        """
        params = (query, limit)
    
    results = conn.execute(sql, params).fetchall()
    conn.close()
    
    if json_output:
        output = []
        for row in results:
            depth = compute_depth(row[3])
            output.append({
                "skill": row[0],
                "command": row[1],
                "content": row[2][:500],
                "timestamp": row[3],
                "depth": depth,
                "tier": row[4],
                "filepath": row[5]
            })
        print(json.dumps(output, indent=2))
    else:
        print(f"\n🔍 '{query}' → {len(results)} result(s)\n")
        for i, row in enumerate(results, 1):
            depth = compute_depth(row[3])
            preview = row[2][:200].replace('\n', ' ')
            print(f"[{i}] {row[1]}")
            print(f"    {depth['label']} · {depth['age']} · tier={row[4]}")
            print(f"    {preview}...\n")


def cmd_index(verbose=False):
    """Run incremental indexing of sessions and memories."""
    print("📦 Running Hermes memory indexer...\n")
    
    # Run session indexer
    session_indexer = SCRIPTS_DIR / "hermes-session-indexer.py"
    if session_indexer.exists():
        cmd = [sys.executable, str(session_indexer)]
        if verbose:
            cmd.append("--verbose")
        subprocess.run(cmd)
    else:
        print(f"⚠️  Session indexer not found: {session_indexer}")
    
    # Run memory indexer
    memory_indexer = SCRIPTS_DIR / "memory-indexer.py"
    if memory_indexer.exists():
        print("\n📝 Running memory file indexer...")
        cmd = [sys.executable, str(memory_indexer)]
        subprocess.run(cmd)
    else:
        print(f"⚠️  Memory indexer not found: {memory_indexer}")


def cmd_status():
    """Show index statistics."""
    conn = get_db()
    
    total_entries = conn.execute("SELECT COUNT(*) FROM fts_index").fetchone()[0]
    total_files = conn.execute("SELECT COUNT(*) FROM indexed_files").fetchone()[0]
    
    # Tier breakdown
    tiers = conn.execute("""
        SELECT SUM(tier_t1), SUM(tier_t2), SUM(tier_t3), SUM(tier_t4)
        FROM indexed_files
    """).fetchone()
    
    # Depth distribution
    depth_sql = """
        SELECT 
            SUM(CASE WHEN timestamp > datetime('now', '-1 hour') THEN 1 ELSE 0 END) as d0,
            SUM(CASE WHEN timestamp > datetime('now', '-24 hours') AND timestamp <= datetime('now', '-1 hour') THEN 1 ELSE 0 END) as d1,
            SUM(CASE WHEN timestamp > datetime('now', '-7 days') AND timestamp <= datetime('now', '-24 hours') THEN 1 ELSE 0 END) as d2,
            SUM(CASE WHEN timestamp > datetime('now', '-30 days') AND timestamp <= datetime('now', '-7 days') THEN 1 ELSE 0 END) as d3,
            SUM(CASE WHEN timestamp <= datetime('now', '-30 days') THEN 1 ELSE 0 END) as d4
        FROM fts_index
    """
    depths = conn.execute(depth_sql).fetchone()
    
    # DB size
    db_size = DB_PATH.stat().st_size / 1024 / 1024 if DB_PATH.exists() else 0
    
    conn.close()
    
    print("\n📊 graymatter Index Status")
    print("=" * 40)
    print(f"Total entries:   {total_entries:,}")
    print(f"Indexed files:   {total_files:,}")
    print(f"Database size:   {db_size:.2f} MB")
    print(f"\nTier breakdown:")
    print(f"  T1 (Critical): {tiers[0] or 0:,}")
    print(f"  T2 (Projects): {tiers[1] or 0:,}")
    print(f"  T3 (Sessions): {tiers[2] or 0:,}")
    print(f"  T4 (Logs):     {tiers[3] or 0:,}")
    print(f"\nDepth distribution:")
    print(f"  D0 (<1h):      {depths[0] or 0:,}")
    print(f"  D1 (<24h):     {depths[1] or 0:,}")
    print(f"  D2 (<7d):      {depths[2] or 0:,}")
    print(f"  D3 (<30d):     {depths[3] or 0:,}")
    print(f"  D4 (30d+):     {depths[4] or 0:,}")
    print()


def cmd_sync():
    """Run full nightly sync pipeline."""
    print("🌙 Starting nightly sync pipeline...\n")
    
    steps = [
        ("Session to Log", "session-to-log.py", []),
        ("Memory Indexer", "hermes-session-indexer.py", []),
    ]
    
    for name, script, args in steps:
        print(f"▶️  Step: {name}")
        script_path = SCRIPTS_DIR / script
        if script_path.exists():
            cmd = [sys.executable, str(script_path)] + args
            result = subprocess.run(cmd, capture_output=False)
            if result.returncode != 0:
                print(f"  ⚠️  {name} completed with warnings")
        else:
            print(f"  ⚠️  Script not found: {script_path}")
        print()
    
    print("✅ Sync complete")


def cmd_reflect(date=None):
    """Run reflection on sessions."""
    if date is None:
        # Default to yesterday
        date = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    
    print(f"🤔 Running reflection for {date}...")
    # Placeholder - would need full reflection logic
    print("   (Reflection logic to be implemented)")


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="graymatter CLI for Hermes")
    subparsers = parser.add_subparsers(dest="command", help="Commands")
    
    # search
    search_parser = subparsers.add_parser("search", help="Search the index")
    search_parser.add_argument("query", help="Search query")
    search_parser.add_argument("--limit", "-l", type=int, default=10, help="Max results")
    search_parser.add_argument("--source", "-s", help="Filter by source (e.g., 'memory', 'hermes_session')")
    search_parser.add_argument("--json", action="store_true", help="Output as JSON")
    
    # index
    index_parser = subparsers.add_parser("index", help="Run incremental indexing")
    index_parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")
    
    # status
    subparsers.add_parser("status", help="Show index statistics")
    
    # sync
    subparsers.add_parser("sync", help="Run full nightly sync pipeline")
    
    # reflect
    reflect_parser = subparsers.add_parser("reflect", help="Run reflection")
    reflect_parser.add_argument("--date", help="Date to reflect on (YYYY-MM-DD)")
    
    args = parser.parse_args()
    
    if args.command == "search":
        cmd_search(args.query, args.limit, args.source, args.json)
    elif args.command == "index":
        cmd_index(args.verbose)
    elif args.command == "status":
        cmd_status()
    elif args.command == "sync":
        cmd_sync()
    elif args.command == "reflect":
        cmd_reflect(args.date)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
