import json
import socket

event = {"internship_id": "internship-456", "vector": [0.12, -0.37, 0.88]}
with socket.create_connection(("127.0.0.1", 8008)) as s:
    s.sendall((json.dumps(event) + "\n").encode("utf-8"))
