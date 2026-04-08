# 🧠 Hermes graymatter

**Installation package for Hermes Agent persistent memory system**

This repo contains the scripts and setup files for installing graymatter — a local-first memory system that gives Hermes Agent long-term recall without bloating context windows.

---

## What This Repo Is

| Contains | Does NOT Contain |
|----------|------------------|
| ✅ Installation scripts | ❌ Your memory data |
| ✅ Setup automation | ❌ Session logs |
| ✅ CLI tools (`gm`, `gm-search`) | ❌ Indexed content |
| ✅ Cron job templates | ❌ Obsidian notes |
| ✅ Pipeline orchestrators | ❌ Database files |

**Your data lives here:**
- `~/.hermes/memories/` — Memory files
- `~/.hermes/sessions/` — Session transcripts
- `~/.hermes/context/stats.db` — FTS5 index
- `/HOME/workspace/lyt-obsidian-vault/` — Obsidian backup

---

## Quick Install

```bash
# Clone the repo
git clone https://github.com/aldow3n-a11y/hermes-graymatter.git
cd hermes-graymatter

# Run setup (adds aliases to ~/.bashrc)
./setup.sh

# Reload shell
source ~/.bashrc
```

### Verify

```bash
gm status
gm search "memory architecture"
```

---

## What Gets Installed

### CLI Aliases (`~/.bashrc`)

| Alias | Command | Purpose |
|-------|---------|---------|
| `gm` | `python3 gm-hermes.py` | Main CLI |
| `gm-search` | `gm search` | Search index |
| `gm-index` | `gm index` | Incremental index |
| `gm-status` | `gm status` | Show stats |

### Cron Jobs

| Schedule | Job | Purpose |
|----------|-----|---------|
| Hourly (`0 * * * *`) | `hermes-hourly-index` | Index new sessions |
| Daily (`0 2 * * *`) | `hermes-unified-memory-sync-full` | 7-step pipeline |

### Scripts (Installed to `~/.hermes/scripts/`)

**Core:**
- `gm-hermes.py` — Main CLI (search, status, sync)
- `hermes-session-indexer.py` — Session JSONL → FTS5
- `memory-indexer.py` — Memory files → FTS5
- `gm-index-workspace.py` — Full workspace index

**Nightly Pipeline:**
- `unified-memory-sync.py` — Orchestrates all 7 steps
- `session-to-log.py` — JSONL → dated memory files
- `midnight-reflection.py` — Extract decisions/lessons
- `memory-maintenance.py` — Update MEMORY.md
- `daily-aggregator.py` — Push to Obsidian Calendar
- `lyt-mind-mapper.py` — Update Atlas MOCs
- `knowledge-backup.py` — GitHub backup

---

## The 7-Step Nightly Pipeline

Runs at 2am via cron. Also available via `gm sync`:

```
1. session-to-log      → Convert JSONL → dated markdown
2. midnight-reflection → Extract decisions, lessons, projects
3. memory-maintenance  → Curate MEMORY.md
4. hermes-session-indexer → FTS5 indexing (incremental)
5. daily-aggregator    → Obsidian Calendar/
6. lyt-mind-mapper     → Obsidian Atlas/ MOCs
7. knowledge-backup    → GitHub push
```

### Manual Run

```bash
# Full pipeline
gm sync

# Core only (skip LYT + backup)
gm sync --skip-lyt --skip-backup
```

---

## CLI Commands

### Search

```bash
# Basic search
gm search "query"

# Limit results
gm search "query" --limit 5

# Filter by source
gm search "query" --source hermes_session

# JSON output
gm search "query" --json
```

### Index

```bash
# Incremental (fast, ~0ms on unchanged)
gm index

# Full reindex
gm index --full

# Verbose
gm index --verbose
```

### Status

```bash
gm status
```

### Sync

```bash
# Run all 7 steps
gm sync

# Skip optional steps
gm sync --skip-lyt --skip-backup
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    HERMES GRAYMATTER                            │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  📥 INPUT                                                       │
│     ~/.hermes/sessions/*.jsonl                                  │
│                                                                 │
│  ⚡ PROCESS (Nightly 2am + Hourly Index)                       │
│     7-step pipeline (see above)                                 │
│                                                                 │
│  💾 STORAGE (2 copies each)                                    │
│     Primary:   ~/.hermes/memories/                              │
│     Backup:    /HOME/workspace/lyt-obsidian-vault/_memory_backup/
│                + GitHub remote (aldow3n-a11y/lyt-obsidian-vault) │
│                                                                 │
│  🔍 QUERY                                                       │
│     CLI: gm search "<query>" (~10ms FTS5)                      │
│     Skill: obsidian (vault browsing)                           │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## Data Model

### Tiers (Priority)

| Tier | Name | Description |
|------|------|-------------|
| T1 | Critical | Decisions, lessons, corrections |
| T2 | Projects | Active projects, priorities |
| T3 | Sessions | Workflows, conversations |
| T4 | Logs | Raw tool outputs, transcripts |

### Depth (Freshness)

| Depth | Age | Use Case |
|-------|-----|----------|
| D0 | <1 hour | Active session context |
| D1 | <24 hours | Recent work |
| D2 | <7 days | Weekly review |
| D3 | <30 days | Monthly patterns |
| D4 | 30d+ | Historical reference |

---

## File Structure

```
hermes-graymatter/          ← THIS REPO (installation files)
├── README.md               ← You are here
├── SKILL.md                ← Hermes skill documentation
├── setup.sh                ← Installation script
├── docs/                   ← Documentation
├── examples/               ← Example outputs
└── scripts/                ← All Python scripts
    ├── gm-hermes.py
    ├── hermes-session-indexer.py
    ├── memory-indexer.py
    ├── gm-index-workspace.py
    ├── unified-memory-sync.py
    ├── session-to-log.py
    ├── midnight-reflection.py
    ├── memory-maintenance.py
    ├── daily-aggregator.py
    ├── lyt-mind-mapper.py
    └── knowledge-backup.py

~/.hermes/                  ← YOUR DATA (symlinked to /HOME/.hermes)
├── memories/               ← Dated memory files
├── sessions/               ← JSONL transcripts
├── context/stats.db        ← FTS5 index
├── reflections/            ← Synthesized digests
└── scripts/                ← Installed scripts (symlinked)

/HOME/workspace/lyt-obsidian-vault/  ← OBSIDIAN BACKUP
├── Calendar/               ← Daily notes
├── Atlas/                  ← MOCs
├── Templates/              ← Note templates
└── _memory_backup/         ← Memory file backup
```

---

## Updating

```bash
cd /HOME/workspace/hermes-graymatter
git pull
./setup.sh  # Re-apply aliases if needed
source ~/.bashrc
```

---

## Troubleshooting

### Search returns no results

```bash
# Rebuild index
gm index --full

# Check status
gm status
```

### Pipeline step fails

```bash
# Run individual step
python3 scripts/session-to-log.py
python3 scripts/midnight-reflection.py
python3 scripts/knowledge-backup.py
```

### GitHub push fails

```bash
cd /HOME/workspace/lyt-obsidian-vault
git remote -v
git push origin main
```

---

## License

MIT

---

## Acknowledgments

- Inspired by [MemPalace](https://github.com/milla-jovovich/mempalace) — highest-scoring AI memory system (96.6% LongMemEval)
- Built for [Hermes Agent](https://github.com/hermes-agent/hermes) — CLI agent with persistent memory
- Integrates with [Obsidian](https://obsidian.md) — LYT (Linking Your Thinking) vault

---

**Made with ❤️ by A.W Wen ([@aldow3n-a11y](https://github.com/aldow3n-a11y))**
