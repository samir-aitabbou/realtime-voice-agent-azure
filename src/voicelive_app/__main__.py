"""python -m voicelive_app → start the web server with the host/port from .env."""

import uvicorn

from .config import Settings

if __name__ == "__main__":
    s = Settings.from_env()
    uvicorn.run("voicelive_app.server:app", host=s.host, port=s.port)
