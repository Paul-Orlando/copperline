def test_health_ok(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_health_503_when_database_cannot_be_opened(make_client, tmp_path):
    # The database's parent "directory" is a regular file, so it can't be created or opened.
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x")
    client = make_client(db_path=str(blocker / "copperline.db"))

    res = client.get("/api/health")
    assert res.status_code == 503
    assert res.json()["status"] != "ok"
