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
# Pin the display language; tests that need another one call use_language().
LANGUAGE_FILE = Path(tempfile.mkdtemp()) / "language"
LANGUAGE_FILE.write_text("nl\n")
os.environ["OMARCHY_LANGUAGE_FILE"] = str(LANGUAGE_FILE)

loader = importlib.machinery.SourceFileLoader("parcels", str(ROOT / "bin" / "parcels"))
spec = importlib.util.spec_from_loader("parcels", loader)
parcels = importlib.util.module_from_spec(spec)
loader.exec_module(parcels)
parcels.notify = lambda *a: None
parcels.secret_lookup = lambda *a: None  # never the real keyring in tests


def use_language(code):
    if code is None:
        LANGUAGE_FILE.unlink(missing_ok=True)
    else:
        LANGUAGE_FILE.write_text(code + "\n")
    parcels.ui_language.cache_clear()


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
        self.assertEqual(entry["label"], "Coolblue")

    def test_fedex_number_is_not_taken_for_gls(self):
        self.assertEqual(extract("fedex.eml"), {("fedex", "385756776838", "")})

    def test_postnl_link_ids_are_not_codes(self):
        self.assertFalse(parcels.fits_carrier("postnl", "FE5815707C62027A771C"))
        self.assertTrue(parcels.fits_carrier("postnl", "3SQQVS974474437"))

    def test_labels_name_the_shop(self):
        self.assertEqual(parcels.shop_label("Coolblue", "Je bestelling komt naar je toe"), "Coolblue")
        self.assertEqual(parcels.shop_label("PostNL", "Nieuw pakket van Koffievoordeel"), "Koffievoordeel")
        self.assertEqual(parcels.shop_label("DHL eCommerce", "Je pakket is bezorgd (JVGL0624229103707301)"), "")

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

    def test_dhl_asks_bare_code_first_and_postcode_only_on_404(self):
        calls = []
        def fake(url, headers=None):
            calls.append(url)
            if "%2B" not in url:
                return 404, b"No parcel found"
            return 200, json.dumps([{"events": [{"category": "UNDERWAY", "status": "PARCEL_SORTED_AT_HUB",
                                                 "timestamp": "2026-12-08T02:00:00Z"}]}]).encode()
        parcels.http_get = fake
        p = self.parcel("JVGL0612345678901234", "dhl")
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("%2B", calls[0])
        self.assertEqual(p["state"], "in_transit")

    def test_dhl_keeps_the_chosen_day_over_a_passed_window(self):
        tomorrow = (parcels.now() + parcels.dt.timedelta(days=1)).strftime("%Y-%m-%d")
        stub(200, [{"events": [
            {"category": "INTERVENTION", "status": "INTERVENTION_RECEIVER_REQUESTS_DELIVERY_AT_ANOTHER_TIME/DATE",
             "timestamp": "2026-12-02T06:40:00Z",
             "plannedDeliveryTimeframe": f"{tomorrow}T09:00:00+01:00/{tomorrow}T13:00:00+01:00"},
            {"category": "EXCEPTION", "status": "DELIVERY_DATE_CHANGED_BY_DEPOT_MANAGER_REASON_CLOSED",
             "timestamp": "2026-12-02T21:13:00Z",
             "plannedDeliveryTimeframe": "2026-12-04T09:00:00+01:00/2026-12-04T13:00:00+01:00"},
            {"category": "INTERVENTION", "status": "INTERVENTION_DELIVERY_SCHEDULED_AT_ANOTHER_TIME/DATE",
             "timestamp": "2026-12-08T02:03:00Z"}]}])
        p = self.parcel("JVGL0612345678901234", "dhl")
        parcels.refresh_parcel(p, self.config)
        self.assertTrue(p["etaFrom"].startswith(tomorrow))
        self.assertEqual(p["statusText"], "Wacht in het depot tot de gekozen bezorgdag")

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


class Postcodes(unittest.TestCase):
    config = {"postcode": "9999ZZ", "country": "NL", "extraPostcodes": ["1111AA"]}

    def test_tries_postcodes_until_one_matches_and_remembers_it(self):
        asked = []
        def fake(url, headers=None):
            asked.append(url)
            if "-NL-2222BB" in url:
                return 200, json.dumps({"colli": {"3SABCD1234567": {"statusPhase": {"index": 2, "message": "Gesorteerd"},
                                                                     "observations": []}}}).encode()
            return 200, b'{"colli": {}}'
        parcels.http_get = fake
        p = parcels.make_parcel("3SABCD1234567", "postnl", "", "", "mail", self.config)
        p["postcodeCandidates"] = ["2222BB"]
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "in_transit")
        self.assertEqual(p["postcode"], "2222BB")
        self.assertTrue(p["postcodeConfirmed"])
        self.assertIn("-NL-2222BB", p["url"])
        self.assertEqual(len(asked), 3)  # home, the extra address, then the one in the mail
        asked.clear()
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(len(asked), 1)

    def test_dhl_link_gets_the_postcode_dhl_confirms(self):
        def fake(url, headers=None):
            if "%2B9999ZZ" in url:
                return 404, b"No parcel found"
            return 200, json.dumps([{"events": [{"category": "UNDERWAY", "status": "PARCEL_SORTED_AT_HUB",
                                                 "timestamp": "2026-12-08T02:00:00Z"}]}]).encode()
        parcels.http_get = fake
        p = parcels.make_parcel("JVGL0612345678901234", "dhl", "", "", "mail", self.config)
        self.assertIn("/9999ZZ", p["url"])
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["postcode"], "1111AA")
        self.assertTrue(p["url"].endswith("/JVGL0612345678901234/1111AA"))

    def test_mail_postcodes_become_candidates(self):
        message = email.message_from_string(
            "From: Shop <a@shop.nl>\nSubject: Je bestelling is verzonden\n\n"
            "Track & Trace: 3SABCD1234567\nBezorgadres: Kerkstraat 1, 2222 BB Utrecht\n",
            policy=email.policy.default)
        [entry] = parcels.extract_from_message(message)
        self.assertEqual(entry["postcodes"], ["2222BB"])


class OfficialApis(unittest.TestCase):
    config = {"postcode": "1011AB", "country": "NL"}

    def setUp(self):
        self.saved = (parcels.api_credentials, parcels.api_token, parcels.http_post_json, parcels.http_get)
        parcels.api_credentials = lambda carrier: ("id", "secret")
        parcels.api_token = lambda carrier: "token"

    def tearDown(self):
        (parcels.api_credentials, parcels.api_token, parcels.http_post_json, parcels.http_get) = self.saved

    def test_without_keys_fedex_stays_link_only(self):
        parcels.api_credentials = lambda carrier: None
        self.assertIsNone(parcels.tracker_for("fedex"))
        self.assertIsNotNone(parcels.tracker_for("postnl"))

    def test_fedex_delivered_at_neighbour(self):
        reply = {"output": {"completeTrackResults": [{"trackResults": [{
            "latestStatusDetail": {"code": "DL", "derivedCode": "DL", "description": "Bezorgd"},
            "deliveryDetails": {"locationDescription": "Buren"},
            "dateAndTimes": [{"type": "ACTUAL_DELIVERY", "dateTime": "2026-12-03T11:42:00+01:00"}],
            "scanEvents": [
                {"date": "2026-12-03T11:42:00+01:00", "eventDescription": "Bezorgd", "scanLocation": {"city": "GRONINGEN"}},
                {"date": "2026-12-02T08:00:00+01:00", "eventDescription": "Onderweg", "scanLocation": {"city": "EINDHOVEN"}}],
            "shipperInformation": {"contact": {"companyName": "Some Shop"}}}]}]}}
        parcels.http_post_json = lambda url, payload, headers=None: (200, json.dumps(reply).encode())
        p = parcels.make_parcel("385756776838", "fedex", "", "", "manual", self.config)
        self.assertTrue(p["trackable"])
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "delivered")
        self.assertEqual(p["statusText"], "Bezorgd · Buren")
        self.assertEqual(p["deliveredAt"], "2026-12-03T10:42:00+00:00")
        self.assertEqual([e["text"] for e in p["events"]], ["Onderweg", "Bezorgd"])
        self.assertEqual(p["label"], "Some Shop")

    def test_fedex_not_found(self):
        reply = {"output": {"completeTrackResults": [{"trackResults": [{
            "error": {"code": "TRACKING.TRACKINGNUMBER.NOTFOUND", "message": "not found"}}]}]}}
        parcels.http_post_json = lambda url, payload, headers=None: (200, json.dumps(reply).encode())
        p = parcels.make_parcel("385756776838", "fedex", "", "", "manual", self.config)
        parcels.refresh_parcel(p, self.config)
        self.assertIn("FedEx", p["error"])

    def test_ups_out_for_delivery_with_window(self):
        reply = {"trackResponse": {"shipment": [{"package": [{
            "currentStatus": {"description": "Out For Delivery Today", "code": "021"},
            "deliveryDate": [{"type": "SDD", "date": "20261209"}],
            "deliveryTime": {"startTime": "120000", "endTime": "153000", "type": "CMT"},
            "activity": [
                {"date": "20261209", "time": "081500", "status": {"type": "I", "description": "Out For Delivery Today"},
                 "location": {"address": {"city": "Groningen"}}},
                {"date": "20261208", "time": "221000", "status": {"type": "I", "description": "Arrived at Facility"},
                 "location": {"address": {"city": "Eindhoven"}}}]}]}]}}
        parcels.http_get = lambda url, headers=None: (200, json.dumps(reply).encode())
        p = parcels.make_parcel("1Z4R61766862042563", "ups", "", "", "manual", self.config)
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "out_for_delivery")
        self.assertTrue(p["etaFrom"] and p["etaTo"])
        self.assertEqual(p["events"][-1]["location"], "Groningen")

    def test_ups_access_point_is_ready_for_pickup(self):
        reply = {"trackResponse": {"shipment": [{"package": [{
            "currentStatus": {"description": "Delivered to UPS Access Point"},
            "activity": [{"date": "20261209", "time": "101500",
                          "status": {"type": "D", "description": "Delivered to UPS Access Point"}}]}]}]}}
        parcels.http_get = lambda url, headers=None: (200, json.dumps(reply).encode())
        p = parcels.make_parcel("1Z4R61766862042563", "ups", "", "", "manual", self.config)
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "ready_for_pickup")


class Track17(unittest.TestCase):
    config = {"postcode": "1011AB", "country": "NL"}

    def setUp(self):
        self.saved = (parcels.t17_key, parcels.http_post_json)
        parcels.t17_key = lambda: "key"

    def tearDown(self):
        parcels.t17_key, parcels.http_post_json = self.saved

    def reply(self, by_endpoint):
        calls = []
        def fake(url, payload, headers=None):
            endpoint = url.rsplit("/", 1)[1]
            calls.append((endpoint, payload))
            return 200, json.dumps({"code": 0, "data": by_endpoint[endpoint]}).encode()
        parcels.http_post_json = fake
        return calls

    def test_new_parcel_is_registered_once(self):
        calls = self.reply({"gettrackinfo": {"accepted": [], "rejected": [{"number": "385756776838", "error": {"code": -18019902}}]},
                            "register": {"accepted": [{"number": "385756776838"}], "rejected": []}})
        p = parcels.make_parcel("385756776838", "fedex", "", "", "mail", self.config)
        self.assertTrue(p["trackable"])
        parcels.refresh_parcel(p, self.config)
        self.assertEqual([c[0] for c in calls], ["gettrackinfo", "register"])
        self.assertEqual(calls[1][1][0]["carrier"], 100003)
        self.assertEqual(p["state"], "registered")

    def test_old_parcel_is_not_registered(self):
        calls = self.reply({"gettrackinfo": {"accepted": [], "rejected": [{"number": "385756776838", "error": {"code": -18019902}}]}})
        p = parcels.make_parcel("385756776838", "fedex", "", "", "mail", self.config)
        p["added"] = "2026-01-01T10:00:00+00:00"
        parcels.refresh_parcel(p, self.config)
        self.assertEqual([c[0] for c in calls], ["gettrackinfo"])
        self.assertIn("17TRACK", p["error"])

    def test_delivered_with_dutch_text(self):
        self.reply({"gettrackinfo": {"accepted": [{"number": "385756776838", "track_info": {
            "latest_status": {"status": "Delivered", "sub_status": "Delivered_Other"},
            "latest_event": {"time_utc": "2026-12-03T10:42:00Z", "description": "Delivered",
                             "description_translation": {"lang": "nl", "description": "Bezorgd bij buren"}},
            "time_metrics": {"estimated_delivery_date": {"from": None, "to": None}},
            "tracking": {"providers": [{"events": [
                {"time_utc": "2026-12-03T10:42:00Z", "description": "Delivered",
                 "description_translation": {"description": "Bezorgd bij buren"}, "location": "GRONINGEN"},
                {"time_utc": "2026-12-02T07:00:00Z", "description": "On the way", "location": "EINDHOVEN"}]}]}}}]}})
        p = parcels.make_parcel("385756776838", "fedex", "", "", "mail", self.config)
        parcels.refresh_parcel(p, self.config)
        self.assertEqual(p["state"], "delivered")
        self.assertEqual(p["statusText"], "Bezorgd bij buren")
        self.assertEqual(p["deliveredAt"], "2026-12-03T10:42:00+00:00")
        self.assertEqual([e["location"] for e in p["events"]], ["EINDHOVEN", "GRONINGEN"])

    def test_free_carriers_never_use_quota(self):
        parcels.http_post_json = lambda *a, **k: self.fail("PostNL must not go through 17TRACK")
        self.assertIs(parcels.tracker_for("postnl"), parcels.track_postnl)


class Language(unittest.TestCase):
    def tearDown(self):
        use_language("nl")

    def test_follows_omarchy_language_and_defaults_to_english(self):
        use_language(None)
        self.assertEqual(parcels.ui_language(), "en")
        self.assertEqual(parcels.humanize("DELIVERED_AT_NEIGHBOURS"), "Delivered to the neighbours")
        use_language("nl")
        self.assertEqual(parcels.humanize("DELIVERED_AT_NEIGHBOURS"), "Bezorgd bij de buren")
        use_language("pt-BR")
        self.assertEqual(parcels.tr("Delivered", "Bezorgd"), "Delivered")
        use_language("<script>")
        self.assertEqual(parcels.ui_language(), "en")

    def test_every_dhl_text_has_both_languages(self):
        for code, pair in parcels.DHL_TEXT.items():
            self.assertEqual(len(pair), 2, code)
            self.assertTrue(all(pair), code)

    def test_carriers_are_asked_in_the_display_language(self):
        urls = []
        def fake(url, headers=None):
            urls.append(url)
            return 404, b""
        parcels.http_get = fake
        for code, want in (("en", "language=en"), ("nl", "language=nl")):
            use_language(code)
            with self.assertRaises(parcels.TrackingError) as raised:
                parcels.track_postnl("3SABCD1234567", "1011AB", "NL")
            self.assertIn(want, urls[-1])
        use_language("en")
        with self.assertRaises(parcels.NotFound) as raised:
            parcels.track_gls("123456789012", "1011AB", "NL")
        self.assertIn("/details/en-GB", urls[-1])
        self.assertIn("doesn't know", str(raised.exception))


class Permissions(unittest.TestCase):
    def mode(self, path):
        return path.stat().st_mode & 0o777

    def test_saved_files_and_folders_are_owner_only(self):
        parcels.save_status({"parcels": [], "ignored": [], "errors": []})
        parcels.save_config(dict(parcels.DEFAULT_CONFIG))
        self.assertEqual(self.mode(parcels.STATUS_FILE), 0o600)
        self.assertEqual(self.mode(parcels.CONFIG_FILE), 0o600)
        self.assertEqual(self.mode(parcels.STATE_DIR), 0o700)
        self.assertEqual(self.mode(parcels.CONFIG_DIR), 0o700)
        with parcels.locked():
            pass
        self.assertEqual(self.mode(parcels.LOCK_FILE), 0o600)
        self.assertEqual([p.name for p in parcels.STATE_DIR.iterdir() if p.name.endswith(".tmp")], [])

    def test_upgrade_tightens_what_older_versions_left_readable(self):
        parcels.STATE_DIR.mkdir(parents=True, exist_ok=True)
        parcels.STATE_DIR.chmod(0o755)
        for path in (parcels.STATUS_FILE, parcels.LOCK_FILE, parcels.STATE_DIR / "parcels.json.tmp"):
            path.write_text("{}")
            path.chmod(0o644)
        parcels.secure_files()
        self.assertEqual(self.mode(parcels.STATE_DIR), 0o700)
        for path in (parcels.STATUS_FILE, parcels.LOCK_FILE, parcels.STATE_DIR / "parcels.json.tmp"):
            self.assertEqual(self.mode(path), 0o600, path.name)

    def test_a_failed_write_leaves_no_temporary_file(self):
        with self.assertRaises(TypeError):
            parcels.write_json(parcels.STATUS_FILE, {"bad": object()})
        self.assertEqual([p.name for p in parcels.STATE_DIR.iterdir() if p.name.endswith(".tmp")
                          and p.name.startswith(".")], [])


class Lifecycle(unittest.TestCase):
    def test_history_keeps_the_latest_delivered(self):
        status = {"parcels": [], "ignored": [], "errors": []}
        for i in range(14):
            status["parcels"].append({"code": f"3SABCD{1000000 + i}", "state": "delivered",
                                      "deliveredAt": f"2026-11-{10 + i:02d}T10:00:00+00:00"})
        status["parcels"].append({"code": "3SABCD9999999", "state": "in_transit"})
        parcels.prune_history(status, {"history": 10})
        codes = {p["code"] for p in status["parcels"]}
        self.assertEqual(len(codes), 11)
        self.assertIn("3SABCD9999999", codes)
        self.assertIn("3SABCD1000013", codes)
        self.assertNotIn("3SABCD1000000", codes)
        self.assertIn("3SABCD1000000", status["ignored"])

    def test_stale_parcels_drop_off(self):
        status = {"parcels": [{"code": "385756776838", "state": "in_transit", "added": "2026-10-01T10:00:00+00:00",
                               "events": []}], "ignored": [], "errors": []}
        parcels.prune_history(status, {"history": 10, "staleDays": 14})
        self.assertEqual(status["parcels"], [])

    def test_mail_hints_move_link_only_parcels_forward(self):
        parcel = parcels.make_parcel("1Z4R61766862042563", "ups", "Dell", "", "mail", {})
        parcel["trackable"] = False
        for subject, expected in (("Het is vroeg onderweg!", "in_transit"),
                                  ("Je pakket komt vandaag nog.", "out_for_delivery"),
                                  ("UPS-update: Het pakket is afgeleverd", "delivered"),
                                  ("Het staat klaar voor levering!", "delivered")):
            hint = parcels.mail_hint(subject) or "in_transit"
            parcels.apply_hint(parcel, {"hint": hint, "label": subject, "sent": "2026-12-01T10:00:00+00:00"}, False)
            self.assertEqual(parcel["state"], expected)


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
