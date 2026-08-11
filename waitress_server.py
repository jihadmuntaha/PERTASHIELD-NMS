import sys
import logging
from waitress import serve
from app import app
from config import HOST, PORT

if __name__ == "__main__":
    # Setup production Waitress logger
    logger = logging.getLogger('waitress')
    logger.setLevel(logging.INFO)
    
    print("=" * 60)
    print("🏢 ANTIGRAVITY PERTAMINA NETWORK MONITOR - PRODUCTION WSGI SERVER")
    print(f"🚀 Waitress WSGI running on http://{HOST}:{PORT}")
    print("⚡ Environment: Windows Server Production Mode")
    print("=" * 60)
    
    try:
        serve(app, host=HOST, port=PORT, threads=8)
    except Exception as e:
        print(f"[FATAL] Waitress WSGI Server encountered error: {e}", file=sys.stderr)
