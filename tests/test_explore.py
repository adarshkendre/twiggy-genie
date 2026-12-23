from conftest import token


def test_explore_matches_city_and_cuisine(client):
    headers = token(client, allergens=["peanuts"])

    def search(**filters):
        response = client.post("/api/search_restaurants", headers=headers, json=filters)
        return response.raise_for_status().json()["restaurants"]

    nearby = search()
    assert nearby and all(r["city"] == "Bengaluru" and r["is_open"] for r in nearby)
    for phrase in ["near me", "Bengaluru", "nearby restaurants", "restaurants in Bangalore"]:
        assert search(query=phrase) == nearby
    south = search(query="South Indian restaurants near me")
    assert south and south == search(cuisine="South Indian")
    for r in south:
        for dish in r["dishes"]:
            assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
    assert not search(query="restaurants in Pune")


def test_explore_explains_unknown_allergy(client):
    h = token(client, allergens=["sesame", "peanuts"])
    result = client.post("/api/search_restaurants", headers=h, json={}).raise_for_status().json()
    assert result["restaurants"] == []
    assert result["unsupported_allergens"] == ["sesame"]


def test_soya_sauce_profile(client):
    for city in ("Bengaluru", "Pune"):
        h = token(client, city=city, diet="nonveg", allergens=["soya sauce"])
        rows = client.post("/api/search_restaurants", headers=h, json={}).json()["restaurants"]
        assert rows and all(r["city"] == city for r in rows)
        for r in rows:
            menu = client.post("/api/get_menu", headers=h, json={"restaurant_id": r["id"]})
            assert all("soy" not in d["allergens"] for d in menu.raise_for_status().json()["dishes"])
