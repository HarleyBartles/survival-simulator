# Survival simulator

Run a seven-day hotel outbreak simulation with individual decisions, a timeline, an announcement intervention and replayable forks. The default scenario has 100 people and one infected guest.

## Local setup

The examples use PowerShell on Windows and Python 3.12.

1. Run `docker compose up -d` from the repository root. The dedicated MySQL instance listens on `127.0.0.1:33316` and keeps its data in a Docker volume.
2. Run `python -m venv .venv` and `.venv\Scripts\python -m pip install -r backend\requirements.lock`.
3. From `backend`, run `..\.venv\Scripts\python manage.py migrate`, then `..\.venv\Scripts\python manage.py runserver 127.0.0.1:8000`.
4. In a second terminal, set a Jev API key in the environment and run `..\.venv\Scripts\python manage.py simulation_worker` from `backend`.
5. In a third terminal, run `npm ci` and `npm run dev` from `frontend`. Open the URL printed by Vite.

The default database credentials are for local development. `.env.example` documents configuration; Compose reads a root `.env` file, but Django and the worker read their process environment. Set matching environment variables in each terminal if overriding defaults. `docker compose down` stops the database and retains its volume.

## Jev and runs

The default route is OpenRouter. Set `OPENROUTER_API_KEY` in the worker terminal. To use TypeSafe instead, set `JEV_ROUTE=typesafe` and `TYPESAFE_API_KEY`. `JEV_MODEL` can override the default model for the selected route. Never commit keys. Jev receives each decision's person context and offered choices, so those inputs leave the local machine. Provider usage is recorded when returned; actual cost depends on the selected provider and model.

Create a run with a seed, start it, and leave the worker running. You can inspect a person or timeline while it advances. Pause takes effect at a completed decision boundary; once paused, send an announcement if the system has power. A failed decision pauses the run with a reason; Retry keeps already saved sibling answers. Fork from a committed moment to replay the saved history without new Jev calls and continue separately. A fork does not include interventions made after the chosen moment.

## Intentions and travel

New runs use simulation version 2. A seeded initial intention gives each person a broad goal, such as rest, food and water, companionship, road information, safety, help or leaving. Jev chooses from structured options based on that person's profile, known places, perceived events and prior attempts. The simulation applies access, infection, resource and travel rules deterministically. People can wait, change focus, abandon an intention, or retain and resume one interrupted goal.

Travel follows the person-specific known hotel graph. A person stays in the origin room until the recorded arrival time; corridors and stairs are locations. The worker commits timed travel and activity boundaries without asking Jev at each doorway. Phaser playback uses recorded checkpoints and intervals to animate travel and show a person's current intention, activity, attempts and relationships. The map is an illustration of the modeled layout, not a source of simulation rules.

Existing version-1 runs keep their stored state and continue using their version-1 transition rules. New runs use version 2. Replay, intervention and fork dispatch from the recorded version; an unknown version or inconsistent history is rejected without rewriting the run.

## Checks

The MySQL test database is separate from the application database. A fresh Compose volume creates `test_survival` and grants the local application user access to it. From `backend`, run `..\.venv\Scripts\python -m pytest -q`; from `frontend`, run `npm test -- --run` and `npm run build`. Pytest reuses the test database. End-to-end tests use scripted providers and bounded scenarios; they do not make paid Jev calls.

## Phaser reference

The frontend's pinned Phaser package includes its own agent skills under `frontend/node_modules/phaser/skills/` after `npm ci`. For map changes, consult the relevant upstream skills such as `scenes`, `graphics-and-shapes`, `input-keyboard-mouse-touch`, and `tweens`; these are supplied by the installed Phaser version. The [upstream skill collection](https://github.com/phaserjs/phaser/tree/master/skills) documents the full set.
