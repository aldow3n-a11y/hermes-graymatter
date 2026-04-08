#!/usr/bin/env python3
"""
Unified Memory Sync v1.0 — Hermes Edition
Runs all memory-related operations in sequence at midnight:
1. Session-to-Log → Convert JSONL sessions to dated memory files
2. Midnight Reflection → Create digest from today's logs
3. Memory Maintenance → Update MEMORY.md with reflections
4. Memory Indexer → Incremental FTS5 indexing
5. Daily Aggregator → Push to Obsidian
6. LYT Mind Mapping → Update MOCs
7. Knowledge Backup → Push to GitHub

Usage:
  python3 unified-memory-sync.py
  python3 unified-memory-sync.py --skip-lyt
  python3 unified-memory-sync.py --skip-backup
"""

import argparse
import subprocess
from pathlib import Path
from datetime import datetime

# --- Configuration ---
HERMES_DIR = Path("/HOME/.hermes")
WORKSPACE = Path("/HOME/workspace")
SCRIPTS = Path("/HOME/workspace/hermes-graymatter/scripts")

def run_script(name, script_path, description, skip=False):
    """Run a script and report status"""
    if skip:
        print(f"\n{'='*60}")
        print(f"⏭️  SKIPPED: {name}")
        print(f"{'='*60}")
        return True
    
    print(f"\n{'='*60}")
    print(f"🔄 Running: {description}")
    print(f"{'='*60}")

    try:
        result = subprocess.run(
            ["python3", str(script_path)],
            cwd=WORKSPACE,
            capture_output=True,
            text=True,
            timeout=300  # 5 minute timeout per step
        )

        print(result.stdout)
        if result.stderr:
            print("STDERR:", result.stderr)

        if result.returncode == 0:
            print(f"✅ {name} completed successfully")
            return True
        else:
            print(f"❌ {name} failed with exit code {result.returncode}")
            return False

    except subprocess.TimeoutExpired:
        print(f"⏱️  {name} timed out after 300s")
        return False
    except Exception as e:
        print(f"❌ {name} error: {e}")
        return False

def main():
    parser = argparse.ArgumentParser(description="Unified Memory Sync for Hermes")
    parser.add_argument("--skip-lyt", action="store_true", help="Skip LYT mind mapping")
    parser.add_argument("--skip-backup", action="store_true", help="Skip knowledge backup")
    parser.add_argument("--skip-aggregator", action="store_true", help="Skip daily aggregator")
    args = parser.parse_args()

    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    print(f"{'='*60}")
    print(f"🌙 UNIFIED MEMORY SYNC (Hermes) STARTED: {timestamp}")
    print(f"{'='*60}")

    # Track success/failure
    results = {}

    # Step 1: Session-to-Log (convert JSONL → dated memory files)
    results['session_to_log'] = run_script(
        "Session-to-Log",
        SCRIPTS / "session-to-log.py",
        "Converting JSONL sessions to dated memory files"
    )

    # Step 2: Midnight Reflection (extract wisdom from today's logs)
    results['midnight_reflection'] = run_script(
        "Midnight Reflection",
        SCRIPTS / "midnight-reflection.py",
        "Synthesizing daily logs into reflection digest"
    )

    # Step 3: Memory Maintenance (update MEMORY.md with reflection)
    results['memory_maintenance'] = run_script(
        "Memory Maintenance",
        SCRIPTS / "memory-maintenance.py",
        "Integrating reflections into MEMORY.md"
    )

    # Step 4: Memory Indexer (incremental FTS5 indexing of memory/*.md files)
    results['memory_indexer'] = run_script(
        "Memory Indexer",
        SCRIPTS / "hermes-session-indexer.py",  # Hermes-specific indexer
        "Incrementally indexing sessions into FTS5 (graymatter)"
    )

    # Step 5: Session Aggregation (push everything to Obsidian)
    results['session_aggregation'] = run_script(
        "Session Aggregation",
        SCRIPTS / "daily-aggregator.py",
        "Aggregating daily sessions to Obsidian",
        skip=args.skip_aggregator
    )

    # Step 6: LYT Mind Mapping (auto-MOCs, connections, classifications)
    results['lyt_mind_mapping'] = run_script(
        "LYT Mind Mapping",
        SCRIPTS / "lyt-mind-mapper.py",
        "Analyzing vault and updating MOCs with new connections",
        skip=args.skip_lyt
    )

    # Step 7: Knowledge Backup (push Obsidian vault to private GitHub repo)
    results['knowledge_backup'] = run_script(
        "Knowledge Backup",
        SCRIPTS / "knowledge-backup.py",
        "Pushing vault to GitHub for online backup",
        skip=args.skip_backup
    )

    # Summary
    print(f"\n{'='*60}")
    print("📊 MEMORY SYNC SUMMARY")
    print(f"{'='*60}")

    success_count = sum(1 for v in results.values() if v)
    total_count = len(results)

    for step, success in results.items():
        status = "✅" if success else "❌"
        print(f"{status} {step.replace('_', ' ').title()}")

    print(f"\nTotal: {success_count}/{total_count} completed")

    if success_count == total_count:
        print("🎉 All memory operations completed successfully!")
        return 0
    else:
        print("⚠️  Some operations failed. Check logs above.")
        return 1

if __name__ == "__main__":
    exit(main())
