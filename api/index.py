"""Vercel starts here. The website itself is in site/, the server in lead_agent/web.py."""
from lead_agent.web import create_app

app = create_app()
