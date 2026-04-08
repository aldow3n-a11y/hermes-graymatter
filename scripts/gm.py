#!/usr/bin/env python3
"""
gm — graymatter CLI v1.0
All-in-one memory management for OpenClaw agents.

Commands:
  gm sync              Run full nightly pipeline (reflect → maintain → index → aggregate → lyt)
  gm search <query>    Search FTS5 index with depth-aware results
  gm index             Incremental index of memory/*.md files
  gm reflect           Run midnight reflection (yesterday by default)
  gm reflect --date YYYY-MM-DD   Reflect on a specific date
  gm status            Show index stats
  gm run <skill> <cmd> Sandboxed skill execution (wraps ctx_run.py)

Usage:
  python3 gm.py sync
  python3 gm.py search "momolily"
  python3 gm.py search "alibaba" --limit 5
  python3 gm.py index
  python3 gm.py reflect
  python3 gm.py reflect --date 2026-03-14
  python3 gm.py status
"""

import argparse
import importlib.util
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
WORKSPACE    = Path("/HOME/.hermes/workspace")
MEMORY_DIR   = HERMES_DIR / "memories"
SCRIPTS_DIR  = WORKSPACE / "scripts"
OPENCLAW_DIR = Path("/HOME/.hermes")
DB_PATH      = HERMES_DIR / "context" / "stats.db"
REFLECT_DIR  = HERMES_DIR / "reflections"
MASTER_MEM   = WORKSPACE / "MEMORY.md"
OBSIDIAN_DIR = WORKSPACE / "lyt-obsidian-vault"


# ── DB helpers ─────────────────────────────────────────────────────────────────
def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS fts_index USING fts5(
            skill, command, content, timestamp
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
    conn.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp     TEXT NOT NULL,
            skill         TEXT NOT NULL,
            command       TEXT NOT NULL,
            intent        TEXT,
            raw_bytes     INTEGER,
            summary_bytes INTEGER,
            savings_pct   REAL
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


# ══════════════════════════════════════════════════════════════════════════════
# CMD: search
# ══════════════════════════════════════════════════════════════════════════════
def cmd_search(query, limit=10, source=None, json_out=False):
    """Search FTS5 index — covers both skill outputs and memory files."""
    if not DB_PATH.exists():
        print("❌ No index found. Run: gm index")
        return

    conn = get_db()
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='fts_index'"
    ).fetchone()
    if not tables:
        print("❌ FTS index table missing. Run: gm index")
        conn.close()
        return

    try:
        if source:
            rows = conn.execute(
                "SELECT skill, command, content, timestamp FROM fts_index "
                "WHERE fts_index MATCH ? AND skill = ? ORDER BY rank LIMIT ?",
                (query, source, limit)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT skill, command, content, timestamp FROM fts_index "
                "WHERE fts_index MATCH ? ORDER BY rank LIMIT ?",
                (query, limit)
            ).fetchall()
    except sqlite3.OperationalError:
        escaped = '"' + query.replace('"', '""') + '"'
        try:
            rows = conn.execute(
                "SELECT skill, command, content, timestamp FROM fts_index "
                "WHERE fts_index MATCH ? ORDER BY rank LIMIT ?",
                (escaped, limit)
            ).fetchall()
        except sqlite3.OperationalError as e:
            print(f"❌ Search error: {e}")
            conn.close()
            return

    conn.close()

    results = []
    for skill, command, content, timestamp in rows:
        try:
            parsed = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            parsed = content
        content_str = json.dumps(parsed) if isinstance(parsed, (dict, list)) else str(parsed)
        if len(content_str) > 800:
            content_str = content_str[:800] + "…"
        results.append({
            "skill": skill,
            "command": command,
            "timestamp": timestamp,
            "depth": compute_depth(timestamp),
            "content": content_str,
        })

    if json_out:
        print(json.dumps({"query": query, "results_count": len(results), "results": results}, indent=2))
        return

    print(f"\n🔍 '{query}' → {len(results)} result(s)\n")
    for i, r in enumerate(results, 1):
        d = r["depth"]
        print(f"[{i}] {r['command']}")
        print(f"     {d['label']} · {d['age']} · skill={r['skill']}")
        preview = r["content"][:200].replace("\n", " ")
        print(f"     {preview}")
        print()


# ══════════════════════════════════════════════════════════════════════════════
# CMD: index
# ══════════════════════════════════════════════════════════════════════════════
def split_sections(content, filepath):
    entries = []
    fname = Path(filepath).name
    sections = re.split(r'\n(?=## )', content)
    for s in sections:
        s = s.strip()
        if len(s) < 30:
            continue
        label = s.split('\n')[0].lstrip('#').strip() or fname
        entries.append((label, s))
    if not entries:
        for i, p in enumerate([p.strip() for p in content.split('\n\n') if len(p.strip()) > 50]):
            entries.append((f"chunk_{i+1}", p))
    return entries

def cmd_index(verbose=False):
    """Incremental FTS5 indexing of memory/*.md files."""
    if not MEMORY_DIR.exists():
        print(f"❌ Memory dir not found: {MEMORY_DIR}")
        return

    conn = get_db()
    files = sorted(f for f in MEMORY_DIR.glob("*.md")
                   if re.match(r'\d{4}-\d{2}-\d{2}', f.name))

    new_c = updated_c = skipped_c = total_entries = 0

    for fp in files:
        fp_str = str(fp)
        mtime = os.path.getmtime(fp_str)
        row = conn.execute(
            "SELECT mtime, entry_count FROM indexed_files WHERE filepath = ?",
            (fp_str,)
        ).fetchone()

        if row and abs(row[0] - mtime) < 0.01:
            skipped_c += 1
            continue

        # Derive timestamp from filename
        m = re.match(r'(\d{4}-\d{2}-\d{2})(?:-(\d{2})(\d{2}))?', fp.stem)
        if m:
            ts = f"{m.group(1)}T{m.group(2) or '00'}:{m.group(3) or '00'}:00Z"
        else:
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        conn.execute("DELETE FROM fts_index WHERE skill='memory' AND command LIKE ?",
                     (f"{fp.name}%",))
        try:
            content = fp.read_text(errors='ignore')
        except Exception:
            continue

        entries = split_sections(content, fp_str)
        for label, text in entries:
            conn.execute(
                "INSERT INTO fts_index (skill, command, content, timestamp) VALUES (?,?,?,?)",
                ("memory", f"{fp.name} | {label}", text, ts)
            )

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            "INSERT OR REPLACE INTO indexed_files (filepath, mtime, indexed_at, entry_count) VALUES (?,?,?,?)",
            (fp_str, mtime, now_iso, len(entries))
        )
        conn.commit()
        total_entries += len(entries)

        if row:
            updated_c += 1
            if verbose: print(f"  🔄 {fp.name} → {len(entries)} entries")
        else:
            new_c += 1
            if verbose: print(f"  ✅ {fp.name} → {len(entries)} entries")

    conn.close()
    print(f"📊 Index: {new_c} new · {updated_c} updated · {skipped_c} skipped · {total_entries} entries written")


# ══════════════════════════════════════════════════════════════════════════════
# CMD: reflect
# ══════════════════════════════════════════════════════════════════════════════
def find_day_logs(date_str):
    files = []
    exact = MEMORY_DIR / f"{date_str}.md"
    if exact.exists():
        files.append(exact)
    files.extend(sorted(MEMORY_DIR.glob(f"{date_str}-*.md")))
    return files

def extract_bullets(content, keywords):
    results = []
    for line in content.split('\n'):
        s = line.strip()
        if any(k in s.lower() for k in keywords) and s.startswith(('-', '*', '+')):
            results.append(s[1:].strip())
    return results

def cmd_reflect(date_str=None):
    """Generate a reflection digest for a given date (default: yesterday)."""
    REFLECT_DIR.mkdir(parents=True, exist_ok=True)
    if not date_str:
        date_str = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

    logs = find_day_logs(date_str)
    if not logs:
        print(f"⚠️  No session files found for {date_str}")
        return

    print(f"📄 {len(logs)} file(s) for {date_str}:")
    for f in logs:
        print(f"   - {f.name} ({f.stat().st_size:,} bytes)")

    combined = ""
    for f in logs:
        combined += f"\n\n--- SESSION: {f.name} ---\n\n" + f.read_text(errors='ignore')

    decisions = extract_bullets(combined, ['decision', 'decided', 'chose', 'going with'])
    lessons   = extract_bullets(combined, ['lesson', 'learned', 'key insight', 'remember'])
    events    = [l.strip()[3:].strip() for l in combined.split('\n')
                 if l.strip().startswith('## ') and len(l.strip()) > 4]

    run_on = datetime.now().strftime('%Y-%m-%d %H:%M')
    digest = f"# Daily Reflection: {date_str} (run on {run_on})\n\n"
    digest += f"## Session Files ({len(logs)})\n"
    for f in logs:
        digest += f"- {f.name} ({f.stat().st_size:,} bytes)\n"

    digest += f"\n## Key Events\n"
    for e in events[:15]:
        digest += f"- {e}\n"
    if not events:
        digest += "- (no section headers)\n"

    digest += f"\n## Decisions Made\n"
    for d in decisions[:10]:
        digest += f"- {d}\n"
    if not decisions:
        digest += "- (none extracted)\n"

    digest += f"\n## Lessons Learned\n"
    for l in lessons[:10]:
        digest += f"- {l}\n"
    if not lessons:
        digest += "- (none extracted)\n"

    digest += f"\n## Stats\n"
    digest += f"- Files: {len(logs)} · Content: {len(combined):,} chars\n"
    digest += f"- Events: {len(events)} · Decisions: {len(decisions)} · Lessons: {len(lessons)}\n"

    out = REFLECT_DIR / f"{date_str}-digest.md"
    out.write_text(digest)
    print(f"✅ Digest → {out.name}")
    return out


# ══════════════════════════════════════════════════════════════════════════════
# CMD: status
# ══════════════════════════════════════════════════════════════════════════════
def cmd_status():
    """Show index stats."""
    if not DB_PATH.exists():
        print("❌ No database found. Run: gm index")
        return

    conn = get_db()

    total_entries = conn.execute("SELECT COUNT(*) FROM fts_index").fetchone()[0]
    memory_entries = conn.execute(
        "SELECT COUNT(*) FROM fts_index WHERE skill='memory'"
    ).fetchone()[0]
    skill_entries = total_entries - memory_entries
    indexed_files = conn.execute("SELECT COUNT(*) FROM indexed_files").fetchone()[0]

    # Depth distribution
    depths = {"D0":0, "D1":0, "D2":0, "D3":0, "D4":0, "?":0}
    rows = conn.execute("SELECT timestamp FROM fts_index WHERE skill='memory'").fetchall()
    for (ts,) in rows:
        d = compute_depth(ts)
        key = f"D{d['level']}" if d['level'] >= 0 else "?"
        depths[key] = depths.get(key, 0) + 1

    conn.close()

    db_size = DB_PATH.stat().st_size / 1024
    print(f"\n📊 graymatter Index Status")
    print(f"{'─'*40}")
    print(f"  Database:       {DB_PATH}")
    print(f"  Size:           {db_size:.1f} KB")
    print(f"  Total entries:  {total_entries:,}")
    print(f"  Memory files:   {memory_entries:,} entries ({indexed_files} files)")
    print(f"  Skill outputs:  {skill_entries:,} entries")
    print(f"\n  Depth distribution (memory):")
    for k, v in depths.items():
        if v > 0:
            bar = "█" * min(30, v // 5 + 1)
            print(f"    {k}: {bar} {v}")

    digests = list(REFLECT_DIR.glob("*-digest.md")) if REFLECT_DIR.exists() else []
    print(f"\n  Reflection digests: {len(digests)}")
    if digests:
        latest = sorted(digests)[-1].name
        print(f"  Latest:           {latest}")


# ══════════════════════════════════════════════════════════════════════════════
# CMD: sync (full pipeline)
# ══════════════════════════════════════════════════════════════════════════════
def run_script(name, path, desc):
    print(f"\n{'─'*50}")
    print(f"▶ {desc}")
    start = time.time()
    try:
        result = subprocess.run(
            ["python3", str(path)],
            cwd=WORKSPACE,
            capture_output=True,
            text=True,
            timeout=180
        )
        elapsed = time.time() - start
        if result.stdout.strip():
            print(result.stdout.strip())
        if result.stderr.strip():
            print("STDERR:", result.stderr.strip()[:300])
        status = "✅" if result.returncode == 0 else "❌"
        print(f"{status} {name} ({elapsed:.1f}s)")
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        print(f"⏱️  {name} timed out")
        return False
    except Exception as e:
        print(f"❌ {name} error: {e}")
        return False

def cmd_sync(skip_lyt=False):
    """Run full nightly memory pipeline."""
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    print(f"🌙 graymatter sync — {ts}")

    results = {}

    # Step 1: Reflect (inline — faster than subprocess)
    print(f"\n{'─'*50}")
    print("▶ Step 1: Midnight Reflection")
    try:
        digest = cmd_reflect()
        results['reflect'] = digest is not None
    except Exception as e:
        print(f"❌ Reflection error: {e}")
        results['reflect'] = False

    # Step 2: Memory Maintenance
    print(f"\n{'─'*50}")
    print("▶ Step 2: Memory Maintenance → MEMORY.md")
    try:
        spec = importlib.util.spec_from_file_location(
            "memory_maintenance", str(SCRIPTS_DIR / "memory-maintenance.py")
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.update_memory()
        results['maintain'] = True
    except Exception as e:
        print(f"❌ Memory maintenance error: {e}")
        results['maintain'] = False

    # Step 3: Index (inline)
    print(f"\n{'─'*50}")
    print("▶ Step 3: Incremental FTS5 Index")
    try:
        cmd_index(verbose=False)
        results['index'] = True
    except Exception as e:
        print(f"❌ Indexer error: {e}")
        results['index'] = False

    # Step 4: Daily Aggregator
    results['aggregate'] = run_script(
        "Daily Aggregator", SCRIPTS_DIR / "daily-aggregator.py",
        "Step 4: Aggregating sessions → Obsidian"
    )

    # Step 5: LYT Mind Mapper
    if not skip_lyt:
        results['lyt'] = run_script(
            "LYT Mind Mapper", SCRIPTS_DIR / "lyt-mind-mapper.py",
            "Step 5: Updating MOCs in Obsidian vault"
        )
    else:
        results['lyt'] = None
        print("\n⏩ Step 5: LYT skipped (--no-lyt)")

    # Summary
    print(f"\n{'═'*50}")
    print("📊 Sync Summary")
    icons = {True: "✅", False: "❌", None: "⏩"}
    labels = {
        'reflect':   "Midnight Reflection",
        'maintain':  "Memory Maintenance",
        'index':     "FTS5 Index",
        'aggregate': "Session Aggregator",
        'lyt':       "LYT Mind Mapper",
    }
    for k, v in results.items():
        print(f"  {icons[v]} {labels[k]}")

    ok = sum(1 for v in results.values() if v is True)
    total = sum(1 for v in results.values() if v is not None)
    print(f"\n  {ok}/{total} steps completed")


# ══════════════════════════════════════════════════════════════════════════════
# CMD: run (skill execution wrapper)
# ══════════════════════════════════════════════════════════════════════════════
def cmd_run(skill, cmd_str, intent=None):
    """Sandboxed skill execution via ctx_run.py."""
    ctx_run = Path(__file__).parent / "ctx_run.py"
    if not ctx_run.exists():
        print(f"❌ ctx_run.py not found at {ctx_run}")
        return

    args = ["python3", str(ctx_run), "--skill", skill, "--cmd", cmd_str]
    if intent:
        args += ["--intent", intent]

    result = subprocess.run(args, capture_output=True, text=True)
    print(result.stdout)
    if result.stderr:
        print(result.stderr, file=sys.stderr)


# ══════════════════════════════════════════════════════════════════════════════
# CLI entry point
# ══════════════════════════════════════════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser(
        prog="gm",
        description="graymatter — All-in-one memory management for OpenClaw agents",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  gm sync                        Run full nightly pipeline
  gm sync --no-lyt               Skip LYT mind mapping step
  gm search "momolily"           Search all indexed memory
  gm search "alibaba" --limit 3  Limit to 3 results
  gm search "koda" --json        Output raw JSON
  gm index                       Recheck and index new/changed files
  gm index --verbose             Show each file processed
  gm reflect                     Reflect on yesterday
  gm reflect --date 2026-03-14   Reflect on a specific date
  gm status                      Show index stats and depth distribution
  gm run my-skill "dashboard"    Run a skill with token saving
        """
    )
    sub = parser.add_subparsers(dest="command")

    # sync
    p_sync = sub.add_parser("sync", help="Run full nightly memory pipeline")
    p_sync.add_argument("--no-lyt", action="store_true", help="Skip LYT mind mapping")

    # search
    p_search = sub.add_parser("search", help="Search FTS5 index with depth-aware results")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("--limit", type=int, default=10)
    p_search.add_argument("--source", help="Filter by skill name (e.g. 'memory')")
    p_search.add_argument("--json", action="store_true", dest="json_out")

    # index
    p_index = sub.add_parser("index", help="Incremental FTS5 indexing of memory files")
    p_index.add_argument("--verbose", "-v", action="store_true")

    # reflect
    p_reflect = sub.add_parser("reflect", help="Generate daily reflection digest")
    p_reflect.add_argument("--date", help="Date to reflect on (YYYY-MM-DD, default: yesterday)")

    # status
    sub.add_parser("status", help="Show index stats and depth distribution")

    # run
    p_run = sub.add_parser("run", help="Sandboxed skill execution")
    p_run.add_argument("skill", help="Skill name")
    p_run.add_argument("cmd", help="Command to run")
    p_run.add_argument("--intent", help="Intent filter")

    args = parser.parse_args()

    if args.command == "sync":
        cmd_sync(skip_lyt=args.no_lyt)
    elif args.command == "search":
        cmd_search(args.query, args.limit, args.source, args.json_out)
    elif args.command == "index":
        cmd_index(verbose=args.verbose)
    elif args.command == "reflect":
        cmd_reflect(args.date)
    elif args.command == "status":
        cmd_status()
    elif args.command == "run":
        cmd_run(args.skill, args.cmd, getattr(args, 'intent', None))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
