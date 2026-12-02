import pytest

from app import app, get_connection

ELIZABETH = "@I122593541858@"      # Elizabeth Anne Wickham, both parents recorded
THOMAS = "@I122596874619@"         # Thomas Huxtable, married twice
BENEBA = "@I122596874628@"         # Beneba Peddlesden, Thomas's second wife


@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def add(client, person_id, details):
    # send the "add a relative" form, the same way the web page does
    return client.post(f"/person/{person_id}/add", json=details)


def remove_person(person_id):
    # tidy up after a test, so the tests don't leave made-up people in the database
    with get_connection() as conn:
        conn.execute("DELETE FROM family_children WHERE child_id = %s", (person_id,))
        conn.execute("UPDATE families SET father_id = NULL WHERE father_id = %s", (person_id,))
        conn.execute("UPDATE families SET mother_id = NULL WHERE mother_id = %s", (person_id,))
        conn.execute("DELETE FROM people WHERE id = %s", (person_id,))


# ---------- the form is checked first ----------

def test_first_name_is_needed(client):
    response = add(client, THOMAS, {"relation": "son", "forenames": ""})
    assert response.status_code == 400


def test_years_must_be_numbers(client):
    response = add(client, THOMAS, {"relation": "son", "forenames": "Test", "birth": "abc"})
    assert response.status_code == 400


def test_unknown_person_gives_404(client):
    response = add(client, "@NOBODY@", {"relation": "son", "forenames": "Test"})
    assert response.status_code == 404


def test_cant_add_a_second_father(client):
    response = add(client, ELIZABETH, {"relation": "father", "forenames": "Test"})
    assert response.status_code == 400


def test_partner_must_be_opposite_gender(client):
    # Thomas is a father in the data, so he can't have a husband in this version
    response = add(client, THOMAS, {"relation": "husband", "forenames": "Test"})
    assert response.status_code == 400


# ---------- actually adding someone ----------

def test_add_son_with_a_partner(client):
    response = add(client, THOMAS, {
        "relation": "son", "forenames": "Test", "surname": "Huxtable",
        "birth": "1890", "partner": BENEBA,
    })
    assert response.status_code == 200
    new_id = response.get_json()["id"]

    try:
        # the new son should be listed with Thomas and Beneba's children
        data = client.get(f"/person/{THOMAS}").get_json()
        with_beneba = [p for p in data["partnerships"] if p["partner"]["id"] == BENEBA][0]
        child_ids = [child["id"] for child in with_beneba["children"]]
        assert new_id in child_ids
    finally:
        remove_person(new_id)