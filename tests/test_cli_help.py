from oresme import cli


def test_root_help_groups_the_product_workflow(capsys):
    assert cli.main(["--help"]) == 0
    help_text = capsys.readouterr().out
    for label in ("Start and design:", "Inspect and validate:", "Export and deliver:", "Advanced and research:"):
        assert label in help_text
    for command in ("new <request>", "review <project>", "export <project>",
                    "lab build|raw|compare|report|variant"):
        assert command in help_text


def test_short_help_and_lab_dispatch_remain_compatible(monkeypatch, capsys):
    assert cli.main(["-h"]) == 0
    assert "Start and design:" in capsys.readouterr().out
    seen = {}
    monkeypatch.setattr(cli, "lab_main", lambda argv: seen.setdefault("argv", argv) and 0)
    assert cli.main(["lab", "--help"]) == 0
    assert seen["argv"] == ["--help"]


def test_missing_optional_dependency_gives_install_hint(monkeypatch, capsys):
    from oresme import cli

    def boom(argv=None):
        raise ModuleNotFoundError("No module named 'numpy'", name="numpy")
    monkeypatch.setattr(cli, "_main", boom)
    assert cli.main(["new"]) == 2
    assert "oresme[cad]" in capsys.readouterr().err
