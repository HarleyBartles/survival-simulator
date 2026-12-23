from django.test import TestCase
from django.urls import reverse

from world.models import Location, Person, Run, WorldEvent


class HistoricalRunReadTests(TestCase):
    def test_legacy_run_detail_reads_persisted_people_and_events_without_execution(self):
        run = Run.objects.create(
            scenario="storm_hotel",
            execution_version=Run.ExecutionVersion.V2,
            simulation_time=91_200,
            seed=8_601,
        )
        room = Location.objects.create(
            run=run,
            code="room-101",
            name="Room 101",
            floor=1,
            x=0,
            y=0,
            map_geometry={"x": 0, "y": 0, "width": 80, "height": 55},
        )
        guest = Person.objects.create(
            run=run,
            code="guest-001",
            name="Morgan Lee",
            role=Person.Role.GUEST,
            age=34,
            gender="woman",
            location=room,
        )
        event = WorldEvent.objects.create(
            run=run,
            person=guest,
            sequence=1,
            simulation_time=90_000,
            kind="meal_consumed",
            actors=[guest.code],
            location=room,
            payload={"meal": "standard"},
        )

        response = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["id"], run.pk)
        self.assertEqual(payload["simulation_time"], run.simulation_time)
        self.assertEqual(payload["counts"]["people"], 1)
        self.assertEqual(payload["people"][0]["id"], guest.code)
        self.assertEqual(payload["people"][0]["location_id"], room.code)
        self.assertEqual(payload["people"][0]["location_name"], room.name)
        self.assertEqual(payload["events"][0]["sequence"], event.sequence)
        self.assertEqual(payload["events"][0]["payload"]["meal"], "standard")
