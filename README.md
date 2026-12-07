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

Create a run with a seed, start it, and leave the worker running. Start the API and worker from the same backend checkout. Both use the same registered snapshot rules to select the current version; the worker heartbeat reports that registry, and the UI identifies an old-checkout worker before a new run can be created. No version number needs to be copied into a separate worker setting. Start, resume and retry are disabled or rejected while the worker is offline; an in-flight pause or stop remains pending until the worker can finish its decision batch. A failed decision pauses the run with a reason; Retry keeps already saved sibling answers. Fork from a committed moment to replay the saved history without new Jev calls and continue separately. A fork does not include interventions made after the chosen moment.

For each new v5 decision, the worker keeps a compact envelope with identity, current location, clock, immediate reasons, concerns, legal choices and the `hotel-person-state-v2` decision contract. The contract defines normalized person values and their deterministic effects, including run-specific urgent and fatal need thresholds. Stable 1-to-10 traits map to `[0,1]`; panic maps from its 0-to-100 engine meter; hunger and thirst map to their fatal thresholds; fatigue maps to its travel slowdown threshold. The engine retains its native values. Age stays in years, time in seconds and counts remain integers; the inert stress placeholder is omitted. The worker turns the rest of that person's visible profile, needs, relationships, knowledge, activities, attempts and history into candidate facts structurally, without a hand-written relevance switch. Jev's `Score` call rates every candidate against the fixed decision envelope, which contains the rules contract; the worker then sends the highest-rated 20 (or all, when fewer exist) to the regular `Choice` call with that same contract. Ranking evidence and the exact context used are saved with the decision, so replay does not call Jev again. A rating failure pauses the decision instead of silently substituting a code-defined relevance order.

The offline batching evaluation is opt-in and never changes a run. Export selected frozen decision inputs to a local path:

```powershell
..\.venv\Scripts\python manage.py export_batching_dataset --run-id <run-id> --output Z:\_agent-scratch\survival-simulator\jev-eval\dataset.json
```

Plan a seeded sample first. The dry run makes no provider calls; `--max-boundaries` bounds planning and is recorded in `plan.json`. Add `--factorial-ablation` to sample one matched two-person event group per boundary and compare individual/grouped Score and Choice in all four combinations:

```powershell
..\.venv\Scripts\python manage.py evaluate_jev_batching --dataset Z:\_agent-scratch\survival-simulator\jev-eval\dataset.json --output-dir Z:\_agent-scratch\survival-simulator\jev-eval\dry-run --model <explicit-model-id> --seed 17 --group-size 2 --repeats 2 --max-boundaries 3 --factorial-ablation --input-price-per-million <current-input-price> --output-price-per-million <current-output-price>
```

Only add `--paid` after reviewing the plan and its call and estimated-cost totals. Paid mode requires explicit provider-call and USD ceilings plus current input/output prices; it refuses the full plan before contacting Jev if either ceiling would be exceeded. Results include sanitized requests, responses, timings and usage. Keep datasets and outputs outside Git because frozen requests contain personal simulation context. Generate a report with `manage.py report_jev_batching --trials <results.jsonl> --dataset <dataset.json> --output-dir <new-report-directory>`; incomplete coverage, mismatched models or unavailable cost can make its numeric quality result inconclusive. Perspective review is reported separately and remains required before any adoption; trial rows cannot mark those controlled outputs as reviewed. Live individual context ranking is capped at eight Score packets per decision; a larger request is surfaced as a context-limit decision failure before any Score calls. Grouped calls remain evaluation-only and are not enabled by the worker.

The current four-way evaluation found grouped Choice to be the largest source of choice divergence. The factorial model estimates a smaller grouped-Score effect, but the standalone grouped-Score comparison is inconclusive against repeat variability. The quality gate failed for grouped Choice, so keep batching disabled. See the execution results and limits in `.agents/plans/people-routines-history/02-jev-batching-prototype.md`. The raw dataset, paid responses and report remain in the local scratch folder recorded there.

## Intentions and travel

New runs use the single current simulation version (version 5), which reuses the version-4 hotel mechanics and changes the frozen Jev person-state contract. The hotel clock begins at Day 1, 18:00 while mechanics continue to use elapsed seconds. A seeded initial intention gives each person a broad goal, such as rest, food and water, companionship, road information, safety, help or leaving. Jev chooses from structured options based on that person's profile, known places, perceived events, personal concerns, history and prior attempts. The simulation applies access, infection, resource and travel rules deterministically. A new goal gets an approach choice before same-time replacement; abandoning an established goal enters 10 minutes of ordinary downtime before another goal decision. Companionship uses a person's last known location for a search, records an unsuccessful search as personal knowledge and cools down retries for the same approach and target across intention changes. Waiting has an explicit purpose: a guest at a known reception desk can wait for service, and a person with a safety intention can stay and reassess. Review deadlines offer a new decision without claiming the expected event happened. A companion or information wait is offered only when a personal expectation or source commitment can be represented and delivered. People can change focus, abandon an intention, or retain and resume one interrupted goal. The clock advances to the next scheduled arrival, activity review, urgent need, infection event, retry or scenario end; quiet time and panic changes do not trigger routine decisions.

Travel follows the person-specific known hotel graph. A person stays in the origin room until the recorded arrival time; corridors and stairs are locations. Rest takes 60 minutes, eating 20 minutes, ordinary downtime 10 minutes and local interactions 30 seconds. Repeated failed attempts become available again after 15 minutes unless a relevant observation changes what the person knows. The worker commits timed travel and activity boundaries without asking Jev at each doorway. Phaser playback uses recorded checkpoints and event intervals to animate travel, including saved progress at an interruption, and show a person's intention, activity, decision reasons, attempts and relationships. The map is an illustration of the modeled layout, not a source of simulation rules.

Earlier local simulator runs can be cleared when the snapshot format changes. Replay and forks reproduce saved decisions, activity reviews, pressure and event schedules without provider calls. Unknown versions or inconsistent history are rejected without rewriting a run. Run details include recent committed boundary timing so game-time progress can be compared with wall time.

## Checks

The MySQL test database is separate from the application database. A fresh Compose volume creates `test_survival` and grants the local application user access to it. From `backend`, run `..\.venv\Scripts\python -m pytest -q`; from `frontend`, run `npm test -- --run` and `npm run build`. Pytest reuses the test database. The default backend suite excludes the slower population integration scenario; run it explicitly with `..\.venv\Scripts\pytest.exe -m integration -q`. All automated tests use scripted providers and make no paid Jev calls.

## Phaser reference

The frontend's pinned Phaser package includes its own agent skills under `frontend/node_modules/phaser/skills/` after `npm ci`. For map changes, consult the relevant upstream skills such as `scenes`, `graphics-and-shapes`, `input-keyboard-mouse-touch`, and `tweens`; these are supplied by the installed Phaser version. The [upstream skill collection](https://github.com/phaserjs/phaser/tree/master/skills) documents the full set.
