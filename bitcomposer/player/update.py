"""The player's update check and its UPDATE button.

Releases are read from GitHub; a newer one is offered. The update itself
goes through whatever installed the player: pipx (the Linux path, and
Windows with Python) reinstalls the exact version, with the import extra
when the emulator is installed so it follows the release, and the player
restarts;
the Windows executable downloads bitComposer-setup.exe from the release and
runs it quietly, then quits so the installer can replace the files and
start the new player. The Windows zip, which runs without installing, is
sent to the release page for the new zip. A checkout
or a plain pip install is told what to run instead. A pre-release player
sees pre-releases; a release player sees releases only, unless its
CANDIDATES setting asks for them too (for trying a release candidate).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from . import said

RELEASES_URL = "https://api.github.com/repos/CatDogBark/bitComposer/releases?per_page=10"
RELEASES_PAGE = "https://github.com/CatDogBark/bitComposer/releases"
INSTALLER_NAME = "bitComposer-setup.exe"
PACKAGE = "bitcomposer"
EXTRA = "import"             # the extra that brings the emulator (pyproject.toml)
EMULATOR = "bitcomposer-emu"
BUILD_HELP = "https://github.com/CatDogBark/bitComposer/blob/main/CONTRIBUTING.md"   # building it from source
DOWNLOAD_TIMEOUT = 30        # seconds the installer's download waits for its next bytes before it gives up

# Why the last check could not say whether a newer release exists (an
# exception), or None when it could. newer_release keeps its answer, a
# release or None, and the player reads this beside it for SET > UPDATES.
last_error = None


def parse_version(text: str) -> tuple:
    """'1.2.3' -> (1, 2, 3, inf) and '1.2.3rc2' -> (1, 2, 3, 2): a release
    sorts above its own candidates, candidates by their number."""
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)(?:(?:rc|b|a)(\d+))?$", text.strip())
    if not m:
        return ()
    nums = tuple(int(x) for x in m.groups()[:3])
    pre = m.group(4)
    return nums + ((int(pre),) if pre is not None else (float("inf"),))


def is_prerelease(text: str) -> bool:
    v = parse_version(text)
    return bool(v) and v[3] != float("inf")


def local_release(path: str, current: str) -> dict:
    """A stand-in newer release made from a file on this machine, for trying
    the UPDATE button without publishing a release: a setup.exe for the
    Windows build (`bitComposer.exe --try-update setup.exe`, downloaded as a
    file:// URL like any other), or a wheel for a pipx install
    (`bitcomposer-player --try-update bitcomposer-X.whl`, installed by spec)."""
    p = Path(path).expanduser().resolve()
    # a wheel's name carries its version (bitcomposer-1.0.0-py3-none-any.whl)
    parts = p.name.split("-")
    version = parts[1] if p.suffix.lower() == ".whl" and len(parts) > 2 else current
    rel = {"version": f"{version} (test)", "tag": "local", "page": p.parent.as_uri(), "installer": None}
    if p.suffix.lower() == ".exe":
        rel["installer"] = p.as_uri()
    else:
        rel["spec"] = str(p)
    return rel


def tls_context():
    """How the check and the download verify GitHub. On Windows, through
    Windows itself (truststore): Python's own verification reads the roots
    already in the Windows store, and a fresh Windows 11 lacks the one
    GitHub's API chains to, which Windows fetches only when asked through
    its own verification (as Edge and PowerShell do). Elsewhere, and where
    truststore is not installed (a pip install without it), None: Python's
    own, as before."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import ssl
        import truststore
    except ImportError:
        return None
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _open(url: str, timeout: float):
    ctx = tls_context()
    return urllib.request.urlopen(url, timeout=timeout, **({"context": ctx} if ctx is not None else {}))


def failure_reason(e: BaseException) -> str:
    """A failed check in a few plain words for SET > UPDATES: the
    exception's own text (for a certificate, a line of OpenSSL's) says
    little to most people."""
    import socket
    import ssl
    import urllib.error
    if isinstance(e, urllib.error.HTTPError):
        return f"GitHub answered with error {e.code}"
    cause = e.reason if isinstance(e, urllib.error.URLError) and isinstance(e.reason, BaseException) else e
    # The order matters: each of these is an OSError, and a certificate error a ValueError too.
    if isinstance(cause, ssl.SSLCertVerificationError):
        return "the connection to GitHub could not be verified"
    if isinstance(cause, ssl.SSLError):
        return "the secure connection to GitHub failed"
    if isinstance(cause, TimeoutError):
        return "GitHub did not answer in time"
    if isinstance(cause, socket.gaierror):
        return "GitHub could not be found: this computer may be offline"
    if isinstance(cause, OSError):
        return "GitHub could not be reached"
    if isinstance(cause, ValueError):
        return "GitHub's answer could not be read"
    text = str(cause).strip()
    return text.splitlines()[0][:120] if text else type(cause).__name__


def newer_release(current: str, fetch=None, prereleases: bool = False) -> dict | None:
    """The newest release above `current`, as {"version", "tag", "page",
    "installer"} or None: release candidates too when `current` is one, or
    when asked (SET > CANDIDATES). None also when the check failed, which
    it says in last_error. fetch(url) -> bytes is
    replaceable for tests."""
    global last_error
    last_error = None
    fetch = fetch or (lambda url: _open(url, 6).read())
    try:
        releases = json.loads(fetch(RELEASES_URL).decode("utf-8"))
    except Exception as e:
        last_error = e
        return None
    cur = parse_version(current)
    want_pre = prereleases or is_prerelease(current)
    best = None
    for r in releases:
        if r.get("draft"):
            continue
        if r.get("prerelease") and not want_pre:
            continue
        v = parse_version(r.get("tag_name", ""))
        if not v or v <= cur:
            continue
        if best is None or v > parse_version(best["tag"]):
            installer = next((a.get("browser_download_url") for a in r.get("assets", []) if a.get("name") == INSTALLER_NAME), None)
            best = {"version": r["tag_name"].lstrip("v"), "tag": r["tag_name"], "page": r.get("html_url", RELEASES_PAGE),
                    "installer": installer}
    return best


def install_kind() -> str:
    """How this player was installed: "frozen" (the Windows executable, by
    the installer), "portable" (the Windows executable from the zip, which
    runs without installing), "pipx" (a pipx venv), or "other" (a checkout,
    a plain pip). The installed copy has Inno's uninstaller beside the exe
    (installer.iss leaves it in the program's folder: unins000.exe, the
    number Inno's own) and the zip has none: its UPDATE running the
    installer put a second, installed copy beside it and left itself as it
    was. pipx is told
    by the metadata file it keeps at its venv's root: the venv's python is a
    link to the system one, so where the interpreter lives says nothing
    (that check, through resolve(), called every pipx install "other")."""
    if getattr(sys, "frozen", False):
        return "frozen" if any(Path(sys.executable).parent.glob("unins???.exe")) else "portable"
    if (Path(sys.prefix) / "pipx_metadata.json").exists():
        return "pipx"
    return "other"


def emulator_installed() -> bool:
    """Whether the emulator's package is in this environment, at any
    version. By its presence, not by emulate.available(): an emulator
    older than the release asks for is exactly the one an update must
    move, and available() says no to it."""
    from importlib import metadata
    try:
        metadata.distribution(EMULATOR)
        return True
    except metadata.PackageNotFoundError:
        return False


def update_spec(version: str, emulator: bool | None = None) -> str:
    """What pipx is asked for: the exact version, with the import extra when
    the emulator is installed here (emulator=True asks for it regardless:
    the LIBRARY screen's GET THE EMULATOR). pipx install --force keeps the
    venv and what is in it, so the emulator would survive an update without
    the extra; but pip would never move it to what the new release asks for,
    and pipx remembers only the last spec it was given, so a later
    `pipx reinstall` (a new system Python) would rebuild without it. With
    the extra in the spec, both follow the release."""
    name = f"{PACKAGE}[{EXTRA}]" if (emulator_installed() if emulator is None else emulator) else PACKAGE
    return f"{name}=={version}"


def pipx_command():
    import shutil
    pipx = shutil.which("pipx")
    if pipx:
        return [pipx]
    # pipx's own interpreter runs it as a module when the command is not on PATH
    home = Path.home()
    for cand in (home / ".local/bin/pipx", home / ".local/bin/pipx.exe"):
        if cand.exists():
            return [str(cand)]
    return None


# pipx --verbose prefixes its own log lines with the function they came from;
# the update screen shows the message. Pictographs are dropped too: the
# window's font has none.
_PIPX_PREFIX = re.compile(r"^pipx >\([\w.]+:\d+\): ")
_PICTOGRAPHS = re.compile("[\u2600-\u27bf\ufe0f\U0001f000-\U0001ffff]")


def clean_line(line: str) -> str:
    return _PICTOGRAPHS.sub("", _PIPX_PREFIX.sub("", line.rstrip())).rstrip()


def download(url: str, target: Path, report, stop=None, opener=None) -> bool:
    """url into target, each 5% said to report as the update screen's
    progress. A connection that sends nothing for DOWNLOAD_TIMEOUT seconds
    raises: urlretrieve, used before, has no timeout, so a stalled download
    held the update screen, which had no way out while it ran, until the
    player was quit from the tray. stop (an Event, STOP on the screen) ends
    it between blocks: False. opener(url, timeout=) is replaceable for tests."""
    opener = opener or _open
    with opener(url, timeout=DOWNLOAD_TIMEOUT) as resp, open(target, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        got, shown = 0, -1
        while True:
            if stop is not None and stop.is_set():
                return False
            block = resp.read(1 << 16)
            if not block:
                break
            out.write(block)
            got += len(block)
            if total > 0:
                pct = int(min(got, total) * 100 / total)
                if pct >= shown + 5 or pct == 100:
                    shown = pct
                    report(f"  {pct:3d}%   {got / 1e6:5.1f} of {total / 1e6:.1f} MB", min(got, total) / total)
    if total > 0 and got < total:             # as urlretrieve did: a download cut short is not an installer
        raise OSError(f"the download ended at {got} of {total} bytes")
    return True


def apply_update(release: dict, report, restart=None, stop=None) -> bool:
    """Do the update. report(text, progress) gives the update screen a log
    line and, when known, how far along it is (0 to 1; None: still going).
    stop, an Event, ends the Windows build's download (download); pipx is
    never stopped part way. Returns True when the player should quit (an
    installer or a restart is taking over)."""
    kind = install_kind()
    if kind == "frozen":
        url = release.get("installer")
        if not url:
            report(f"no installer on release {release['tag']}: {release['page']}", None)
            return False
        # The installer goes where the player that it starts removes it
        # (remove_leftover_installer); a download stopped or failed goes at
        # once. Each update had left its 57 MB behind.
        target = Path(tempfile.gettempdir()) / INSTALLER_NAME
        try:
            report(f"downloading {url}", 0.0)
            if not download(url, target, report, stop):
                _remove(target)
                report("download stopped; the player is unchanged", None)
                return False
            report("starting the installer: it shows its own progress, then reopens bitComposer", 1.0)
            # Quietly (a progress window, no questions), closing this player,
            # then starting the new one (installer.iss). startfile, not Popen:
            # an all-users install needs the elevation prompt, which only the
            # shell raises.
            os.startfile(str(target), "open", "/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RELAUNCH=1")  # noqa: S606
            return True
        except Exception as e:
            _remove(target)
            report(f"update failed: {said(e)}", None)
            report(f"get it at {release['page']}", None)
            return False
    if kind == "portable":
        report("this is the copy that runs without installing (the zip): the installer would put a second, "
               "installed copy beside it and leave this one as it is,", None)
        report(f"so get the new zip from the release page: {release['page']}", None)
        return False
    if kind == "pipx":
        cmd = pipx_command()
        spec = release.get("spec") or update_spec(release["version"])
        if not cmd:
            report(f"pipx not found; run:  pipx install --force {spec}", None)
            return False
        report("$ pipx install --force " + spec, None)
        code, missing = _pipx_install(cmd, spec, report)
        if code and missing:
            # pip keeps PyPI's list of versions for a while, and a list saved
            # before this release went up does not have it: on 1.0.0 the
            # player saw the release on GitHub while pip's saved list ended
            # at rc6. Once more without pip's saved copies. Not every time:
            # they are also what spares an update downloading Qt again.
            report("pip's saved list of PyPI's versions is older than this release; asking PyPI again", None)
            report("$ PIP_NO_CACHE_DIR=1 pipx install --force " + spec, None)
            code, missing = _pipx_install(cmd, spec, report, PIP_NO_CACHE_DIR="1")
        if code is None:
            return False
        if code != 0:
            if missing:
                report(f"PyPI does not list {release['version']} yet; that can take a few minutes after a release, "
                       "so try UPDATE again later", None)
            report(f"pipx exited with {code}; the player is unchanged", None)
            return False
        report(f"updated to {release['version']}; restarting", 1.0)
        if restart:
            restart()
        return True
    report("this copy was not installed by pipx or the installer (a checkout, or a plain pip),", None)
    report(f"so update it the way it was installed. The release: {release['page']}", None)
    return False


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def remove_leftover_installer() -> None:
    """The installer an UPDATE downloaded, still in the temporary folder:
    the player it starts removes it. The Windows executable only (pipx
    downloads none). The installer may still be finishing when the new
    player opens, holding its own file, so a refusal is let be."""
    if getattr(sys, "frozen", False):
        _remove(Path(tempfile.gettempdir()) / INSTALLER_NAME)


# What pip says when the index it read has no such version.
_NO_SUCH_VERSION = re.compile(r"No matching distribution found for|Could not find a version that satisfies the requirement")


def _pipx_install(cmd: list[str], spec: str, report, **env) -> tuple[int | None, bool]:
    """pipx install --force spec, its output to report line by line. Returns
    pipx's exit code (None: it would not start) and whether pip said the
    index has no such version."""
    missing = False
    try:
        proc = subprocess.Popen(cmd + ["install", "--force", "--verbose", spec], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1,
                                env=dict(os.environ, PYTHONUNBUFFERED="1", **env))
        for raw in proc.stdout:
            text = clean_line(raw)
            if text:
                missing = missing or bool(_NO_SUCH_VERSION.search(text))
                report(text, None)
        return proc.wait(), missing
    except OSError as e:
        report(f"could not run pipx: {said(e)}", None)
        return None, False


def restart_self() -> None:
    """Replace this process with a fresh one on the same command, less the
    options that only made sense once: a test release (it would be offered
    again) and a hidden start (the window was open for the update)."""
    args, rest = [], iter(sys.argv[1:])
    for a in rest:
        if a == "--try-update":
            next(rest, None)
        elif not a.startswith("--try-update=") and a != "--minimized":
            args.append(a)
    exe = Path(sys.argv[0])
    if exe.name.startswith("bitcomposer-player") and exe.exists():
        os.execv(str(exe), [str(exe)] + args)
    os.execv(sys.executable, [sys.executable, "-m", "bitcomposer.player"] + args)
