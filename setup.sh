#!/bin/bash
# hermes-graymatter setup script
# Adds convenient aliases and verifies installation

SCRIPTS_DIR="/HOME/workspace/hermes-graymatter/scripts"

echo "🔧 Setting up hermes-graymatter aliases..."

# Add aliases to .bashrc if not already present
if ! grep -q "alias gm=" ~/.bashrc 2>/dev/null; then
    cat >> ~/.bashrc << 'EOF'

# hermes-graymatter aliases
alias gm='python3 /HOME/workspace/hermes-graymatter/scripts/gm-hermes.py'
alias gm-index='python3 /HOME/workspace/hermes-graymatter/scripts/hermes-session-indexer.py'
alias gm-search='python3 /HOME/workspace/hermes-graymatter/scripts/gm-hermes.py search'
alias gm-status='python3 /HOME/workspace/hermes-graymatter/scripts/gm-hermes.py status'
EOF
    echo "✅ Aliases added to ~/.bashrc"
else
    echo "⏭️  Aliases already exist in ~/.bashrc"
fi

# Source .bashrc for current session
source ~/.bashrc 2>/dev/null || true

echo ""
echo "📦 Verifying installation..."
python3 "$SCRIPTS_DIR/gm-hermes.py" status

echo ""
echo "✅ Setup complete!"
echo ""
echo "Available commands:"
echo "  gm search \"<query>\"     Search sessions and memories"
echo "  gm index                  Run incremental indexing"
echo "  gm status                 Show index statistics"
echo "  gm sync                   Run full sync pipeline"
echo ""
echo "Or use the full paths:"
echo "  python3 $SCRIPTS_DIR/gm-hermes.py search \"<query>\""
