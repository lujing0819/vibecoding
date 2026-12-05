from cdex.cli import _print_progress


def test_cli_formats_engine_progress_events(capsys):
    _print_progress({"type": "tool_start", "mode": "普通模式", "tool": "read_file"})
    _print_progress({
        "type": "tool_end",
        "mode": "普通模式",
        "tool": "read_file",
        "status": "success",
    })

    output = capsys.readouterr().out
    assert "[普通模式][调用工具] read_file: 执行中" in output
    assert "[普通模式][工具状态] read_file: 成功" in output


def test_cli_accepts_legacy_web_flag(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("sys.argv", [
        "cdex", "--web", "--project", str(tmp_path), "--host", "0.0.0.0", "--port", "9000",
    ])
    monkeypatch.setattr("cdex.web_cli.run", lambda **kwargs: calls.append(kwargs))

    from cdex.cli import main

    main()

    assert calls == [{"project": tmp_path, "host": "0.0.0.0", "port": 9000}]
