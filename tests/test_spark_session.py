"""The local test Spark session behaves like Fabric Runtime 2.0 where it matters (T075, ADR-024)."""


def test_session_matches_fabric_settings(spark):
    # Fabric keeps ANSI mode off on Runtime 2.0; open-source Spark 4.1 turns it on by default.
    assert spark.conf.get("spark.sql.ansi.enabled") == "false"
    assert spark.conf.get("spark.sql.session.timeZone") == "UTC"  # env_citibike (T009)
    assert spark.version.startswith("4.1.")  # Runtime 2.0 is Spark 4.1


def test_ansi_off_casts_bad_text_to_null(spark):
    # The behaviour the setting changes: with ANSI on this cast raises an error instead.
    assert spark.sql("select cast('abc' as int) as x").first()["x"] is None
