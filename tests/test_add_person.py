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


def remove(client, person_id):
    # the same request the "Remove this person" button sends
    return client.delete(f"/person/{person_id}")


def clear_changelog(person_id):
    # the tests' made-up people shouldn't show up in the real changelog
    with get_connection() as conn:
        conn.execute("DELETE FROM changes WHERE person_id = %s", (person_id,))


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
        # tidy up, so the tests don't leave made-up people in the database
        remove(client, new_id)
        clear_changelog(new_id)


# ---------- removing someone ----------

def test_cant_remove_people_from_the_spreadsheet(client):
    response = remove(client, THOMAS)
    assert response.status_code == 400


def test_removed_person_is_gone(client):
    new_id = add(client, THOMAS, {"relation": "son", "forenames": "Test", "partner": BENEBA}).get_json()["id"]

    response = remove(client, new_id)
    assert response.status_code == 200

    # they shouldn't exist any more, or be listed as Thomas's child
    assert client.get(f"/person/{new_id}").status_code == 404
    data = client.get(f"/person/{THOMAS}").get_json()
    for partnership in data["partnerships"]:
        for child in partnership["children"]:
            assert child["id"] != new_id

    clear_changelog(new_id)


# ---------- the changelog ----------

def test_changelog_page_loads(client):
    response = client.get("/changelog")
    assert response.status_code == 200
    assert b"Changelog" in response.data


def test_adding_and_removing_shows_in_changelog(client):
    new_id = add(client, THOMAS, {"relation": "son", "forenames": "Logtest", "partner": BENEBA}).get_json()["id"]
    remove(client, new_id)

    page = client.get("/changelog").data
    assert b"Added Logtest as the son of Thomas Huxtable" in page
    assert b"Removed Logtest" in page

    clear_changelog(new_id)