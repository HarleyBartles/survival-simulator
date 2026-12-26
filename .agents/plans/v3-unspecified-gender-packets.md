# V3 unspecified gender in decision context

> Execute this focused identity-preservation slice from current `main` in the root checkout.

**Goal:** Preserve a person's stored `gender="unspecified"` through every v3 decision packet and provider input without classifying the person as nonbinary. Narrator payloads omit unspecified gender because their presentation contract already treats it as absent information.

**Architecture:** Keep the persisted person profile authoritative. Expand the shared typed `PersonState` vocabulary to accept the existing stored value, and pass the value through v3 packet builders unchanged. Leave mechanics, bootstrap generation, known gender labels, and historical frozen packets unchanged. The narration projection may omit `unspecified`; it must not convert it to another identity.

**Tech stack:** Django, Pydantic decision packet models, v3 frozen-choice builders, typed narrator input, existing D1 and narration serializers.

## Scope and boundaries

- Cover every v3 `PersonState` builder in `world/v3/choices.py`, including staff work, staff personal choices, reception, arrivals, guest actions, restaurant waits, and ready meals.
- Trace packet validation into `build_decision_body` and the narrator projection into `narrator_payload`.
- Preserve stored, already-frozen choice packets as they are. Do not rewrite historical Run data or infer a person's identity from name, role, pronouns, or any other field.
- Do not change profile generation, mechanics eligibility, known gender labels, non-v3 builders or emitted values, provider selection, or narrator language beyond removing fabricated identity from the typed input. The shared validator becomes additive by accepting the already-persisted `unspecified` value.

## Acceptance

- Every existing v3 decision packet builder passes the person's stored gender value unchanged.
- A valid `PersonState` accepts `unspecified`; a real frozen v3 choice with an unspecified person validates and keeps that value in the structured D1 provider input.
- The narrator input and serialized narrator payload omit unspecified gender. Known `female`, `male`, and `nonbinary` values remain unchanged.
- The repository has no v3 decision-packet fallback that substitutes `nonbinary` for `unspecified`.
- Existing choices, narration, historical packet reads, and provider contracts pass applicable tests; no schema migration is required.

## Tasks

1. Map every current packet builder and the shared typed packet/provider/narrator boundaries. Read the three authorized source worktrees only as references; inventory their unique work before later cleanup.
2. Add a failure-first integration test for a real frozen v3 choice showing packet validation, structured provider serialization, and narrator omission. Confirm the test fails against current main because the packet currently substitutes `nonbinary`.
3. Add `unspecified` to the shared `PersonState.gender` accepted values, remove every v3 fallback, and keep the narrator's `None`/omit behavior.
4. Add or refine tests for a known gender value and for the verified omission boundary; confirm tests fail for their intended reason before restoring production behavior.
5. Record the durable identity boundary in ADR-0079 and update the ADR index. Review whether the feature map or design principles need a disposition change; update only if the source evidence changes one.
6. Run focused v3 packet/narrator tests, the relevant full Django suite and repository checks. Obtain fresh independent exact-head review, resolve findings, and require all four hosted contexts before merge.

## Recovery and stop conditions

- If current packet or narrator contracts imply a different accepted identity meaning, stop before changing the stored/profile vocabulary and reconcile it with the relevant ADRs.
- If any provider or narrator serializer cannot preserve or omit the value without changing unrelated contract semantics, keep the change scoped to packet construction and raise that specific boundary question.
- Never mutate, merge, or delete files from the reference worktrees as part of this slice. Disposition their unique source only after this slice has used the references and the user-authorized cleanup is ready.
