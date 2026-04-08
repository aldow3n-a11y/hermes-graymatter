#!/usr/bin/env python3
"""
Daily Aggregator
Runs at end of day (23:59) to combine all sessions → push to Obsidian.
Optimized: Cleaner structure, removes duplicates.
"""

import json
import os
from datetime import datetime
from pathlib import Path
import shutil

HERMES_DIR = "/HOME/.hermes"
MEMORY_DIR = f"{HERMES_DIR}/memories"
OBSIDIAN_DIR = "/HOME/workspace/lyt-obsidian-vault/Calendar"

# Standardized sections for daily notes
SECTIONS = [
    "Automation Setup",
    "Mem0 Quota",
    "Cron Jobs Status",
    "Budget Guard",
    "OpenClaw Instance",
    "GitHub Projects",
    "Trading Rules",
    "Watchlist",
    "Action Items",
    "Session Summaries"
]

def get_today_sessions():
    """Get all session files for today."""
    today = datetime.now().strftime("%Y-%m-%d")
    sessions = []

    for f in Path(MEMORY_DIR).glob("*.md"):
        if f.stem.startswith(today):
            sessions.append(f)

    return sorted(sessions)

def extract_section_from_file(file_path, section_name):
    """Extract a specific section from a file if it exists."""
    content = file_path.read_text()
    lines = content.split('\n')

    section_content = []
    in_section = False

    for line in lines:
        if line.strip().startswith(f"## {section_name}"):
            in_section = True
            continue
        if in_section:
            if line.strip().startswith("##"):
                break
            section_content.append(line)

    return '\n'.join(section_content)

def aggregate_daily_summary():
    """Combine all sessions into one daily summary."""
    today = datetime.now().strftime("%Y-%m-%d")
    sessions = get_today_sessions()

    if not sessions:
        return None

    content = f"# Daily Summary: {today}\n\n"
    content += f"**Generated**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
    content += f"**Sessions**: {len(sessions)}\n\n"
    content += "---\n\n"

    for i, session_file in enumerate(sessions, 1):
        session_content = session_file.read_text()

        # Extract title and ID if present
        title_match = session_content.split('\n')[0]
        session_content = session_content.replace(title_match, '', 1).strip()

        content += f"## Session {i}: {session_file.name}\n\n"

        # Check if this is a session file or daily notes
        if "Session:" in title_match:
            # Extract session details
            for line in session_content.split('\n')[:5]:
                content += f"{line}\n"
                if line.startswith('-'):
                    break
        else:
            # Daily notes file - just show content
            content += session_content
            content += "\n\n---\n\n"

    # Push to Obsidian
    obsidian_file = f"{OBSIDIAN_DIR}/{today}-DoDo-Summary.md"
    Path(obsidian_file).parent.mkdir(parents=True, exist_ok=True)
    Path(obsidian_file).write_text(content)

    print(f"✅ Daily summary pushed to Obsidian: {obsidian_file}")
    return obsidian_file

def cleanup_duplicate_files():
    """Remove duplicate or unnecessary files."""
    today = datetime.now().strftime("%Y-%m-%d")

    # Remove .md file if DoDo-Summary exists
    daily_file = Path(f"{OBSIDIAN_DIR}/{today}.md")
    if daily_file.exists() and (today + "-DoDo-Summary.md").endswith(".md"):
        print(f"🗑️ Removing duplicate: {daily_file}")
        daily_file.unlink()

    # Remove session-summary-*.md files (we don't need separate summary files)
    for f in Path(OBSIDIAN_DIR).glob(f"session-summary_{today}_*.md"):
        print(f"🗑️ Removing session summary: {f}")
        f.unlink()

    # Remove summary.md if it's the only file
    summary_file = Path(f"{OBSIDIAN_DIR}/summary.md")
    if summary_file.exists():
        other_files = list(Path(OBSIDIAN_DIR).glob(f"{today}_*.md"))
        other_files = [f for f in other_files if f != summary_file]
        if len(other_files) == 0:
            print(f"🗑️ Removing orphaned summary: {summary_file}")
            summary_file.unlink()

if __name__ == "__main__":
    print(f"📅 Daily Aggregator - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # Clean up duplicates
    print("\n🧹 Cleaning up duplicate files...")
    cleanup_duplicate_files()

    # Aggregate today's summary
    print("\n📝 Aggregating daily summary...")
    result = aggregate_daily_summary()

    if result:
        print(f"\n✅ Daily aggregation complete!")
    else:
        print(f"\n⚠️ No sessions found for today.")

    print(f"\n📊 Final daily notes for {datetime.now().strftime('%Y-%m-%d')}:")
    daily_notes = list(Path(OBSIDIAN_DIR).glob(f"{datetime.now().strftime('%Y-%m-%d')}*.md"))
    print(f"   Total: {len(daily_notes)} files")
