"""The ASGI app for uvicorn, built from the environment: uvicorn dast_lab.server:app"""

from .app import create_app

app = create_app()
