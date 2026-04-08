---
name: hermes-graymatter
description: Persistent memory and FTS5 search for Hermes agents. Index sessions, search with depth labels, and reduce token usage by 75%+.
category: note-taking
version: 1.0.0
author: A.W Wen (aldow3n-a11y)
---

## Trigger Conditions

Use this skill when:
- User asks to search past conversations or sessions
- User wants to recall specific decisions, lessons, or context from history
- You need to find information across multiple past sessions
- User mentions "remember when", "last time we", or references past work
- You want to reduce token usage by searching instead of loading full session files

## Commands

The skill provides these CLI commands via `/HOME/workspace/hermes-graymatter/scripts/`:

### Search
```bash
python3 gm-hermes.py search "<query>"
python3 gm-hermes.py search "<query>" --limit 10
python3 gm-hermes.py search "<query>" --json
```

### Index
```bash
python3 hermes-session-indexer.py              # Incremental (default)
python3 hermes-session-indexer.py --full       # Force reindex
python3 hermes-session-indexer.py --verbose    # Show each file
```

### Status
```bash
python3 gm-hermes.py status
```

### Full Pipeline (Nightly Sync)
```bash
python3 unified-memory-sync.py                              # Run all steps
python3 unified-memory-sync.py --skip-lyt --skip-backup     # Core pipeline
```

## Usage Examples

### Example 1: Search for past decisions
```bash
python3 gm-hermes.py search "decision memory architecture" --limit 5
```

### Example 2: Find specific project context
```bash
python3 gm-hermes.py search "graymatter indexing" --limit 10
```

### Example 3: Get structured results for processing
```bash
python3 gm-hermes.py search "lesson learned" --json
```

## Implementation Notes

### Indexing Strategy
- Run `hermes-session-indexer.py` after each session ends (incremental, ~0ms for unchanged)
- Index includes: assistant messages, user messages, tool calls, memory updates
- Tier classification: T1 (decisions/lessons), T2 (projects), T3 (sessions), T4 (logs)
- Depth labels: D0 (<1h), D1 (<24h), D2 (<7d), D3 (<30d), D4 (30d+)

### Search Behavior
- FTS5 full-text search with ranking
- Results include depth label and tier for relevance assessment
- JSON output available for programmatic processing
- Source filtering: `--source hermes_session` or `--source memory`

### Integration Points
1. **Session end hook**: Call indexer when session completes
2. **Pre-search check**: Run `status` to verify index is current
3. **Fallback**: If index is stale, run incremental index before search

## File Structure

```
/HOME/workspace/hermes-graymatter/
├── README.md
├── SKILL.md
├── setup.sh
└── scripts/
    # Core CLI
    ├── gm-hermes.py              # Main CLI (search, status, sync)
    ├── hermes-session-indexer.py # Session JSONL → FTS5
    ├── memory-indexer.py         # Memory files → FTS5
    ├── gm-index-workspace.py     # Full workspace index
    
    # Nightly Pipeline
    ├── unified-memory-sync.py    # Orchestrates all steps
    ├── session-to-log.py         # JSONL → dated memory files
    ├── midnight-reflection.py    # Extract wisdom from logs
    ├── memory-maintenance.py     # Update MEMORY.md
    ├── daily-aggregator.py       # Push to Obsidian
    ├── lyt-mind-mapper.py        # Update MOCs
    └── knowledge-backup.py       # GitHub backup
```

### Database
- Path: `~/.hermes/context/stats.db`
- Tables: `fts_index` (FTS5), `indexed_files` (tracking)
- Size: ~1MB for 9 sessions, 471 entries

## Pitfalls

1. **Timestamp extraction**: Uses filename (YYYYMMDD_HHMMSS) not JSONL timestamps
2. **Tool outputs**: Only indexed if they contain 'memory', 'decision', or '§'
3. **Incremental logic**: Skips files with unchanged mtime (±0.01s)
4. **DB locking**: SQLite allows concurrent reads, writes are serialized

## Verification

After indexing, verify with:
```bash
python3 gm-hermes.py status
# Should show: entries > 0, indexed_files = session count
```

Test search:
```bash
python3 gm-hermes.py search "memory" --limit 3
# Should return results with depth labels (D0, D1, etc.)
```

## Related Skills

- `session_search` - Built-in Hermes transcript search (uses this skill internally)
- `obsidian` - Read/create notes in Obsidian vault
- `note-taking` - General note management

## Future Enhancements

- [ ] Automatic session-to-log conversion
- [ ] Midnight reflection pipeline
- [ ] Tier-aware search routing
- [ ] Integration with Hermes `memory` tool for auto-indexing updates
