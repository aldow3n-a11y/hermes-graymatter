#!/usr/bin/env python3
"""
Memory Maintenance Engine v2.0
Integrates daily reflection digests into MEMORY.md (master wisdom index).
Should run after midnight-reflection to keep MEMORY.md fresh.

v2.0 changes:
- Only writes clean, non-noise items to MEMORY.md
- Validates items before appending (min length, no code snippets)
- Keeps MEMORY.md as structured topic index, not raw dump
- Limits Key Decisions to 10 most recent, Lessons to 12 most recent
"""

import re
from pathlib import Path
from datetime import datetime, timedelta

# --- Configuration ---
HERMES_DIR = Path("/HOME/.hermes")
MEMORY_DIR = Path("/HOME/.hermes/memories")
MASTER_MEMORY = MEMORY_DIR / "MEMORY.md"
REFLECTIONS_DIR = MEMORY_DIR / "daily-reflections"

# Items shorter than this are too vague
MIN_ITEM_LENGTH = 25

# Patterns that indicate low-quality/noise items
NOISE_PATTERNS = [
    r'^\*\*Input File',
    r'^\*\*Output',
    r'^H\s+"',
    r'^curl\s',
    r'^python3\s',
    r'^\$\s',
    r'task_id\]',
    r'\[task_id\]',
    r'^On start:',
    r'^On done:',
    r'^2\.\s+Select',
    r'Authorization: Bearer',
    r'Content-Type:',
    r'<\d+ more lines',
    r'^\s*```',
    r'^python3 SCRIPTS',
    r'^\*Core Module\*\*',
    r'Added validation for',
]

def is_quality_item(text):
    """Return True if this item is meaningful and not noise."""
    text = text.strip()
    if len(text) < MIN_ITEM_LENGTH:
        return False
    for pattern in NOISE_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return False
    # Must be human-readable prose (not pure code)
    code_chars = text.count('{') + text.count('}') + text.count('()')
    if code_chars > 3:
        return False
    return True

def extract_section(content, section_name):
    """Extract content between ## headers."""
    pattern = rf"## {re.escape(section_name)}\s*\n(.*?)(?=\n## |\Z)"
    match = re.search(pattern, content, re.DOTALL)
    return match.group(1).strip() if match else ""

def extract_bullet_items(section_content):
    """Extract bullet points, filtering noise."""
    lines = section_content.split('\n')
    bullets = []
    for line in lines:
        line = line.strip()
        if line.startswith('-'):
            item = line[1:].strip()
            if is_quality_item(item):
                bullets.append(item)
    return bullets

def get_recent_reflections(days_back=7):
    """Get reflection digests from the last N days."""
    reflections = []
    for i in range(days_back + 1):
        date = (datetime.now() - timedelta(days=i)).strftime('%Y-%m-%d')
        digest_path = REFLECTIONS_DIR / f"{date}-digest.md"
        if digest_path.exists():
            content = digest_path.read_text()
            # Skip if it's clearly an empty/placeholder digest
            if 'No explicit decisions' not in content or 'Decisions Made' in content:
                reflections.append((date, content))
    return reflections

def build_decisions_section(decisions):
    """Build a clean Key Decisions section."""
    section = "## Key Decisions\n\n"
    if not decisions:
        section += "- No major decisions recorded yet\n\n"
        return section
    for decision in decisions[:10]:
        short = decision[:80] + "..." if len(decision) > 80 else decision
        section += f"### {short}\n"
        section += f"- **Date:** Extracted from daily reflection\n"
        section += f"- {decision}\n\n"
    return section

def build_lessons_section(lessons):
    """Build a clean Lessons Learned section."""
    section = "## Lessons Learned\n\n"
    if not lessons:
        section += "- No lessons recorded yet\n\n"
        return section
    for lesson in lessons[:12]:
        short = lesson[:80] + "..." if len(lesson) > 80 else lesson
        section += f"### {short}\n"
        section += f"- **Source:** Daily reflection\n"
        section += f"- {lesson}\n\n"
    return section

def build_projects_section(projects):
    """Build a clean Active Projects section."""
    section = "## Active Projects\n\n"
    if not projects:
        section += "- No active projects tracked\n\n"
        return section
    seen = set()
    for project_name, project_detail in projects.items():
        if project_name in seen or not is_quality_item(project_name):
            continue
        seen.add(project_name)
        section += f"### {project_name[:60]}\n"
        if is_quality_item(project_detail):
            section += f"- {project_detail}\n\n"
        else:
            section += f"- Active project\n\n"
    return section

def update_memory():
    print(f"--- Memory Maintenance v2.0 Start: {datetime.now().isoformat()} ---")

    if not MASTER_MEMORY.exists():
        print("❌ MEMORY.md not found")
        return

    master_content = MASTER_MEMORY.read_text()

    reflections = get_recent_reflections(days_back=7)
    if not reflections:
        print("⚠️ No recent reflections found")
        return

    print(f"📖 Processing {len(reflections)} reflection(s)")

    all_decisions = []
    all_lessons = []
    all_projects = {}

    for date, reflection_text in reflections:
        decisions_raw = extract_bullet_items(extract_section(reflection_text, "Decisions Made"))
        lessons_raw = extract_bullet_items(extract_section(reflection_text, "Lessons Learned"))
        projects_raw = extract_bullet_items(extract_section(reflection_text, "Active Projects Status"))

        # Skip placeholder text
        decisions_raw = [d for d in decisions_raw if 'no explicit' not in d.lower() and 'no major' not in d.lower()]
        lessons_raw = [l for l in lessons_raw if 'no explicit' not in l.lower() and 'no specific' not in l.lower()]

        all_decisions.extend(decisions_raw)
        all_lessons.extend(lessons_raw)

        for line in projects_raw:
            project_match = re.match(r'(task_[a-z0-9_]+):\s*(.+)', line, re.IGNORECASE)
            if project_match:
                task_id = project_match.group(1)
                detail = project_match.group(2)
                if task_id not in all_projects:
                    all_projects[task_id] = detail

    # Deduplicate
    seen = set()
    unique_decisions = []
    for d in all_decisions:
        key = d.lower()[:60]
        if key not in seen:
            seen.add(key)
            unique_decisions.append(d)

    seen = set()
    unique_lessons = []
    for l in all_lessons:
        key = l.lower()[:60]
        if key not in seen:
            seen.add(key)
            unique_lessons.append(l)

    print(f"   Quality items: {len(unique_decisions)} decisions, {len(unique_lessons)} lessons, {len(all_projects)} projects")

    # Only update sections if we have real data
    if unique_decisions:
        new_section = build_decisions_section(unique_decisions)
        master_content = re.sub(
            r"## Key Decisions.*?(?=\n## |\Z)",
            new_section,
            master_content,
            flags=re.DOTALL
        )

    if unique_lessons:
        new_section = build_lessons_section(unique_lessons)
        master_content = re.sub(
            r"## Lessons Learned.*?(?=\n## |\Z)",
            new_section,
            master_content,
            flags=re.DOTALL
        )

    if all_projects:
        new_section = build_projects_section(all_projects)
        master_content = re.sub(
            r"## Active Projects.*?(?=\n## |\Z)",
            new_section,
            master_content,
            flags=re.DOTALL
        )

    MASTER_MEMORY.write_text(master_content)
    print(f"✅ MEMORY.md updated cleanly")
    print(f"   Decisions: {len(unique_decisions)} | Lessons: {len(unique_lessons)} | Projects: {len(all_projects)}")

if __name__ == "__main__":
    update_memory()
