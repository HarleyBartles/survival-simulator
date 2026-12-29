from django.test import SimpleTestCase

from world.v3.fingerprints import canonical_json_digest


class PacketDigestTests(SimpleTestCase):
    def test_packet_digest_is_canonical_utf8_and_includes_request_id(self):
        first = {
            "request_id": "cafe-ñ", "name": "café",
            "nested": {"b": 2, "a": 1},
        }
        reordered = {
            "nested": {"a": 1, "b": 2}, "name": "café",
            "request_id": "cafe-ñ",
        }
        changed_request_id = {**first, "request_id": "other"}

        expected = "172d28ad4c22a728dacc171d08495811caf6ce9a249f99cb29ccc5206643ce3e"
        self.assertEqual(canonical_json_digest(first), expected)
        self.assertEqual(canonical_json_digest(reordered), expected)
        self.assertNotEqual(canonical_json_digest(changed_request_id), expected)
