"""One payment from start to finish, through the real routes and the real worker."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.factories import Factory


def test_sample_data_is_matched_as_described(
    client: TestClient, make: Factory, run_jobs: Callable[[], int]
) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    base = f"/organisations/{organisation.id}"

    created = owner.post(f"{base}/sample-data")
    assert created.status_code == 201, created.text
    assert run_jobs() >= 2

    assert owner.get(f"{base}/review/counts").json() == {"suggested": 3, "unmatched": 1, "dismissed": 0}
    dashboard = owner.get(f"{base}/dashboard").json()
    assert dashboard["totals"]["collected"] == "30.000"
    assert dashboard["counts"]["paid"] == 2
    reconciliation = owner.get(f"{base}/reports/reconciliation").json()
    assert reconciliation["difference"] == "0.000"
    assert owner.get(f"{base}/audit-events/verify").json()["intact"] is True


def test_a_second_run_changes_nothing(client: TestClient, make: Factory, run_jobs: Callable[[], int]) -> None:
    organisation = make.organisation()
    owner = make.caller(client, make.member(organisation))
    base = f"/organisations/{organisation.id}"
    owner.post(f"{base}/sample-data")
    run_jobs()
    assert owner.post(f"{base}/sample-data").json()["error"]["code"] == "organisation_not_empty"
    assert run_jobs() == 0
