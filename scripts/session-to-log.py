#!/usr/bin/env python3
"""
session-to-log.py v1.0
Converts today's active JSONL session → dated conversation log in memory/

Reads: /HOME/.hermes/agents/main/sessions/<session_id>.jsonl
Writes: /HOME/.hermes/workspace/memory/YYYY-MM-DD.md

Run: from system-heartbeat.py (hourly)
"""

import json
import re
from pathlib import Path
from datetime import datetime, timezone

# Hermes session paths
SESSIONS_DIR = Path("/HOME/.hermes/sessions")
SESSIONS_JSON = SESSIONS_DIR / "sessions.json"
MEMORY_DIR = Path("/HOME/.hermes/memories")
# Use most recent session file if sessions.json doesn't exist

def get_today_session_file():
    """Find today's session JSONL file (most recent from today)."""
    today = datetime.now().strftime("%Y%m%d")
    
    # Fallback: find most recent JSONL file from today
    try:
        jsonl_files = sorted(SESSIONS_DIR.glob(f"{today}_*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
        if jsonl_files:
            return jsonl_files[0]
    except Exception:
        pass
    
    return None


def extract_messages(jsonl_path):
    """Extract user + assistant messages with timestamps from JSONL."""
    messages = []
    try:
        lines = jsonl_path.read_text(errors='ignore').strip().split('\n')
        for line in lines:
            try:
                obj = json.loads(line)
                # Hermes format: flat structure with role, content, timestamp
                role = obj.get('role')
                if role not in ('user', 'assistant'):
                    continue
                # Skip session_meta and tool roles
                if role == 'tool':
                    continue

                # Timestamp
                ts_raw = obj.get('timestamp', '')
                try:
                    dt = datetime.fromisoformat(ts_raw.replace('Z', '+00:00'))
                    ts = dt.astimezone().strftime('%H:%M:%S')
                    date = dt.astimezone().strftime('%Y-%m-%d')
                except Exception:
                    ts = '??:??:??'
                    date = datetime.now().strftime('%Y-%m-%d')

                # Content
                content = obj.get('content', '')
                if isinstance(content, list):
                    text_parts = []
                    for block in content:
                        if isinstance(block, dict):
                            if block.get('type') == 'text':
                                text_parts.append(block.get('text', ''))
                            elif block.get('type') == 'tool_use':
                                tool = block.get('name', 'tool')
                                text_parts.append(f"[tool: {tool}]")
                    content = '\n'.join(text_parts)
                elif not isinstance(content, str):
                    content = str(content)

                # Clean metadata noise from user messages
                if role == 'user':
                    content = re.sub(r'Conversation info \(untrusted metadata\):.*?^\}\n', '', content, flags=re.DOTALL|re.MULTILINE)
                    content = re.sub(r'Sender \(untrusted metadata\):.*?^\}\n', '', content, flags=re.DOTALL|re.MULTILINE)
                    content = re.sub(r'\[media attached:.*?\]', '[media]', content)
                    content = content.strip()

                if content:
                    messages.append({
                        'role': role,
                        'ts': ts,
                        'date': date,
                        'content': content[:1000]  # truncate very long messages
                    })
            except Exception:
                continue
    except Exception as e:
        print(f"  ⚠️  Error reading JSONL: {e}")
    return messages


def get_last_logged_ts(log_path):
    """Read last logged timestamp from existing log file."""
    if not log_path.exists():
        return None
    try:
        content = log_path.read_text()
        # Find all timestamps like `HH:MM:SS`
        matches = re.findall(r'`(\d{2}:\d{2}:\d{2})`', content)
        return matches[-1] if matches else None
    except Exception:
        return None


def append_new_messages(messages, log_path, date_str, session_file=None):
    """Append only new messages since last logged timestamp."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    last_ts = get_last_logged_ts(log_path)

    # Filter to only new messages
    if last_ts:
        new_messages = []
        seen_last = False
        for msg in messages:
            if msg['ts'] == last_ts:
                seen_last = True
                continue
            if seen_last:
                new_messages.append(msg)
        # Safety: if last_ts not found in messages, append nothing
        if not seen_last:
            new_messages = []
    else:
        # Fresh file — write all
        new_messages = messages

    if not new_messages:
        return log_path, 0

    if not log_path.exists():
        # Create header
        user_count = sum(1 for m in messages if m['role'] == 'user')
        asst_count = sum(1 for m in messages if m['role'] == 'assistant')
        source_info = f"Hermes session ({session_file.name})" if session_file else "Hermes sessions"
        header = '\n'.join([
            f"# Conversation Log: {date_str}",
            f"",
            f"**Source:** {source_info}",
            f"**Messages:** {user_count} user, {asst_count} assistant",
            f"",
            f"---",
            f"",
        ])
        log_path.write_text(header)

    # Append new messages
    lines = []
    for msg in new_messages:
        role_label = "**A.W.**" if msg['role'] == 'user' else "**DoDo**"
        lines.append(f"### {role_label} `{msg['ts']}`")
        lines.append(msg['content'])
        lines.append("")

    with log_path.open('a') as f:
        f.write('\n'.join(lines))

    return log_path, len(new_messages)


def run():
    today = datetime.now().strftime('%Y-%m-%d')
    print(f"\n[session-to-log] {today}")

    session_file = get_today_session_file()
    if not session_file:
        print("  ⚠️  No active session file found")
        return

    print(f"  📄 Session: {session_file.name} ({session_file.stat().st_size // 1024}KB)")

    messages = extract_messages(session_file)
    if not messages:
        print("  ⚠️  No messages extracted")
        return

    log_path = MEMORY_DIR / f"{today}.md"
    log_path, new_count = append_new_messages(messages, log_path, today, session_file)

    if new_count == 0:
        print(f"  ✅ No new messages since last run")
    else:
        print(f"  ✅ Appended {new_count} new messages → memory/{log_path.name}")


if __name__ == "__main__":
    run()
