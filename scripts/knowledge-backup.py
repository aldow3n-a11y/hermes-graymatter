#!/usr/bin/env python3
"""
Knowledge Backup v1.0
Pushes Obsidian vault to private GitHub repo for online backup.
Runs as final step of unified-memory-sync.
"""

import subprocess
from pathlib import Path
from datetime import datetime

# --- Configuration ---
VAULT_DIR = Path("/HOME/workspace/lyt-obsidian-vault")
MEMORY_DIR = Path("/HOME/.hermes/memories")

def run_git_command(args, cwd=VAULT_DIR, check=True):
    """Run a git command and return result"""
    try:
        result = subprocess.run(
            ["git"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=60
        )
        if check and result.returncode != 0:
            print(f"  ⚠️  Git warning: {result.stderr.strip()}")
        return result
    except Exception as e:
        print(f"  ❌ Git error: {e}")
        return None

def backup_knowledge():
    """Backup Obsidian vault to GitHub"""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    date_str = datetime.now().strftime('%Y-%m-%d')
    
    print(f"\n{'='*60}")
    print(f"🔄 Running: Knowledge Backup")
    print(f"{'='*60}")
    
    # Check if git repo exists
    if not (VAULT_DIR / ".git").exists():
        print("  ❌ Not a git repository. Run git init first.")
        return False
    
    # Check remote
    result = run_git_command(["remote", "-v"], check=False)
    if not result or "origin" not in result.stdout:
        print("  ❌ No remote configured. Add origin first.")
        return False
    
    # Sync memory files to vault (copy latest)
    print(f"  📁 Syncing memory files...")
    sync_memory_files()
    
    # Add all changes
    print(f"  📦 Adding changes...")
    run_git_command(["add", "."], check=False)
    
    # Check if there are changes to commit
    status = run_git_command(["status", "--porcelain"], check=False)
    if not status or not status.stdout.strip():
        print(f"  ✅ No changes to backup (already up to date)")
        # Still push to ensure remote is synced
    else:
        # Commit with timestamp
        commit_msg = f"Backup: {date_str} - Daily knowledge sync"
        print(f"  💾 Committing: {commit_msg}")
        run_git_command(["commit", "-m", commit_msg], check=False)
    
    # Push to GitHub
    print(f"  🚀 Pushing to GitHub...")
    push_result = run_git_command(["push", "origin", "main"], check=False)
    
    if push_result and push_result.returncode == 0:
        print(f"  ✅ Backup completed: {timestamp}")
        return True
    else:
        print(f"  ⚠️  Push may have failed, but backup is local")
        return True  # Local backup still exists

def sync_memory_files():
    """Copy recent memory files to vault for backup"""
    import shutil
    
    # Create backup directory in vault
    backup_dir = VAULT_DIR / "_memory_backup"
    backup_dir.mkdir(exist_ok=True)
    
    # Copy MASTER memory files (MEMORY.md, USER.md)
    master_memory = MEMORY_DIR / "MEMORY.md"
    user_profile = MEMORY_DIR / "USER.md"
    if master_memory.exists():
        shutil.copy2(master_memory, backup_dir / "MEMORY.md")
        print(f"    ✓ Synced MEMORY.md")
    if user_profile.exists():
        shutil.copy2(user_profile, backup_dir / "USER.md")
        print(f"    ✓ Synced USER.md")
    
    # Copy recent memory files (last 7 days)
    for i in range(7):
        date = (datetime.now() - __import__('datetime').timedelta(days=i)).strftime('%Y-%m-%d')
        
        # Copy daily memory file
        memory_file = MEMORY_DIR / f"{date}.md"
        if memory_file.exists():
            shutil.copy2(memory_file, backup_dir / f"{date}.md")
        
        # Copy reflection digest
        digest_file = MEMORY_DIR / "daily-reflections" / f"{date}-digest.md"
        if digest_file.exists():
            digest_dir = backup_dir / "daily-reflections"
            digest_dir.mkdir(exist_ok=True)
            shutil.copy2(digest_file, digest_dir / f"{date}-digest.md")
    
    print(f"    Synced recent memory files to _memory_backup/")

if __name__ == "__main__":
    success = backup_knowledge()
    exit(0 if success else 1)
