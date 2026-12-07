"""The player: a folder of songs played through libopenmpt, generating the
next one as the current ends, in a window that runs on Linux and Windows. engine.py is the toolkit-free core; app.py,
backend.py and qml/Main.qml the Qt face; window.py the command line;
openmpt.py and audio.py the bindings."""


def said(e: BaseException) -> str:
    """An error in words for the window: an OSError's own words and the files it names, as they are. Its str() shows a
    path as Python writes one, quoted and with every backslash doubled, so a Windows path read wrong on the screen.
    Anything else is said as its own text."""
    if isinstance(e, OSError) and e.strerror:
        names = " -> ".join(str(f) for f in (e.filename, e.filename2) if f is not None)
        return f"{e.strerror}: {names}" if names else e.strerror
    return str(e) or type(e).__name__
