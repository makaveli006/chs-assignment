import csv
import json
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from ail_2611_takehome_candidate_pack_v2 import SAMPLES
from ail_2611_takehome_candidate_pack_v2.api import create_app
from ail_2611_takehome_candidate_pack_v2.providers import ProviderFailure, ReplayProviders
from ail_2611_takehome_candidate_pack_v2.triage import AdviceResponse, build_report


PART_B = SAMPLES.parent / "partB"


def test_sample_report_groups_and_reconciles_flags():
    result = build_report(PART_B, "replay")
    groups = result["groups"]
    assert result["night"] == "2026-11-26"
    assert (result["flags"], result["meters"]) == (113, 93)
    assert sum(len(group["flags"]) for group in groups) == 113
    assert len({item["id"] for group in groups for item in group["flags"]}) == 113
    plant = next(group for group in groups if group["scope"] == "building")
    assert (plant["building"], len(plant["meter_ids"]), plant["owner"]) == ("Block D", 20, "Plant operator")
    assert plant["tonight"]["unquantified"] == 20
    gateway = next(group for group in groups if group["scope"] == "gateway")
    assert (gateway["gateways"], len(gateway["meter_ids"]), gateway["owner"]) == (["GW-E3"], 12, "Developer")
    floors = next(group for group in groups if group["scope"] == "floor" and "T2" in group["rules"])
    assert floors["floors"] == [3, 4]
    assert len(floors["flags"]) > len(floors["meter_ids"])
    for window in ("tonight", "subtotal"):
        assert sum(Decimal(group[window]["total"]) for group in groups) == Decimal(result[window]["total"])
        assert sum(group[window]["excluded"] for group in groups) == result[window]["excluded"]
    order = [(Decimal(group["tonight"]["total"]), Decimal(group["subtotal"]["total"])) for group in groups]
    assert order == sorted(order, reverse=True)


def write_csv(path: Path, headers: str, rows=()):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers.split(","))
        writer.writerows(rows)


def test_future_night_resets_gaps_deduplication_and_tariff(tmp_path):
    write_csv(tmp_path / "buildings.csv", "building_id,building_name,meters_checked", [("B", "Test building", 50)])
    write_csv(tmp_path / "building_callouts.csv", "night,building_id,rule,meters_flagged,meters_checked")
    write_csv(tmp_path / "meters.csv", "meter_id,building_id,unit,floor,gateway_id,typical_kwh_per_night",
              [(meter, "B", meter, 1, "G", 20) for meter in ("A", "B", "C")])
    readings = [(meter, f"2026-12-{day:02d}", energy, 5, 0.2, 0, 8, 10)
                for meter, history in {"A": [(4, 0), (5, 10), (6, 22), (7, 36), (8, 36), (10, 36)],
                                       "B": [(9, 1000), (10, 500)], "C": [(9, 2), (10, 4)]}.items()
                for day, energy in history]
    write_csv(tmp_path / "readings_last14.csv", "meter_id,night,cooling_kwh,volume_m3,flow_m3h,power_kw,supply_c,return_c",
              readings)
    stale = ("f1", "2026-12-10", "B", "A", "U2", "High", "Values unchanged", 3, "2026-12-08")
    write_csv(tmp_path / "reading_flag.csv", "flag_id,night,building_id,meter_id,rule,severity,message,nights_in_a_row,first_flagged_night", [
        stale, stale, ("f2", "2026-12-10", "B", "A", "E2", "High", "The counter stopped", 3, "2026-12-08"),
        ("f3", "2026-12-10", "B", "B", "R1", "High", "Counter decreased", 1, "2026-12-10"),
        ("f4", "2026-12-10", "B", "C", "F2", "Low", "Flow without temperature difference", 1, "2026-12-10"),
    ])
    tariff = tmp_path / "tariff_EXAMPLE.json"
    tariff.write_text(json.dumps({"label": "Test", "currency": "AED", "cooling_tariff_per_kwh": "0.75"}), encoding="utf-8")
    result = build_report(tmp_path, "replay")
    assert (result["night"], result["flags"], result["input_flag_rows"]) == ("2026-12-10", 4, 5)
    assert Decimal(result["tonight"]["hold"]) == 15
    assert Decimal(result["subtotal"]["under"]) == 9
    assert Decimal(result["subtotal"]["total"]) == 24
    assert result["subtotal"]["excluded"] == 2
    low = next(group for group in result["groups"] if group["rules"] == ["F2"])
    assert Decimal(low["tonight"]["total"]) == 0 and low["tonight"]["unquantified"] == 0


def test_bounded_advice_cannot_add_jobs_or_adjust_amounts(monkeypatch):
    import ail_2611_takehome_candidate_pack_v2.triage as triage

    def invalid(_, candidates):
        assert len(candidates) == 10
        return AdviceResponse.model_validate({"choices": [{"group_id": "fake-meter", "cause_index": 1, "check_index": 1}]})

    monkeypatch.setattr(triage, "advise", invalid)
    fallback = build_report(PART_B, "live", lambda: None)
    reference = build_report(PART_B, "replay")
    assert fallback["advice_status"] == "unavailable"
    assert fallback["groups"] == reference["groups"]

    def valid(_, candidates):
        return AdviceResponse.model_validate({
            "choices": [{"group_id": candidates[0]["group_id"], "cause_index": 1, "check_index": 1}],
        })

    monkeypatch.setattr(triage, "advise", valid)
    assisted = build_report(PART_B, "live", lambda: None)
    assert assisted["advice_status"] == "live"
    assert assisted["groups"][0]["cause"] == "Cause unknown."
    assert assisted["tonight"] == reference["tonight"]
    assert assisted["groups"][0]["meter_ids"] == reference["groups"][0]["meter_ids"]


def test_local_review_preserves_original_and_survives_restart(tmp_path):
    def unavailable():
        raise ProviderFailure("No test credentials.")

    providers = ReplayProviders(SAMPLES / "replay.json", SAMPLES)
    with TestClient(create_app(SAMPLES, tmp_path, providers, "replay", triage_live_provider=unavailable)) as client:
        assert client.get("/triage/runs/latest").json() is None
        response = client.post("/triage/runs", json={"mode": "live"})
        assert response.status_code == 201
        report = response.json()
        assert report["advice_status"] == "unavailable"
        first, second = report["groups"][:2]
        root = f"/triage/runs/{report['id']}/work-orders"
        path = f"{root}/{first['id']}"
        assert client.patch(path, json={"action": "edit", "revision": 0, "text": "  "}).status_code == 422
        assert client.patch(path, json={"action": "edit", "revision": 0, "text": "Check the local display first."}).status_code == 200
        assert client.patch(path, json={"action": "approve", "revision": 0}).status_code == 409
        assert client.patch(path, json={"action": "approve", "revision": 1}).json()["status"] == "approved"
        assert client.patch(f"{root}/{second['id']}", json={"action": "reject", "revision": 0}).json()["status"] == "rejected"
    with TestClient(create_app(SAMPLES, tmp_path, providers, "replay")) as client:
        saved = client.get("/triage/runs/latest").json()
        assert saved["id"] == report["id"]
        first_saved, second_saved = saved["groups"][:2]
        assert first_saved["draft"] == first["draft"]
        assert first_saved["review"]["text"] == "Check the local display first."
        assert first_saved["review"]["status"] == "approved"
        assert second_saved["review"]["status"] == "rejected"
