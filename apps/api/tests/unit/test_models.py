from app.models.competition import Match, OfficialResult


def test_match_table_does_not_contain_result_columns() -> None:
    match_columns = set(Match.__table__.columns.keys())
    assert not any(column.startswith("score") for column in match_columns)
    assert OfficialResult.__tablename__ == "official_results"
    assert "match_id" in OfficialResult.__table__.columns
