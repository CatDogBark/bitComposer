"""The player: a folder of songs played through libopenmpt, generating the
next one as the current ends, in a window that runs on Linux and Windows. engine.py is the toolkit-free core; app.py,
backend.py and qml/Main.qml the Qt face; window.py the command line;
openmpt.py and audio.py the bindings."""
import ntpath


def said(e: BaseException) -> str:
    """An error in words for the window: an OSError's own words and the files it names, as they are. Its str() shows a
    path as Python writes one, quoted and with every backslash doubled, so a Windows path read wrong on the screen.
    Windows' own words for some errors hold a %1 for the caller to put the file's name in ("This version of %1 is not
    compatible..."), which Python leaves as it is: the name goes in. Anything else is said as its own text."""
    if isinstance(e, OSError) and e.strerror:
        words = e.strerror
        if "%1" in words and e.filename is not None:
            words = words.replace("%1", ntpath.basename(str(e.filename)))   # Windows' words, so a Windows path
        names = " -> ".join(str(f) for f in (e.filename, e.filename2) if f is not None)
        return f"{words.rstrip('. ')}: {names}" if names else words      # Windows ends its words with a full stop
    return str(e) or type(e).__name__
