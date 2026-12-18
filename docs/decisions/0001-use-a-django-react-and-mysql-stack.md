# ADR-0001: Use Django, React and MySQL

- Status: Accepted
- Date: 2026-12-06
- Supersedes: None

## Context

The simulator needs a persistent backend, a worker for long-running simulations and an interface for inspecting and controlling runs. The project should start on a maintainable stack rather than require a later backend conversion. The owner knows Django, React and MySQL.

## Options considered

- Use Django with React and MySQL: familiar technologies with a supported relational database and a separate interactive interface.
- Use Django with PostgreSQL: also suitable, but adds a database the owner considered unnecessary for this project.
- Start with a custom backend and replace it later: reduces initial framework setup at the cost of a planned migration.

## Decision

Use Django and Django REST Framework for the application and API, React with TypeScript for the UI, and MySQL for persistence. Run MySQL in Docker for local development. Keep simulation rules in a separate Python package within the Django project, and run simulations in a worker separate from the request process.

For the Run-owned SimPy lifecycle in [ADR-0053](0053-run-owned-simpy-runtime.md), the worker is a standalone Django management-command process. Request processes commit durable commands and read their receipts; the separate worker polls MySQL and executes Run commands. MySQL leases and fencing serialize ownership across worker processes, so this does not require a broker.

## Consequences

The application starts with its intended backend and persistent store. The local environment needs Docker and a MySQL container as well as Python and Node. The engine has an explicit boundary from the web framework, while Django owns application persistence and services. Local development supervises the request server and the separate command worker as independent processes.
