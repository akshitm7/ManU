import sys

import pytest

import start

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows launcher")


@pytest.fixture
def ran(monkeypatch, tmp_path):
    """Records the commands instead of installing for real. Set ran.fails to make one kind of command fail."""
    class Ran(list):
        fails = None

        def __call__(self, command, **kwargs):
            self.append([str(c) for c in command])
            return int(self.fails is not None and self.fails in self[-1])
    ran = Ran()
    monkeypatch.setattr(start, "HOME", tmp_path)
    monkeypatch.setattr(start, "run", ran)
    return ran


def test_first_start_installs_then_opens_the_app(ran):
    assert start.main(["--no-browser"]) == 0
    assert ["venv" in ran[0], "pip" in ran[1], ran[2][1:]] == [True, True, ["-m", "united", "--no-browser"]]


def test_later_starts_do_not_install(ran):
    start.main([])
    ran.clear()
    assert start.main([]) == 0 and [c[1:] for c in ran] == [["-m", "united"]]


def test_failed_install_is_tried_again(ran, capsys):
    ran.fails = "pip"
    assert start.main([]) == 1 and "Setup did not finish" in capsys.readouterr().out
    assert not any("united" in c for c in ran)
    ran.clear()
    ran.fails = None
    assert start.main([]) == 0 and any("pip" in c for c in ran)


def test_start_at_login_can_be_turned_on_and_off(ran, monkeypatch):
    import winreg
    key = r"Software\UnitedCommandCentreTest"
    monkeypatch.setattr(start, "LOGIN_KEY", key)
    try:
        assert start.main(["--at-login", "on"]) == 0
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            assert winreg.QueryValueEx(k, start.NAME)[0].endswith('pythonw.exe" -m united --no-browser')
        assert start.main(["--at-login", "off"]) == 0 and start.main(["--at-login", "off"]) == 0
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k, pytest.raises(FileNotFoundError):
            winreg.QueryValueEx(k, start.NAME)
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    assert not any("united" in c for c in ran)  # changing the setting does not start the app
