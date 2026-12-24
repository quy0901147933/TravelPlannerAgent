from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from pydantic import ValidationError

from travel_planner.browser.blablacar_controls import (
    ENTRY_URL,
    BlaBlaCarSearchRequest,
    matches_search_url,
    matches_trip_url,
    sanitize_trip_url,
)
from travel_planner.browser.blablacar_workflow import (
    classify_blablacar_round_trip_reopen,
    run_blablacar_b19,
    validate_blablacar_leg,
)
from travel_planner.browser.controller import BrowserController, SessionState
from travel_planner.browser.guide_storage import (
    BlaBlaCarGuide,
    BlaBlaCarStep,
    load_blablacar_guide,
    save_blablacar_guide,
)


def _sample_leg(origin: str, dest: str, day: date, trip_id: str, card_cents: int, detail_eur: str, *, fee_included=None, adults=2):
    trip_url = (
        f"https://www.blablacar.fr/trip?source=PRO_PARTNER"
        f"&id={trip_id}%7C{day}%7C{day}%7CZYR%7CXPB"
        f"&pro_partner_id=OUIBUS&requested_seats={adults}&search_uuid=abc"
    )
    return {
        "status": "detail_read",
        "card": {
            "trip_id": trip_id,
            "departure": day.isoformat(),
            "departure_time": "06:40",
            "label": f"{origin} → {dest}",
            "party_price_cents": card_cents,
            "trip_url": trip_url,
            "clean_trip_url": sanitize_trip_url(trip_url),
        },
        "detail": {
            "carrier": "BlaBlaCar Bus",
            "trip_id": trip_id,
            "departure": day.isoformat(),
            "departure_time": "06:40",
            "arrival_time": "10:30",
            "origin_station": f"{origin} Gare du Midi",
            "destination_station": f"{dest} Bercy-Seine",
            "adults": adults,
            "party_total": detail_eur,
            "passenger_amounts": [],
            "fee_included": fee_included,
            "fee_lines": [],
            "conditional_fees": ["Des frais peuvent s’appliquer."],
            "availability": "available",
            "stopped_before_booking": True,
            "station_order_valid": True,
        },
    }


class _FakeLegController:
    def __init__(self, steps_seq, leg_data, probe, *, on_handoff=None):
        self.state = SessionState.ACTIVE
        self.tab_open = True
        self.handoff_reason = None
        self._steps = iter(steps_seq)
        self._leg_data = leg_data
        self._probe = probe
        self._on_handoff = on_handoff
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.closed = True

    def attach_blablacar(self, endpoint, goal, *, new_tab=True):
        return "tab"

    def blablacar_steps(self, tab_id):
        return next(self._steps, ())

    def act_blablacar(self, tab_id, step, *, deadline):
        return None

    def read_blablacar_leg(self, tab_id, *, timeout=15.0):
        return self._leg_data

    def probe_blablacar_reopen(self, tab_id, clean_trip_url, expected):
        return self._probe

    def blablacar_detail_matches(self, tab_id, expected):
        return True

    def handoff(self, *, terminal=False):
        self.state = SessionState.HANDED_OFF
        if self._on_handoff:
            self._on_handoff()


class TestBlaBlaCarB19(unittest.TestCase):
    def setUp(self):
        self.out_day = date(2031, 1, 7)
        self.in_day = date(2031, 1, 9)
        self.steps = ("origin", "destination", "departure_date", "passengers", "submit")

    def test_url_validators_and_sanitizer(self):
        goal = BlaBlaCarSearchRequest("Bruxelles", "Paris", self.out_day, 2)
        good_search = (
            "https://www.blablacar.fr/search?fn=Bruxelles%2C+Belgique&tn=Paris%2C+France"
            f"&db={self.out_day}&seats=2&transport_type=BUS&p0%5Bac%5D=adult&p1%5Bac%5D=adult"
            "&from_place_id=abc&search_uuid=u1"
        )
        self.assertTrue(matches_search_url(good_search, goal))
        self.assertFalse(matches_search_url(good_search.replace("seats=2", "seats=1"), goal))
        self.assertFalse(matches_search_url(good_search.replace("transport_type=BUS", "transport_type=CARPOOL"), goal))
        self.assertFalse(matches_search_url(good_search.replace("https://www.blablacar.fr", "https://evil.example"), goal))

        raw_trip = (
            f"https://www.blablacar.fr/trip?source=PRO_PARTNER&id=50326%7C{self.out_day}%7C{self.out_day}%7CZYR%7CXPB"
            "&pro_partner_id=OUIBUS&requested_seats=2&search_uuid=u1&search_flow_uuid=u2"
        )
        self.assertTrue(matches_trip_url(raw_trip, trip_id="50326", departure=self.out_day, adults=2))
        self.assertFalse(matches_trip_url(raw_trip.replace("OUIBUS", "BUSFOR"), trip_id="50326", departure=self.out_day, adults=2))
        clean = sanitize_trip_url(raw_trip)
        self.assertNotIn("search_uuid", clean)
        self.assertNotIn("search_flow_uuid", clean)

    def test_cdp_document_guard_blocks_extra_and_checkout_navs(self):
        goal = BlaBlaCarSearchRequest("Bruxelles", "Paris", self.out_day, 2)
        ctrl = BrowserController()
        ctrl._blablacar_goal = goal
        ctrl._cdp_session = session = Mock()
        ctrl._cdp_main_frame = "main"
        ctrl._blablacar_opening = True

        def hit(frame, url, method="GET"):
            ctrl._guard_cdp_document({"frameId": frame, "requestId": "r", "request": {"method": method, "url": url}})
            return session.send.call_args.args[0]

        self.assertEqual(hit("main", ENTRY_URL), "Fetch.continueRequest")
        self.assertEqual(hit("main", ENTRY_URL), "Fetch.failRequest")
        search_url = (
            "https://www.blablacar.fr/search?fn=Bruxelles&tn=Paris"
            f"&db={self.out_day}&seats=2&transport_type=BUS&p0%5Bac%5D=adult&p1%5Bac%5D=adult"
        )
        ctrl._cdp_search_armed = True
        self.assertEqual(hit("other", search_url), "Fetch.failRequest")
        self.assertEqual(hit("main", search_url, "POST"), "Fetch.failRequest")
        self.assertEqual(hit("main", "https://www.blablacar.fr/checkout"), "Fetch.failRequest")
        self.assertEqual(hit("main", search_url), "Fetch.continueRequest")
        self.assertEqual(hit("main", search_url), "Fetch.failRequest")

    def test_guide_schema_and_atomic_save(self):
        guide = BlaBlaCarGuide(
            version=1,
            steps=tuple(BlaBlaCarStep(action=s, learned_by="groq") for s in self.steps),
        )
        with self.assertRaises(ValidationError):
            BlaBlaCarGuide(version=1, steps=guide.steps[:-1])
        with self.assertRaises(ValidationError):
            BlaBlaCarGuide(version=1, steps=guide.steps + (BlaBlaCarStep(action="submit", learned_by="groq"),))

        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def write():
                try:
                    save_blablacar_guide(guide, root=root)
                    return True
                except FileExistsError:
                    return False

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(lambda _: write(), range(2))), [False, True])
            self.assertEqual(load_blablacar_guide(root=root), guide)

    def test_b12_prevents_double_multiplying_party_price_and_rejects_mismatch(self):
        goal = BlaBlaCarSearchRequest("Bruxelles", "Paris", self.out_day, 2)
        ok = validate_blablacar_leg(goal, _sample_leg("Bruxelles", "Paris", self.out_day, "50326", 3998, "39.98"))
        self.assertEqual(ok["status"], "verified")
        self.assertEqual(ok["party_total_eur"], "39.98")
        self.assertEqual(ok["fees_check"], "unverified")

        bad = validate_blablacar_leg(goal, _sample_leg("Bruxelles", "Paris", self.out_day, "50326", 3998, "39.99"))
        self.assertEqual(bad["status"], "mismatch")
        self.assertEqual(bad["total_check"], "mismatch")

    def test_reopen_matrix(self):
        full = {"probe_status": "full_verified", "http_status": 200}
        blocked = {"probe_status": "http_403", "http_status": 403}
        search_only = {"probe_status": "search_only", "http_status": 200}

        r_full = classify_blablacar_round_trip_reopen(full, full, outbound_tab_ok=True, inbound_tab_ok=True)
        self.assertEqual((r_full["reopen_status"], r_full["label"]), ("verified", "Đặt vé"))

        r_403 = classify_blablacar_round_trip_reopen(blocked, full, outbound_tab_ok=True, inbound_tab_ok=True)
        self.assertEqual((r_403["reopen_status"], r_403["label"]), ("unverified", "Tiếp tục trong tab đang mở"))

        r_search = classify_blablacar_round_trip_reopen(search_only, search_only, outbound_tab_ok=False, inbound_tab_ok=False)
        self.assertEqual((r_search["reopen_status"], r_search["label"]), ("verified", "Tra cứu"))

    def test_learn_saves_guide_and_inbound_uses_zero_groq(self):
        out_leg = _sample_leg("Bruxelles", "Paris", self.out_day, "50326", 3998, "39.98")
        in_leg = _sample_leg("Paris", "Bruxelles", self.in_day, "1466", 4998, "49.98")
        seq = [
            ("cookies",),
            ("partner_accommodation",),
            ("origin", "destination", "departure_date", "passengers"),
            ("destination", "departure_date", "passengers"),
            ("departure_date", "passengers"),
            ("passengers",),
            ("submit",),
        ]
        probe_403 = {"probe_status": "http_403", "http_status": 403}
        ctrls = iter([
            _FakeLegController(seq, out_leg, probe_403),
            _FakeLegController(seq, in_leg, probe_403),
        ])
        replies = iter(self.steps)

        def ask(messages, timeout):
            return json.dumps({"kind": "click", "element_id": next(replies)})

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            res = run_blablacar_b19(
                "http://127.0.0.1:63127",
                outbound=self.out_day,
                inbound=self.in_day,
                adults=2,
                mode="learn",
                ask=ask,
                guide_root=root,
                controller_factory=lambda: next(ctrls),
            )
            self.assertEqual(res["status"], "verified")
            self.assertEqual(res["model_calls"], 5)
            self.assertEqual(res["tavily_calls"], 0)
            self.assertEqual(res["round_trip_party_total_eur"], "89.96")
            self.assertEqual(res["reopen"]["reopen_status"], "unverified")
            self.assertEqual(res["reopen"]["label"], "Tiếp tục trong tab đang mở")
            saved = load_blablacar_guide(root=root)
            self.assertIsNotNone(saved)
            self.assertEqual(tuple(s.action for s in saved.steps), self.steps)

            # Replay reversed route with ask=None -> 0 Groq calls
            rev_in_day = date(2031, 1, 12)
            ctrls_rep = iter([
                _FakeLegController(seq, _sample_leg("Paris", "Bruxelles", self.in_day, "1466", 4998, "49.98"), {"probe_status": "full_verified", "http_status": 200}),
                _FakeLegController(seq, _sample_leg("Bruxelles", "Paris", rev_in_day, "50326", 3998, "39.98"), {"probe_status": "full_verified", "http_status": 200}),
            ])
            rep = run_blablacar_b19(
                "http://127.0.0.1:63127",
                origin="Paris",
                destination="Bruxelles",
                outbound=self.in_day,
                inbound=rev_in_day,
                adults=2,
                mode="replay",
                ask=None,
                guide_root=root,
                controller_factory=lambda: next(ctrls_rep),
            )
            self.assertEqual(rep["status"], "verified")
            self.assertEqual(rep["model_calls"], 0)
            self.assertEqual(rep["tavily_calls"], 0)

    def test_repair_fail_closed_and_save_v2_after_close(self):
        out_leg = _sample_leg("Bruxelles", "Paris", self.out_day, "50326", 3998, "39.98")
        in_leg = _sample_leg("Paris", "Bruxelles", self.in_day, "1466", 4998, "49.98")
        new_order = ("passengers", "origin", "destination", "departure_date", "submit")
        seq = [
            ("origin", "destination", "departure_date", "passengers"),
            ("origin", "destination", "departure_date"),
            ("destination", "departure_date"),
            ("departure_date",),
            ("submit",),
        ]
        probe_ok = {"probe_status": "full_verified", "http_status": 200}

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            v1 = BlaBlaCarGuide(version=1, steps=tuple(BlaBlaCarStep(action=s, learned_by="groq") for s in self.steps))
            save_blablacar_guide(v1, root=root)

            # Fail-closed branch
            ctrls_fail = iter([_FakeLegController(seq, out_leg, probe_ok), _FakeLegController(seq, in_leg, probe_ok)])
            replies_fail = iter(new_order)
            res_fail = run_blablacar_b19(
                "http://127.0.0.1:63127",
                outbound=self.out_day,
                inbound=self.in_day,
                mode="repair",
                ask=lambda m, t: json.dumps({"kind": "click", "element_id": next(replies_fail)}),
                guide_root=root,
                repair_regression=lambda proposed: (True, False),
                controller_factory=lambda: next(ctrls_fail),
            )
            self.assertEqual(res_fail["status"], "repair_regression_failed")
            self.assertIsNone(load_blablacar_guide(root=root, version=2) if (root / "blablacar" / "workflow_v2.json").exists() else None)
            self.assertEqual(load_blablacar_guide(root=root).version, 1)

            # Success branch: regression runs strictly AFTER both controllers closed
            created = []
            def make_ctrl(data):
                c = _FakeLegController(seq, data, probe_ok)
                created.append(c)
                return c
            ctrls_ok = iter([make_ctrl(out_leg), make_ctrl(in_leg)])
            replies_ok = iter(new_order)
            def check_closed(proposed):
                self.assertTrue(all(c.closed for c in created))
                return (True, True)
            res_ok = run_blablacar_b19(
                "http://127.0.0.1:63127",
                outbound=self.out_day,
                inbound=self.in_day,
                mode="repair",
                ask=lambda m, t: json.dumps({"kind": "click", "element_id": next(replies_ok)}),
                guide_root=root,
                repair_regression=check_closed,
                controller_factory=lambda: next(ctrls_ok),
            )
            self.assertEqual(res_ok["status"], "verified")
            self.assertEqual(res_ok["guide_version"], 2)
            self.assertEqual(load_blablacar_guide(root=root, version=1), v1)
            self.assertEqual(load_blablacar_guide(root=root, version=2).version, 2)
