from app.evaluation.windows_compatibility import run_temporary_filesystem_probe


def test_temporary_filesystem_probe_uses_registered_tools_and_verifies_results():
    report = run_temporary_filesystem_probe()
    assert report["provenance"] == "live_local_filesystem"
    assert report["passed"] == 6
    assert report["unsupported"] == 2
    assert all(row["verified"] for row in report["records"] if row["execution_status"] != "unsupported")
    assert all("text" not in row for row in report["records"])
    assert "initial-edited" not in str(report)
