#!/usr/bin/env python3
"""
Midnight Reflection Engine v3.2
Synthesizes daily raw logs into curated wisdom and updates MEMORY.md.
Scheduled to run nightly via OpenClaw - uses sessions_spawn for proper reflection.
Reflects on YESTERDAY's log, not today's (today's log is empty at midnight).

v3.2 changes:
- Strict extraction: skip code blocks, templates, HTTP fragments
- Decisions must come from explicit "### Decision:" or "decided:" headers
- Lessons must come from "### Lesson:" or "**Lesson Learned:**" patterns
- Projects must reference real task IDs or named project keywords
- Deduplication before writing digest
"""

import os
import re
import json
import subprocess
from pathlib import Path
from datetime import datetime, timedelta

# --- Configuration ---
HERMES_DIR = Path("/HOME/.hermes")
MEMORY_DIR = Path("/HOME/.hermes/memories")
SESSIONS_DIR = Path("/HOME/.hermes/sessions")
REFLECTIONS_DIR = MEMORY_DIR / "daily-reflections"
YESTERDAY = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
TODAY = datetime.now().strftime('%Y-%m-%d')
DAILY_LOG = MEMORY_DIR / f"{YESTERDAY}.md"
DIGEST_FILE = REFLECTIONS_DIR / f"{YESTERDAY}-digest.md"

# Noise patterns to skip entirely
NOISE_PATTERNS = [
    r'^H\s+"(Content-Type|Authorization|Accept)',  # HTTP headers
    r'^curl\s',                                     # curl commands
    r'^\$\s',                                       # shell prompts
    r'^\{',                                         # JSON fragments
    r'task_id\]',                                   # template placeholders
    r'\[task_id\]',
    r'python3 SCRIPTS/',                            # code snippets
    r'^\s*#',                                       # markdown headers as content
    r'^On start:',                                  # template text
    r'^On done:',
    r'^\*\*Input File',
    r'^\*\*Output',
    r'^2\.\s+Select project',
    r'^H "',
    r'Authorization: Bearer',
    r'Content-Type: application',
]

# Code block detector
def is_in_code_block(lines, idx):
    """Check if a line is inside a fenced code block."""
    in_block = False
    for i in range(idx):
        if lines[i].strip().startswith('```'):
            in_block = not in_block
    return in_block

def is_noise(text):
    """Return True if the text matches a noise pattern."""
    for pattern in NOISE_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return True
    # Too short or too long
    if len(text.strip()) < 20 or len(text.strip()) > 300:
        return True
    return False

def extract_bullet_points(content):
    """Extract bullet points from content"""
    lines = content.split('\n')
    bullets = []
    for line in lines:
        line = line.strip()
        if line.startswith('-') or line.startswith('*'):
            bullets.append(line[1:].strip())
    return bullets

def extract_insights_from_text(text, decisions, lessons, projects):
    """
    Strict extraction: only real decisions, real lessons, real project references.
    Skips code blocks, HTTP fragments, templates, and short noise.
    """
    lines = text.split('\n')
    in_code_block = False

    for idx, line in enumerate(lines):
        stripped = line.strip()

        # Track code blocks
        if stripped.startswith('```'):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue

        # Skip blank lines
        if not stripped:
            continue

        line_lower = stripped.lower()

        # --- DECISIONS: must be explicit decision statements ---
        decision_triggers = [
            'decided to ', 'decision: ', '### decision:', 'we decided',
            'final decision:', 'chose to use', 'going with ', 'switching to ',
            'migrating to ', 'upgrading to '
        ]
        if any(t in line_lower for t in decision_triggers):
            clean = re.sub(r'^[-*•]\s*', '', stripped).strip()
            clean = re.sub(r'\*\*', '', clean).strip()
            if not is_noise(clean) and clean not in decisions:
                decisions.append(clean)

        # --- LESSONS: must be explicit lesson/insight statements ---
        lesson_triggers = [
            '**lesson learned:**', 'lesson learned:', '**note:**',
            'key insight:', 'best practice:', 'important:', 'remember:',
            'learned that ', '**tip:**', 'gotcha:', 'watch out:'
        ]
        if any(t in line_lower for t in lesson_triggers):
            clean = re.sub(r'^[-*•]\s*', '', stripped).strip()
            clean = re.sub(r'\*\*', '', clean).strip()
            if not is_noise(clean) and clean not in lessons:
                lessons.append(clean)

        # --- PROJECTS: only real task IDs or named project mentions ---
        if re.search(r'task_[a-z0-9_]+|task-\d+', line_lower):
            task_match = re.search(r'(task_[a-z0-9_]+)', stripped, re.IGNORECASE)
            if task_match:
                task_id = task_match.group(1)
                # Get surrounding context (up to 60 chars)
                context = stripped[:80].strip()
                if not is_noise(context) and context not in projects:
                    projects.append(f"{task_id}: {context[:60]}")

    return decisions, lessons, projects

def extract_from_session_jsonl(filepath, target_date):
    """Extract insights from session JSONL files (strict mode)."""
    decisions = []
    lessons = []
    projects = []

    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            for line in f:
                try:
                    entry = json.loads(line.strip())
                    if entry.get('type') == 'message' and entry.get('message', {}).get('role') == 'assistant':
                        content = entry.get('message', {}).get('content', [])
                        if isinstance(content, list):
                            for block in content:
                                if isinstance(block, dict) and block.get('type') == 'text':
                                    text = block.get('text', '')
                                    decisions, lessons, projects = extract_insights_from_text(
                                        text, decisions, lessons, projects
                                    )
                        elif isinstance(content, str):
                            decisions, lessons, projects = extract_insights_from_text(
                                content, decisions, lessons, projects
                            )
                except json.JSONDecodeError:
                    continue
    except Exception as e:
        print(f"   ⚠️ Error reading {filepath.name}: {e}")

    return decisions, lessons, projects

def find_session_logs_for_date(target_date):
    """Find session JSONL files for a given date."""
    session_files = []
    if not SESSIONS_DIR.exists():
        return session_files

    for filepath in SESSIONS_DIR.iterdir():
        # Only process JSONL files
        if not filepath.is_file() or filepath.name.startswith('.') or not filepath.name.endswith('.jsonl'):
            continue
        if target_date.replace('-', '') in filepath.name[:15]:  # Match YYYYMMDD in filename
            session_files.append(filepath)
        else:
            try:
                mtime = datetime.fromtimestamp(filepath.stat().st_mtime)
                if mtime.strftime('%Y-%m-%d') == target_date:
                    session_files.append(filepath)
            except Exception:
                pass

    return session_files

def find_all_daily_logs(target_date):
    """Find ALL memory markdown logs for a given date."""
    all_files = []
    exact = MEMORY_DIR / f"{target_date}.md"
    if exact.exists():
        all_files.append(exact)
    variants = sorted(MEMORY_DIR.glob(f"{target_date}-*.md"))
    all_files.extend(variants)
    return all_files

def deduplicate(items):
    """Remove duplicates while preserving order."""
    seen = set()
    result = []
    for item in items:
        key = item.lower().strip()[:80]
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result

def run_reflection():
    print(f"--- Dodo Midnight Reflection v3.2 Start: {datetime.now().isoformat()} ---")

    memory_logs = find_all_daily_logs(YESTERDAY)
    session_logs = find_session_logs_for_date(YESTERDAY)
    all_logs = memory_logs + session_logs

    if not all_logs:
        print(f"⚠️ No daily logs found for {YESTERDAY}. Skipping.")
        return

    print(f"📄 Found {len(all_logs)} file(s) for {YESTERDAY}:")
    print(f"   Memory logs: {len(memory_logs)} | Session JSONL: {len(session_logs)}")

    decisions = []
    lessons = []
    active_projects = []

    # Extract from markdown logs (strict mode)
    for log_file in memory_logs:
        content = log_file.read_text()
        decisions, lessons, active_projects = extract_insights_from_text(
            content, decisions, lessons, active_projects
        )

    # Extract from session JSONL logs
    s_decisions_total, s_lessons_total, s_projects_total = 0, 0, 0
    for session_file in session_logs:
        s_d, s_l, s_p = extract_from_session_jsonl(session_file, YESTERDAY)
        decisions.extend(s_d)
        lessons.extend(s_l)
        active_projects.extend(s_p)
        s_decisions_total += len(s_d)
        s_lessons_total += len(s_l)
        s_projects_total += len(s_p)

    print(f"   Sessions yielded: {s_decisions_total} decisions, {s_lessons_total} lessons, {s_projects_total} projects")

    # Deduplicate and limit
    decisions = deduplicate(decisions)[:8]
    lessons = deduplicate(lessons)[:10]
    active_projects = deduplicate(active_projects)[:5]

    # Build digest
    digest = f"""# Daily Reflection: {YESTERDAY} (run on {TODAY})

## Timestamp
{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} (Asia/Jakarta)
Reflects on: {YESTERDAY}

## Decisions Made
"""
    if decisions:
        for d in decisions:
            digest += f"- {d}\n"
    else:
        digest += "- No explicit decisions recorded today\n"

    digest += "\n## Lessons Learned\n"
    if lessons:
        for l in lessons:
            digest += f"- {l}\n"
    else:
        digest += "- No explicit lessons recorded today\n"

    digest += "\n## Active Projects Status\n"
    if active_projects:
        for p in active_projects:
            digest += f"- {p}\n"
    else:
        digest += "- No active task references found today\n"

    # Count files processed
    total_chars = sum(f.stat().st_size for f in memory_logs if f.exists())
    digest += f"""
## Summary
- Memory logs read: {len(memory_logs)}
- Session JSONL read: {len(session_logs)}
- Total files: {len(all_logs)}
- Total content: ~{total_chars:,} bytes
- Decisions extracted: {len(decisions)}
- Lessons captured: {len(lessons)}
- Projects tracked: {len(active_projects)}
"""

    # Write digest
    OUTPUT_DIR = MEMORY_DIR / "daily-reflections"
    OUTPUT_DIR.mkdir(exist_ok=True)
    digest_path = OUTPUT_DIR / f"{TODAY}-digest.md"
    digest_path.write_text(digest)
    print(f"✅ Digest written: {digest_path}")
    print(f"   Decisions: {len(decisions)} | Lessons: {len(lessons)} | Projects: {len(active_projects)}")

if __name__ == "__main__":
    run_reflection()
