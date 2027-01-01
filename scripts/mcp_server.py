"""Lance le serveur MCP de maintenance (simulé) : http://127.0.0.1:23000/mcp (Streamable HTTP).

    set MAINTIDOC_SECRET=...        (Windows)   |   export MAINTIDOC_SECRET=...   (Linux/macOS)
    python scripts/mcp_server.py

Pour l'explorer : npx @modelcontextprotocol/inspector  (URL http://127.0.0.1:23000/mcp ;
ajouter l'en-tête Authorization: Bearer <jeton> donné par python scripts/demo_etape3.py --jeton u-resp).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintidoc.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
