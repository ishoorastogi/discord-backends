import json
import socket

event = {"resume": {"id": "resume-123", "text": "Python developer with SQL experience. Built REST APIs in Flask."},
         "internship": {"id": "internship-456", "title": "Software Engineering Intern",
                        "description": "Build Python and SQL services."}}
with socket.create_connection(("127.0.0.1", 9000)) as s:
    s.sendall((json.dumps(event) + "\n").encode("utf-8"))