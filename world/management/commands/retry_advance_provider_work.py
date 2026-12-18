from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Max

from world.models import AdvanceProviderWork, Run, RunRuntimeLease, WorldEvent


class Command(BaseCommand):
    help = ("Authorize repeating interrupted notice provider work after confirming no worker is active; "
            "the intervention is recorded in the run history.")

    def add_arguments(self, parser):
        parser.add_argument("run_id", type=int)
        parser.add_argument("source_revision", type=int)
        parser.add_argument("--operator", required=True,
                            help="Operator name or ticket reference recorded in the run history.")
        parser.add_argument("--reason", required=True,
                            help="Why retrying this ambiguous provider operation is appropriate.")
        parser.add_argument("--confirm-no-worker", action="store_true",
                            help="Confirm the old worker has stopped; retry can repeat a provider call.")

    def handle(self, *args, **options):
        if not options["confirm_no_worker"]:
            raise CommandError("Pass --confirm-no-worker only after confirming no old worker is active.")
        operator = options["operator"].strip()
        reason = options["reason"].strip()
        if not operator or not reason:
            raise CommandError("--operator and --reason must be non-empty.")

        with transaction.atomic():
            run = Run.objects.select_for_update().filter(pk=options["run_id"]).first()
            if run is None:
                raise CommandError("Run not found.")
            if run.revision != options["source_revision"]:
                raise CommandError("Run revision has changed; the provider-work claim is no longer current.")
            lease = RunRuntimeLease.objects.select_for_update().filter(run=run).first()
            if lease is not None:
                lease.owner_id = None
                lease.fencing_generation += 1
                lease.lease_expires_at = None
                lease.heartbeat_at = None
                lease.save(update_fields=["owner_id", "fencing_generation",
                                          "lease_expires_at", "heartbeat_at"])
            work = AdvanceProviderWork.objects.select_for_update().filter(
                run=run, source_revision=options["source_revision"],
            ).first()
            if work is None:
                raise CommandError("No provider-work claim exists for that run revision.")
            if work.status == AdvanceProviderWork.Status.COMPLETED:
                raise CommandError("Completed provider work cannot be reset.")

            sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
            WorldEvent.objects.create(
                run=run, sequence=sequence, simulation_time=run.simulation_time,
                kind="provider_work_retry_authorized", actors=[],
                payload={
                    "source_revision": work.source_revision,
                    "previous_status": work.status,
                    "operator": operator,
                    "reason": reason,
                    "possible_duplicate_provider_call": True,
                    "confirm_no_worker": True,
                },
            )
            work.delete()
            run.revision += 1
            run.save(update_fields=["revision"])

        self.stdout.write(self.style.SUCCESS(
            f"Authorized provider-work retry for run {run.pk} revision {options['source_revision']}. "
            "The next advance will make a new provider call if needed."
        ))
