"""Play a Mac with Apple Silicon in a child process, as `conftest.apple_silicon` does in-process.

Python imports this at startup because the folder is on the child's PYTHONPATH.
FAKE_OTHER_MACHINE, when set, makes the child a machine without the local models.
"""

import os

from media_transcribe import transcribe

transcribe.on_apple_silicon = lambda: not os.environ.get("FAKE_OTHER_MACHINE")
