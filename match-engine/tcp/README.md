# Match engine TCP receiver

Run from the repository root with Python 3.10 or newer.

```powershell
py match-engine/main.py
```

The server defaults to `127.0.0.1:9000`. Set `TCP_HOST` and `TCP_PORT` to
change the bind address. Stop the server with Ctrl+C.

Send one UTF-8 JSON object per line. Every message ends with a newline and
contains a nonempty string `internship_id` and a nonempty array `vector` of
finite numbers. Vector dimensions are left to the matching code.

```json
{"internship_id":"internship-456","vector":[0.12,-0.37,0.88]}
```

All client threads write to the same in-process, thread-safe FIFO queue.
A matching worker can consume from the same queue instance passed to
`VectorTCPServer`. The standalone server keeps vectors in memory.
`QUEUE_MAX_SIZE` sets the capacity and defaults to 1000.

Each message can contain up to 1 MiB, excluding its terminating newline.
Malformed messages are skipped, and oversized messages close the connection.
When the queue fills up, the server logs a warning and drops the incoming
vector. The server sends no acknowledgments and does not persist the queue.

The listener uses the shared backend logger under the name `TCP-Match`.
Set `LOG_LEVEL` to change verbosity or `LOG_FILE` to also write logs to a file.

Run the TCP listener test from the repository root.

```powershell
py -m unittest discover -s match-engine -t match-engine
```
