"""The simulator with the payers file that the app really exports."""

import sys
from importlib import import_module
from pathlib import Path

from fastapi.testclient import TestClient

from tests.factories import Factory

sys.path.append(str(Path(__file__).parents[3] / "bank-sim"))


def test_the_simulator_reads_the_payers_export_of_the_app(
    client: TestClient, make: Factory, tmp_path: Path
) -> None:
    organisation = make.organisation()
    collection = make.collection(organisation)
    requests = {make.request(collection, "12.500").reference for _ in range(3)}
    owner = make.caller(client, make.member(organisation))
    response = owner.get(f"/organisations/{organisation.id}/collections/{collection.id}/personal-data")
    assert response.status_code == 200
    path = tmp_path / "payers-export.csv"
    path.write_bytes(response.content)

    payers = import_module("bank_sim.files").read_payers(path)
    assert {payer.code for payer in payers} == requests
    assert {str(payer.amount) for payer in payers} == {"12.500"}
