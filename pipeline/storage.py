import os
import tempfile


def atomic_write(path, text):
    """Write UTF-8 text beside the destination and replace it after a full write.

    A temporary file in the same directory keeps the rename on one filesystem.
    If writing fails, the previous version remains intact.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False, newline="\n") as file:
            name = file.name
            file.write(text)
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
