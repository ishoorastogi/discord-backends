# Match engine

The match engine currently receives internship vectors over TCP and stages them
for matching. Resume retrieval and resume-to-internship comparison will be
connected later.

## Runtime flow

`main.py` owns the process-wide internship queue. It starts both the TCP server
and a matching worker:

```text
TCP client -> validation -> internship queue -> matching worker
```

The matching worker currently logs the internship ID and vector dimensions.
The existing resume comparison helpers are preserved in `compare/`, but they are
not invoked until a resume source is integrated.

## TCP protocol

The server listens on `127.0.0.1:8008` by default. Set `TCP_HOST` to change the
bind address.

Clients send one UTF-8 JSON object per line. Each message must contain a
nonempty `internship_id` string and a nonempty `vector` of finite numbers:

```json
{"internship_id":"internship-456","vector":[0.12,-0.37,0.88]}
```

Messages are limited to 1 MiB, excluding the terminating newline. Invalid and
incomplete messages are discarded. If the queue is full, the new internship is
dropped and a warning is logged. The queue is in memory and is not persisted.

## Files

- `main.py`: creates the queue, matching worker, and TCP server on port 8008.
- `tcp/tcp_listener.py`: validates messages and adds internship vectors to the
  queue supplied by `main.py`.
- `compare/compare.py`: cosine-similarity helpers for ranking resumes against an
  internship; retained for future resume integration.
- `send_test_event.py`: sends a sample internship vector to the running server.
- `sample_internships.csv`: sample structured internship records.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `TCP_HOST` | `127.0.0.1` | Address on which the server listens. |
| `QUEUE_MAX_SIZE` | `1000` | Maximum number of queued internships. |
| `LOG_LEVEL` | `INFO` | Shared logger verbosity. |
| `LOG_FILE` | Unset | Optional shared log file path. |

The TCP port is fixed at `8008` by `main.py`.

## Running

From the repository root:

```sh
python3 match-engine/main.py
```

In another terminal, send the sample event:

```sh
python3 match-engine/send_test_event.py
```

Stop the server with Ctrl+C.

## Tests

From the repository root:

```sh
python3 -B -m unittest discover -s match-engine -t match-engine -v
python3 -B -m unittest discover -s match-engine/compare -p "test_*.py" -v
```
