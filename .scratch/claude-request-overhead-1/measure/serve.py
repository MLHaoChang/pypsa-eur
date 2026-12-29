"""
Start the API of the current checkout: python serve.py <port>.

Run it from pypsa-gui/backend, with DATABASE_URL, SECRET_KEY,
PYPSAGUI_APP_DATA_DIR and PYTHONPATH=<checkout>/pypsa-gui/backend:<checkout> set.
"""

import sys

import uvicorn

if __name__ == "__main__":
    uvicorn.run("main:app", port=int(sys.argv[1]), log_level="warning")
