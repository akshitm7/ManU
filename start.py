"""Start the app: `python start.py`. The first start also installs it.

`python start.py --at-login on` (or `off`) starts it quietly each time you log in to Windows.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOME = Path.home() / ".united"  # outside the project folder, which syncs to OneDrive
NAME = "United command centre"
LOGIN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def run(command: list, **kwargs) -> int:
    process = subprocess.Popen(command, **kwargs)
    while True:
        try:
            return process.wait()
        except KeyboardInterrupt:  # Ctrl+C reaches the app too, so let it close properly
            pass


def install(python: Path) -> bool:
    print("Setting up for the first time. This takes a few minutes.", flush=True)
    if not python.exists() and run([sys.executable, "-m", "venv", HOME / "venv"]):
        return False
    return not run([python, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-e", f"{ROOT}[dev]"])


def start_at_login(on: bool) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, LOGIN_KEY) as key:
        if on:
            python = HOME / "venv" / "Scripts" / "pythonw.exe"  # runs without a window
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{python}" -m united --no-browser')
            print("The app will start when you log in. Open http://127.0.0.1:8717 any time.")
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass
            print("The app will not start when you log in.")


def main(args: list[str]) -> int:
    if args[:1] == ["--at-login"] and args[1:] not in (["on"], ["off"]):
        print("Use --at-login on, or --at-login off.")
        return 2
    if args == ["--at-login", "off"]:
        start_at_login(False)
        return 0
    python, installed = HOME / "venv" / "Scripts" / "python.exe", HOME / "installed"
    if not installed.exists():
        if sys.version_info < (3, 13):
            print("This needs Python 3.13 or newer.")
            return 1
        if not install(python):
            print("Setup did not finish. Check your internet connection, then start this again.")
            return 1
        installed.parent.mkdir(exist_ok=True)
        installed.touch()
    if args[:1] == ["--at-login"]:
        start_at_login(True)
        return 0
    return run([python, "-m", "united", *args], cwd=ROOT)


if __name__ == "__main__":
    code = main(sys.argv[1:])
    if code and sys.stdin and sys.stdin.isatty():
        input("Press Enter to close.")  # a double-clicked window would vanish before the message is read
    sys.exit(code)
