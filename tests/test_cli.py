from pathlib import Path

from typer.testing import CliRunner

from diffmind.cli import app

runner = CliRunner()
FIXTURES = Path(__file__).parent / "fixtures" / "pdfs"


def test_cli_ingest_compare(tmp_path: Path):
    if not (FIXTURES / "policy_v1.pdf").is_file():
        from scripts.gen_fixture_pdfs import main

        main()

    r1 = runner.invoke(
        app,
        ["ingest", str(FIXTURES / "policy_v1.pdf"), "--store", str(tmp_path), "--no-llm", "--json"],
    )
    assert r1.exit_code == 0, r1.output
    import json

    mid = json.loads(r1.stdout)["memory_id"]

    r2 = runner.invoke(
        app,
        [
            "compare",
            mid,
            str(FIXTURES / "policy_v2.pdf"),
            "--store",
            str(tmp_path),
            "--no-llm",
            "--force",
        ],
    )
    assert r2.exit_code == 0, r2.output
    assert "fact_changed" in r2.stdout or "14" in r2.stdout or "Change" in r2.stdout
