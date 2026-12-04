"""Skill 搜索与安装工具的关键路径测试。"""

import subprocess

from cdex.tools import skill_installer


def test_search_skill_returns_cli_output(monkeypatch):
    calls = []

    def fake_run(arguments, timeout):
        calls.append((arguments, timeout))
        return subprocess.CompletedProcess(arguments, 0, stdout="matching skills", stderr="")

    monkeypatch.setattr(skill_installer, "_run_skills_cli", fake_run)
    search, _ = skill_installer.create_skill_installer_tools()

    assert search.invoke({"query": "pdf"}) == "matching skills"
    assert calls == [(["find", "pdf"], 60)]


def test_skills_cli_decodes_utf8_on_windows(monkeypatch):
    calls = []

    def fake_subprocess_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout="公众号写作", stderr="")

    monkeypatch.setattr(skill_installer.subprocess, "run", fake_subprocess_run)

    result = skill_installer._run_skills_cli(["find", "公众号"], timeout=60)

    assert result.stdout == "公众号写作"
    assert calls[0][1]["encoding"] == "utf-8"
    assert calls[0][1]["errors"] == "replace"


def test_search_skill_handles_missing_stdout(monkeypatch):
    monkeypatch.setattr(
        skill_installer,
        "_run_skills_cli",
        lambda arguments, timeout: subprocess.CompletedProcess(arguments, 1, stdout=None, stderr=None),
    )
    search, _ = skill_installer.create_skill_installer_tools()

    assert search.invoke({"query": "公众号"}) == "搜索命令退出码：1"


def test_install_skill_copies_into_cdex_user_skills(monkeypatch, tmp_path):
    user_skills = tmp_path / "user-skills"
    source = tmp_path / ".agents" / "skills" / "pdf-helper"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("---\nname: pdf-helper\n---\n", encoding="utf-8")
    monkeypatch.setattr(skill_installer, "USER_SKILLS_ROOT", user_skills)
    monkeypatch.setattr(skill_installer.Path, "home", lambda: tmp_path)
    calls = []

    def fake_run(arguments, timeout):
        calls.append((arguments, timeout))
        return subprocess.CompletedProcess(arguments, 0, stdout="installed", stderr="")

    monkeypatch.setattr(skill_installer, "_run_skills_cli", fake_run)
    _, install = skill_installer.create_skill_installer_tools()

    result = install.invoke({"owner_repo": "example/skills", "skill_name": "pdf-helper"})

    assert result["status"] == "ok"
    assert (user_skills / "pdf-helper" / "SKILL.md").is_file()
    assert calls == [(["add", "example/skills", "--skill", "pdf-helper", "-g", "-y"], 120)]


def test_install_skill_rejects_existing_or_invalid_target(monkeypatch, tmp_path):
    monkeypatch.setattr(skill_installer, "USER_SKILLS_ROOT", tmp_path)
    (tmp_path / "existing").mkdir()
    _, install = skill_installer.create_skill_installer_tools()

    assert install.invoke({"owner_repo": "example/skills", "skill_name": "existing"})["status"] == "error"
    assert install.invoke({"owner_repo": "example/skills", "skill_name": "../escape"})["status"] == "error"
    assert install.invoke({"owner_repo": "bad-repo", "skill_name": "valid"})["status"] == "error"
