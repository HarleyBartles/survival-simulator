# Survival simulator

The hotel simulation is under development. The current application contains the initial Django and React foundation.

Run `docker compose up -d` to start the dedicated MySQL instance on localhost port 33316. From the repository root, create a virtual environment with `python -m venv .venv` and install the backend with `.venv\Scripts\python -m pip install -r backend\requirements.lock`. From `backend`, run `..\.venv\Scripts\python manage.py migrate` and `..\.venv\Scripts\python manage.py runserver 127.0.0.1:8000`. In another terminal, run `npm ci` and `npm run dev` from `frontend`. Visit the URL printed by Vite.

The default database credentials are for local development. `.env.example` documents configuration; set environment variables for Django separately if overriding them. `docker compose down` stops the database and retains its volume.

The Jev adapter supports OpenRouter and TypeSafe System One. Supply `OPENROUTER_API_KEY` for OpenRouter or `TYPESAFE_API_KEY` for TypeSafe in the worker's environment. Never commit keys. Jev receives the decision context and offered choices, so those inputs leave the local machine. A worker and run interface are still under development.
