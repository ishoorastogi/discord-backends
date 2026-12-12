import sys
import threading
from pathlib import Path

# The folder name has a hyphen, so Python can't `import tcp-discord`. Add it to the search path instead.
sys.path.append(str(Path(__file__).parent / "tcp-discord"))
from server import start_server


def on_resume(request):
    # Later: normalize_resume(...), vectorize_resume(...), save, then run the match engine.
    return {"discord_id": request["discord_id"], "status": "received"}


def on_internship(request):
    # Later: normalize + vectorize the posting, match it, and return the matches:
    # {"matches": [{"discord_id": "123", "match_percent": 87}, ...]}
    return {"matches": []}


start_server({"ping": lambda r: {"pong": True}, "resume": on_resume, "internship": on_internship})
threading.Event().wait()         # keeps the program alive. Remove this if your main already runs forever.