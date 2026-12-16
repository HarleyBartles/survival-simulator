"""Composable domain catalog and phase projection for owner decisions.

Domain modules own eligibility and execution rules. This module validates their
typed relationships and composes the resulting action candidates without
branching on a particular need, thing, activity or location.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping


@dataclass(frozen=True)
class NeedDefinition:
    code: str
    candidate_intentions: tuple[str, ...]
    source_key: str
    threshold: float
    candidate_provider_key: str | None = None


@dataclass(frozen=True)
class IntentionDefinition:
    code: str
    label: str
    desired_outcome: str
    need_codes: tuple[str, ...]
    action_codes: tuple[str, ...]
    continuation_key: str


@dataclass(frozen=True)
class ThingDefinition:
    code: str
    meaning: str


@dataclass(frozen=True)
class LocationServiceDefinition:
    code: str
    thing_codes: tuple[str, ...]
    action_codes: tuple[str, ...]
    offering_key: str
    offering_provider_key: str | None = None


@dataclass(frozen=True)
class LocationServiceOffering:
    """A typed capability observed at one owner-visible location."""

    service_code: str
    location_code: str
    action_codes: tuple[str, ...]
    setting: str
    access_roles: tuple[str, ...]


def location_activity_offerings(context: CandidateContext,
                                service: LocationServiceDefinition
                                ) -> tuple[LocationServiceOffering, ...]:
    """Project a Location.activities service into typed offerings.

    The projection is deliberately limited to locations already present in the
    owner's CandidateContext. It does not turn location capability into remote
    knowledge or infer a capability from anything other than the persisted
    activity codes.
    """
    if service.offering_key != "Location.activities":
        return ()
    offerings = []
    for location in context.visible_locations:
        location_activities = set(location.get("activities", ()))
        action_codes = tuple(
            action_code for action_code in service.action_codes
            if action_code.partition(":")[2] in location_activities
        )
        if not action_codes:
            continue
        offerings.append(LocationServiceOffering(
            service_code=service.code,
            location_code=location["id"],
            action_codes=action_codes,
            setting=location["setting"],
            access_roles=tuple(location.get("access_roles", ("guest", "staff"))),
        ))
    return tuple(offerings)


def local_activity_option_provider(action_code: str,
                                   option_factory: Callable[[CandidateContext,
                                                             LocationServiceOffering], Any]
                                   ) -> Callable[[CandidateContext, Iterable[Any]], tuple[Any, ...]]:
    """Build a generic option provider restricted to the owner's current place."""
    def provide(context: CandidateContext, offerings: Iterable[Any]) -> tuple[Any, ...]:
        owner_location = getattr(context.owner_state, "location_id", None)
        return tuple(
            option_factory(context, offering)
            for offering in offerings
            if isinstance(offering, LocationServiceOffering)
            and action_code in offering.action_codes
            and offering.location_code == owner_location
        )

    return provide


@dataclass(frozen=True)
class ActionDefinition:
    code: str
    intention_codes: tuple[str, ...]
    payload_key: str
    eligibility_key: str
    apply_key: str | None
    completion_key: str
    application_mode: str = "catalog"
    thing_codes: tuple[str, ...] = ()
    service_codes: tuple[str, ...] = ()
    option_provider_key: str | None = None


@dataclass(frozen=True)
class CandidateContext:
    """Immutable owner-scoped inputs used to derive one decision packet."""

    run_id: str
    owner_id: str
    simulation_time: int
    base_revision: int
    owner_state: Any
    visible_locations: tuple[Any, ...] = ()
    reachable_location_codes: frozenset[str] = frozenset()
    route_graph: Any = None
    owner_evidence: tuple[Any, ...] = ()
    water_source_contexts: tuple[Any, ...] = ()
    values: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ActionAdapter:
    """Maps one existing typed payload family into the shared action model."""

    payload_type: type
    action_code: Callable[[Any], str]
    intention_code: Callable[..., str]


@dataclass(frozen=True)
class RegisteredAction:
    action_code: str
    intention_code: str
    payload: Any


@dataclass(frozen=True)
class IntentionCandidate:
    code: str
    label: str
    desired_outcome: str
    action_ids: tuple[str, ...]


@dataclass(frozen=True)
class DecisionComposition:
    phase: str
    active_intention: str | None
    actions: tuple[RegisteredAction, ...] = ()
    intentions: tuple[IntentionCandidate, ...] = ()


@dataclass
class DomainCatalog:
    needs: dict[str, NeedDefinition] = field(default_factory=dict)
    intentions: dict[str, IntentionDefinition] = field(default_factory=dict)
    things: dict[str, ThingDefinition] = field(default_factory=dict)
    services: dict[str, LocationServiceDefinition] = field(default_factory=dict)
    actions: dict[str, ActionDefinition] = field(default_factory=dict)
    adapters: dict[type, ActionAdapter] = field(default_factory=dict)
    handlers: dict[str, Callable[..., Any]] = field(default_factory=dict)

    def register_need(self, definition: NeedDefinition) -> None:
        self._register(self.needs, definition.code, definition)

    def register_intention(self, definition: IntentionDefinition) -> None:
        self._register(self.intentions, definition.code, definition)

    def register_thing(self, definition: ThingDefinition) -> None:
        self._register(self.things, definition.code, definition)

    def register_service(self, definition: LocationServiceDefinition) -> None:
        self._register(self.services, definition.code, definition)

    def register_action(self, definition: ActionDefinition) -> None:
        self._register(self.actions, definition.code, definition)

    def register_adapter(self, adapter: ActionAdapter) -> None:
        if adapter.payload_type in self.adapters:
            raise ValueError(f"duplicate action payload adapter {adapter.payload_type.__name__}")
        self.adapters[adapter.payload_type] = adapter

    def register_handler(self, key: str, handler: Callable[..., Any]) -> None:
        self._register(self.handlers, key, handler)

    @staticmethod
    def _register(target: dict, key: str, value: Any) -> None:
        if key in target:
            raise ValueError(f"duplicate domain definition {key!r}")
        target[key] = value

    def validate(self, *, require_handlers: bool = False) -> None:
        for need in self.needs.values():
            if not need.candidate_intentions:
                raise ValueError(f"need {need.code!r} has no candidate intention")
            if any(code not in self.intentions for code in need.candidate_intentions):
                raise ValueError(f"need {need.code!r} references an unknown intention")
            if (need.candidate_provider_key is not None
                    and require_handlers and need.candidate_provider_key not in self.handlers):
                raise ValueError(f"need {need.code!r} references an unregistered candidate provider")
        for intention in self.intentions.values():
            if any(code not in self.needs for code in intention.need_codes):
                raise ValueError(f"intention {intention.code!r} references an unknown need")
            if not intention.action_codes or any(code not in self.actions for code in intention.action_codes):
                raise ValueError(f"intention {intention.code!r} references an unknown or empty action set")
            if (require_handlers and intention.continuation_key not in self.handlers):
                raise ValueError(
                    f"intention {intention.code!r} references an unregistered continuation handler",
                )
        for service in self.services.values():
            if any(code not in self.things for code in service.thing_codes):
                raise ValueError(f"service {service.code!r} references an unknown thing")
            if any(code not in self.actions for code in service.action_codes):
                raise ValueError(f"service {service.code!r} references an unknown action")
            if (service.offering_provider_key is not None
                    and require_handlers and service.offering_provider_key not in self.handlers):
                raise ValueError(f"service {service.code!r} references an unregistered offering provider")
        for action in self.actions.values():
            if any(code not in self.intentions for code in action.intention_codes):
                raise ValueError(f"action {action.code!r} references an unknown intention")
            if any(code not in self.things for code in action.thing_codes):
                raise ValueError(f"action {action.code!r} references an unknown thing")
            if any(code not in self.services for code in action.service_codes):
                raise ValueError(f"action {action.code!r} references an unknown service")
            if not action.eligibility_key or not action.completion_key:
                raise ValueError(f"action {action.code!r} has an incomplete domain handler contract")
            if action.application_mode not in {"catalog", "compatibility"}:
                raise ValueError(f"action {action.code!r} has an unknown application mode")
            if action.application_mode == "catalog" and not action.apply_key:
                raise ValueError(f"action {action.code!r} has no registered apply handler key")
            if (action.option_provider_key is not None and require_handlers
                    and action.option_provider_key not in self.handlers):
                raise ValueError(f"action {action.code!r} references an unregistered option provider")
            if (require_handlers and action.application_mode == "catalog"
                    and action.apply_key not in self.handlers):
                raise ValueError(f"action {action.code!r} references an unregistered apply handler")
            if (require_handlers and action.application_mode == "catalog"
                    and action.completion_key not in self.handlers):
                raise ValueError(f"action {action.code!r} references an unregistered completion handler")
            if action.application_mode == "compatibility" and action.apply_key is not None:
                raise ValueError(f"compatibility action {action.code!r} must use its typed adapter")
        for payload_type, adapter in self.adapters.items():
            if payload_type is not adapter.payload_type:
                raise ValueError("action payload adapter key does not match its typed payload")

    def compose(self, options: Iterable[Any], *, active_intention: str | None = None,
                context: Any = None) -> DecisionComposition:
        return self._compose_actions(
            self._adapt_options(options, context, active_intention=active_intention),
            active_intention,
        )

    def derive(self, context: CandidateContext, *, compatibility_options: Iterable[Any] = (),
               active_intention: str | None = None) -> DecisionComposition:
        """Invoke registered candidate providers, then merge the legacy option adapter."""
        offerings_by_service = {}
        for code, service in self.services.items():
            if service.offering_provider_key is not None:
                provider = self.handlers.get(service.offering_provider_key)
                if provider is None:
                    raise ValueError(f"service {code!r} has no registered offering provider")
                offerings_by_service[code] = tuple(provider(context))
            elif service.offering_key == "Location.activities":
                offerings_by_service[code] = location_activity_offerings(context, service)

        eligible_intentions = set()
        for need in self.needs.values():
            if need.candidate_provider_key is None:
                continue
            provider = self.handlers.get(need.candidate_provider_key)
            if provider is None:
                raise ValueError(f"need {need.code!r} has no registered candidate provider")
            candidates = set(provider(context))
            if candidates - set(need.candidate_intentions):
                raise ValueError(f"need {need.code!r} provider returned an undeclared intention")
            eligible_intentions.update(candidates)

        registered_actions = []
        for action in self.actions.values():
            if action.option_provider_key is None:
                continue
            provider = self.handlers.get(action.option_provider_key)
            if provider is None:
                raise ValueError(f"action {action.code!r} has no registered option provider")
            offerings = tuple(
                offering
                for service_code in action.service_codes
                for offering in offerings_by_service.get(service_code, ())
            )
            for payload in provider(context, offerings):
                intention = getattr(payload, "intention_code", None)
                intention = getattr(intention, "value", intention)
                if active_intention in action.intention_codes:
                    intention = active_intention
                elif intention is None and len(action.intention_codes) == 1:
                    intention = action.intention_codes[0]
                if intention not in action.intention_codes:
                    raise ValueError(f"provider for {action.code!r} returned an undeclared intention")
                intention_definition = self.intentions[intention]
                registered_need_codes = {
                    need_code for need_code in intention_definition.need_codes
                    if self.needs[need_code].candidate_provider_key is not None
                }
                if (registered_need_codes and intention not in eligible_intentions
                        and intention != active_intention):
                    continue
                if action.eligibility_key:
                    eligibility = self.handlers.get(action.eligibility_key)
                    if eligibility is None:
                        raise ValueError(f"action {action.code!r} has no registered eligibility handler")
                    if not eligibility(payload, context, offerings):
                        continue
                registered_actions.append(RegisteredAction(action.code, intention, payload))

        compatibility_actions = self._adapt_options(
            compatibility_options, context, active_intention=active_intention,
        )
        # A provider-produced payload supersedes a compatibility projection of the same id.
        registered_ids = {getattr(item.payload, "id", None) for item in registered_actions}
        compatibility_actions = [
            item for item in compatibility_actions
            if getattr(item.payload, "id", None) not in registered_ids
        ]
        return self._compose_actions(compatibility_actions + registered_actions, active_intention)

    def _adapt_options(self, options: Iterable[Any], context: Any, *,
                       active_intention: str | None = None) -> list[RegisteredAction]:
        actions: list[RegisteredAction] = []
        for payload in options:
            adapter = self.adapters.get(type(payload))
            if adapter is None:
                raise ValueError(f"no domain action adapter for {type(payload).__name__}")
            code = adapter.action_code(payload, context)
            intention = adapter.intention_code(payload, context)
            definition = self.actions.get(code)
            if definition is None:
                raise ValueError(f"no domain action definition for {code!r}")
            if active_intention in definition.intention_codes:
                intention = active_intention
            if intention not in definition.intention_codes:
                raise ValueError(f"action {code!r} is not registered for intention {intention!r}")
            actions.append(RegisteredAction(code, intention, payload))
        return actions

    def _compose_actions(self, actions: Iterable[RegisteredAction],
                         active_intention: str | None = None) -> DecisionComposition:
        actions = list(actions)
        if active_intention:
            selected = tuple(item for item in actions if item.intention_code == active_intention)
            return DecisionComposition("action", active_intention, selected)

        grouped: dict[str, list[RegisteredAction]] = {}
        for item in actions:
            grouped.setdefault(item.intention_code, []).append(item)
        if grouped:
            intentions = tuple(
                IntentionCandidate(
                    code=code,
                    label=self.intentions[code].label,
                    desired_outcome=self.intentions[code].desired_outcome,
                    action_ids=tuple(sorted({item.payload.id for item in group})),
                )
                for code, group in sorted(grouped.items())
            )
            return DecisionComposition("intention", None, intentions=intentions)
        return DecisionComposition("action", None)

    def apply(self, action_code: str, payload: Any, context: Any) -> Any:
        definition = self.actions.get(action_code)
        if definition is None:
            raise ValueError(f"no registered action {action_code!r}")
        if definition.application_mode != "catalog":
            raise ValueError(f"action {action_code!r} uses its typed compatibility adapter")
        handler = self.handlers.get(definition.apply_key)
        if handler is None:
            raise ValueError(f"no registered action handler {definition.apply_key!r}")
        return handler(payload, context)

    def complete_intention(self, intention_code: str, context: Any) -> bool:
        """Apply action completion and intention continuation policy after effects."""
        intention = self.intentions.get(intention_code)
        if intention is None:
            raise ValueError(f"no registered intention {intention_code!r}")
        action_code = context.get("action_code") if isinstance(context, Mapping) else None
        if action_code is not None:
            action = self.actions.get(action_code)
            if action is None:
                raise ValueError(f"no registered action {action_code!r}")
            action_handler = self.handlers.get(action.completion_key)
            if action_handler is None:
                raise ValueError(f"no registered completion handler {action.completion_key!r}")
            if not action_handler(context):
                return False
        continuation = self.handlers.get(intention.continuation_key)
        if continuation is None:
            raise ValueError(f"no registered continuation handler {intention.continuation_key!r}")
        return bool(continuation(context))
