"""Tests for bin/parcels: mail extraction and carrier parsing, offline.

Run: python3 -I tests/test_parcels.py
"""

import email
import email.policy
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp()

loader = importlib.machinery.SourceFileLoader("parcels", str(ROOT / "bin" / "parcels"))
spec = importlib.util.spec_from_loader("parcels", loader)
parcels = importlib.util.module_from_spec(spec)
loader.exec_module(parcels)
parcels.notify = lambda *a: None


def extract(name):
    with open(ROOT / "tests" / "mail" / name, "rb") as handle:
        message = email.message_from_binary_file(handle, policy=email.policy.default)
    return {(e["carrier"], e["code"], e["postcode"]) for e in parcels.extract_from_message(message)}


def stub(status, payload):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    parcels.http_get = lambda url, headers=None: (status, body)


class Extraction(unittest.TestCase):
    def test_postnl_link_with_postcode(self):
        self.assertEqual(extract("postnl-link.eml"), {("postnl", "3SCOOL1234567", "1011AB")})

    def test_postnl_link_inside_click_tracker_and_fragment(self):
        self.assertEqual(extract("postnl-wrapped.eml"), {("postnl", "3SBOLC9876543", "2512CD")})

    def test_dhl_code_in_text(self):
        self.assertEqual(extract("dhl-text.eml"), {("dhl", "JVGL0612345678901234", "")})

    def test_ups_number(self):
        self.assertEqual(extract("ups-amazon.eml"), {("ups", "1Z999AA10123456784", "")})

    def test_labelled_gls_number_takes_carrier_from_wording(self):
        self.assertEqual(extract("gls-label.eml"), {("gls", "00851159125416", "")})

    def test_forwarded_mail_is_labelled_by_the_shop(self):
        with open(ROOT / "tests" / "mail" / "forwarded.eml", "rb") as handle:
            message = email.message_from_binary_file(handle, policy=email.policy.default)
        [entry] = parcels.extract_from_message(message)
        self.assertEqual((entry["carrier"], entry["code"], entry["postcode"]), ("postnl", "3SCOOL7654321", "1011AB"))
        self.assertEqual(entry["label"], "Coolblue: Je bestelling is verzonden")

    def test_no_codes_in_newsletters_or_invoices(self):
        self.assertEqual(extract("newsletter.eml"), set())
        self.assertEqual(extract("invoice.eml"), set())

    def test_markup_in_subject_is_flattened(self):
        message = email.message_from_string(
            "From: x <a@b.nl>\nSubject: <img src=https://evil.invalid/t> verzonden\n\n"
            "Track & Trace: 3SABCD1234567\n",
            policy=email.policy.default,
        )
        entries = parcels.extract_from_message(message)
        self.assertEqual(len(entries), 1)
        self.assertNotIn("<", entries[0]["label"])


class Carriers(unittest.TestCase):
    config = {"postcode": "1011AB", "country": "NL", "keepDeliveredDays": 3}

    def parcel(self, code, carrier):
        return parcels.make_parcel(code, carrier, "", "", "manual", self.config)

    def test_postnl_out_for_delivery(self):
        stub(200, {"colli": {"3SABCD1234567": {
            "statusPhase": {"index": 4, "message": "Je pakket is onderweg naar je toe"},
            "isDelivered": False,
            "routeInformation": {"expectedDeliveryTimeWindow": {
                "startDateTime": "2026-12-09T14:00:00+01:00", "endDateTime": "2026-12-09T16:30:00+01:00"}},
            "observations": [
                {"observationDate": "2026-12-08T20:01:00+01:00", "description": "Zending is gesorteerd", "observationCode": "J01"},
                {"observationDate": "2026-12-09T08:10:00+01:00", "description": "Bezorger is onderweg", "observationCode": "J04"}],
            "sender": {"names": {"companyName": "Coolblue"}},
        }}})
        p = self.parcel("3SABCD1234567", "postnl")
        self.assertTrue(parcels.refresh_parcel(p, self.config))
        self.assertEqual(p["state"], "out_for_delivery")
        self.assertEqual(p["etaFrom"], "2026-12-09T13:00:00+00:00")
        self.assertEqual(p["etaTo"], "2026-12-09T15:30:00+00:00")
        self.assertEqual(p["label"], "Coolblue")
        self.assertEqual(len(p["events"]), 2)

    def test_postnl_unknown_code_keeps_parcel(self):
        stub(200, {"colli": {}})
        p = self.parcel("3SABCD1234567", "postnl")
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "registered")
        self.assertTrue(p["error"])

    def test_dhl_ready_for_pickup(self):
        stub(200, [{"barcode": "JVGL0612345678901234", "events": [
            {"category": "DATA_RECEIVED", "status": "PRENOTIFICATION_RECEIVED", "timestamp": "2026-12-07T10:00:00Z"},
            {"category": "UNDERWAY", "status": "PARCEL_SORTED_AT_HUB", "timestamp": "2026-12-08T02:00:00Z",
             "plannedDeliveryTimeframe": "2026-12-08T10:00:00+01:00/2026-12-08T18:00:00+01:00"},
            {"category": "IN_DELIVERY", "status": "DELIVERED_AT_PARCELSHOP", "timestamp": "2026-12-08T12:00:00Z"}]}])
        p = self.parcel("JVGL0612345678901234", "dhl")
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "ready_for_pickup")
        self.assertEqual(p["statusText"], "Ligt klaar bij DHL ServicePoint")

    def test_dhl_delivered(self):
        stub(200, [{"deliveredAt": "2026-12-08T12:42:00+01:00", "events": [
            {"category": "IN_DELIVERY", "status": "DELIVERED", "timestamp": "2026-12-08T11:42:00Z"}]}])
        p = self.parcel("JVGL0612345678901234", "dhl")
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "delivered")
        self.assertIsNone(p["etaFrom"])

    def test_dhl_404_is_not_found(self):
        stub(404, b"No parcel found for the given key(s)")
        p = self.parcel("JVGL0612345678901234", "dhl")
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "registered")
        self.assertIn("DHL", p["error"])

    def test_gls_out_for_delivery_with_window(self):
        stub(200, {"scans": [
            {"dateTime": "2026-12-08T09:56:30", "eventReasonDescr": "Pakketgegevens ontvangen", "depotName": "Nürnberg", "state": 0},
            {"dateTime": "2026-12-09T07:30:00", "eventReasonDescr": "Het pakket is onderweg", "depotName": "Rotterdam", "state": 11}],
            "deliveryStatus": {"etaTimestampMin": "2026-12-09T11:00:00", "etaTimestampMax": "2026-12-09T13:00:00"},
            "addressInfo": {"from": {"name": "Conrad Electronic"}}})
        p = self.parcel("00851159125416", "gls")
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "out_for_delivery")
        self.assertTrue(p["etaFrom"])
        self.assertEqual(p["events"][-1]["location"], "Rotterdam")

    def test_link_only_carriers_are_not_fetched(self):
        parcels.http_get = lambda *a, **k: self.fail("UPS must not be fetched")
        p = self.parcel("1Z999AA10123456784", "ups")
        parcels.refresh_parcel(p, self.config)
        self.assertFalse(p["trackable"])
        self.assertIn("ups.com", p["url"])

    def test_untrusted_text_is_plain(self):
        stub(200, {"colli": {"3SABCD1234567": {
            "statusPhase": {"index": 2, "message": "<b onmouseover=x>Gesorteerd</b>\n\x07"},
            "observations": []}}})
        p = self.parcel("3SABCD1234567", "postnl")
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["statusText"], "Gesorteerd")


class Lifecycle(unittest.TestCase):
    def test_add_remove_ignores_rescan(self):
        config = parcels.load_config()
        status = parcels.load_status()
        self.assertIsNotNone(parcels.add_parcel(status, config, "3s abcd 1234567", None, "x", "", "manual"))
        self.assertEqual(status["parcels"][0]["carrier"], "postnl")
        self.assertIsNone(parcels.add_parcel(status, config, "3SABCD1234567", None, "x", "", "manual"))

    def test_guess_carrier(self):
        self.assertEqual(parcels.guess_carrier("1Z999AA10123456784"), "ups")
        self.assertEqual(parcels.guess_carrier("RR123456789NL"), "postnl")
        self.assertEqual(parcels.guess_carrier("JVGL0612345678901234"), "dhl")
        self.assertEqual(parcels.guess_carrier("01234567890123"), "dpd")


if __name__ == "__main__":
    unittest.main(verbosity=1)
