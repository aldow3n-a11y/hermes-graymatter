#!/usr/bin/env python3
"""
LYT Mind Mapper v1.0
Analyzes Obsidian vault and auto-generates MOCs, connections, and classifications.
Runs as part of unified-memory-sync.
"""

import re
import json
import argparse
from pathlib import Path
from datetime import datetime
from collections import defaultdict

# Default vault path (can be overridden via --vault)
DEFAULT_VAULT_PATH = Path("/HOME/workspace/lyt-obsidian-vault")

# Topic keywords → MOC mapping
TOPIC_PATTERNS = {
    "AI": ["claude", "openai", "gpt", "llm", "agent", "mcp", "gemini", "codex", "ai ", "artificial intelligence"],
    "PKM": ["obsidian", "lyt", "zettelkasten", "para", "note", "knowledge", "moc", "map of content"],
    "Business": ["homu", "woocommerce", "shop", "e-commerce", "vps", "nginx", "business", "revenue"],
    "Trading": ["trade", "trading", "market", "stock", "crypto", "position", "risk", "portfolio"],
    "Robot": ["esp32", "arduino", "robot", "koda", "hardware", "sensor", "actuator", "iot"]
}

MOC_THRESHOLD = 3  # Notes needed before suggesting MOC

def extract_tags_and_links(content):
    """Extract #tags and [[links]] from content"""
    tags = re.findall(r'#(\w+)', content)
    links = re.findall(r'\[\[([^\]]+)\]\]', content)
    return tags, links

def classify_note_type(content):
    """Classify note into LYT 5 types based on content patterns"""
    content_lower = content.lower()
    
    # Question pattern
    if re.search(r'^(what|how|why|when|where|who|is|are|can|should)\s', content_lower, re.I) or '?' in content[:100]:
        return "Question"
    
    # Quote pattern
    if '"' in content and len(re.findall(r'"', content)) >= 2:
        return "Quote"
    
    # Person pattern
    if re.search(r'\b[A-Z][a-z]+ [A-Z][a-z]+\b', content[:200]) and "is a" in content_lower[:200]:
        return "Person"
    
    # Statement pattern (opinion/insight)
    statement_markers = ["i think", "i believe", "my insight", "lesson learned", "realization", "conclusion"]
    if any(marker in content_lower for marker in statement_markers):
        return "Statement"
    
    # Default to Thing (concept/tool/framework)
    return "Thing"

def detect_topics(content):
    """Detect which topics a note belongs to"""
    content_lower = content.lower()
    topics = []
    
    for topic, keywords in TOPIC_PATTERNS.items():
        if any(kw in content_lower for kw in keywords):
            topics.append(topic)
    
    return topics

def scan_notes():
    """Scan all notes in the vault"""
    notes = []
    
    # Scan Journal (daily notes)
    for f in JOURNAL_PATH.glob("*.md"):
        content = f.read_text()
        notes.append({
            "path": f,
            "name": f.stem,
            "content": content,
            "source": "journal"
        })
    
    # Scan Atlas/Notes (knowledge cards)
    for f in NOTES_PATH.glob("*.md"):
        content = f.read_text()
        notes.append({
            "path": f,
            "name": f.stem,
            "content": content,
            "source": "notes"
        })
    
    return notes

def analyze_for_mocs(notes):
    """Analyze notes and suggest MOC updates"""
    topic_notes = defaultdict(list)
    
    for note in notes:
        topics = detect_topics(note["content"])
        note_type = classify_note_type(note["content"])
        
        for topic in topics:
            topic_notes[topic].append({
                "name": note["name"],
                "type": note_type,
                "preview": note["content"][:100].replace('\n', ' ')
            })
    
    return topic_notes

def update_moc(topic, notes):
    """Update or create an MOC with new notes"""
    moc_file = MAPS_PATH / f"{topic} MOC.md"
    
    if not moc_file.exists():
        print(f"⚠️ MOC file not found: {moc_file}")
        return
    
    content = moc_file.read_text()
    
    # Check if notes are already linked
    new_links = []
    for note in notes:
        link_pattern = f"[[{note['name']}]]"
        if link_pattern not in content:
            new_links.append(f"- [[{note['name']}]] — {note['type']}")
    
    if new_links:
        # Add to Related Notes section or create it
        if "## Related Notes" not in content:
            content += "\n\n## Related Notes\n\n"
        
        # Insert new links before the last updated line
        lines = content.split('\n')
        updated_idx = None
        for i, line in enumerate(lines):
            if "*Last updated:" in line:
                updated_idx = i
                break
        
        if updated_idx:
            lines.insert(updated_idx, "")
            for link in new_links:
                lines.insert(updated_idx, link)
        
        # Update timestamp
        content = '\n'.join(lines)
        content = re.sub(
            r'\*Last updated:.*\*',
            f"*Last updated: {datetime.now().strftime('%Y-%m-%d')}*",
            content
        )
        
        moc_file.write_text(content)
        print(f"✅ Updated {topic} MOC with {len(new_links)} new links")
    else:
        print(f"✓ {topic} MOC already up to date")

def suggest_new_mocs(topic_notes):
    """Suggest new MOCs for topics with many unmapped notes"""
    existing_mocs = {f.stem.replace(" MOC", "") for f in MAPS_PATH.glob("* MOC.md")}
    
    suggestions = []
    for topic, notes in topic_notes.items():
        if topic not in existing_mocs and len(notes) >= MOC_THRESHOLD:
            suggestions.append({
                "topic": topic,
                "note_count": len(notes),
                "examples": [n["name"] for n in notes[:3]]
            })
    
    return suggestions

def generate_daily_insights(notes):
    """Generate insights from today's notes"""
    insights = []
    
    # Count note types
    type_counts = defaultdict(int)
    for note in notes:
        note_type = classify_note_type(note["content"])
        type_counts[note_type] += 1
    
    # Find cross-topic connections
    topic_pairs = defaultdict(int)
    for note in notes:
        topics = detect_topics(note["content"])
        for i, t1 in enumerate(topics):
            for t2 in topics[i+1:]:
                pair = tuple(sorted([t1, t2]))
                topic_pairs[pair] += 1
    
    insights.append(f"📊 **Note Types Today**: {dict(type_counts)}")
    
    if topic_pairs:
        top_connections = sorted(topic_pairs.items(), key=lambda x: x[1], reverse=True)[:3]
        insights.append("🔗 **Cross-Topic Connections**:")
        for (t1, t2), count in top_connections:
            insights.append(f"   - {t1} ↔ {t2}: {count} notes")
    
    return insights

def main():
    parser = argparse.ArgumentParser(description="LYT Mind Mapper - Auto-organize Obsidian vault")
    parser.add_argument("--vault", type=Path, default=DEFAULT_VAULT_PATH,
                        help="Path to Obsidian vault (default: ~/workspace/lyt-obsidian-vault)")
    parser.add_argument("--threshold", type=int, default=MOC_THRESHOLD,
                        help=f"Notes needed before suggesting new MOC (default: {MOC_THRESHOLD})")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show what would change without modifying files")
    
    args = parser.parse_args()
    
    # Set global paths based on arguments
    global VAULT_PATH, MAPS_PATH, NOTES_PATH, JOURNAL_PATH
    VAULT_PATH = Path(args.vault).expanduser()
    MAPS_PATH = VAULT_PATH / "Atlas" / "Maps"
    NOTES_PATH = VAULT_PATH / "Atlas" / "Notes"
    JOURNAL_PATH = VAULT_PATH / "Calendar" / "Journal"
    
    print(f"🧠 LYT Mind Mapper - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"📁 Vault: {VAULT_PATH}")
    print("=" * 60)
    
    # Ensure directories exist
    NOTES_PATH.mkdir(parents=True, exist_ok=True)
    
    # Scan all notes
    print("\n📁 Scanning vault...")
    notes = scan_notes()
    print(f"   Found {len(notes)} notes")
    
    # Analyze for MOCs
    print("\n🗺️ Analyzing topics...")
    topic_notes = analyze_for_mocs(notes)
    
    for topic, notes_list in topic_notes.items():
        print(f"   {topic}: {len(notes_list)} notes")
    
    # Update existing MOCs
    print("\n📝 Updating MOCs...")
    for topic in TOPIC_PATTERNS.keys():
        if topic in topic_notes:
            if args.dry_run:
                print(f"   Would update {topic} MOC with {len(topic_notes[topic])} notes")
            else:
                update_moc(topic, topic_notes[topic])
    
    # Suggest new MOCs
    print("\n💡 Suggesting new MOCs...")
    suggestions = suggest_new_mocs(topic_notes)
    if suggestions:
        for sug in suggestions:
            print(f"   Consider creating '{sug['topic']} MOC' ({sug['note_count']} notes)")
            print(f"      Examples: {', '.join(sug['examples'])}")
    else:
        print("   No new MOC suggestions")
    
    # Generate insights
    print("\n📈 Daily Insights...")
    insights = generate_daily_insights(notes)
    for insight in insights:
        print(f"   {insight}")
    
    print("\n✅ LYT Mind Mapping complete!")

if __name__ == "__main__":
    main()
