# ML classification service

This package runs the frozen production Logistic Regression classifier and a
localhost-only asyncio TCP server. It uses the repository-wide Python 3.12
environment and shared logger. It does not require Discord services, a database,
the academic repository, or a separate ML environment.

## Start and stop

From the `discord-backends` repository root:

```sh
./.venv/bin/python -B -m ml.main
```

The server verifies and loads artifacts before binding `127.0.0.1:8765`.
Stop it with `SIGINT` (`Ctrl-C`) or `SIGTERM`. It stops accepting connections,
signals persistent clients, waits for active work up to the shutdown timeout,
and releases the bounded inference executor.

The classification-only smoke test does not start TCP:

```sh
./.venv/bin/python -B -m ml.main --smoke-test "Machine Learning Engineer Intern"
```

## TCP protocol

Each message is one UTF-8 JSON payload preceded by a four-byte unsigned
big-endian payload length. The length counts payload bytes and excludes the
prefix. Zero-length, oversized, incomplete, or otherwise unsafe frames close
that connection after an error response when one can be sent safely.

Connections are persistent. Requests on one connection are processed and
answered sequentially. Multiple clients are handled concurrently. Fragmented
headers/payloads and multiple frames received together are supported.

Request envelope:

```json
{"tag":"internship","data":[]}
```

The envelope must contain exactly `tag` and `data`. JSON `NaN`, `Infinity`, and
`-Infinity` are rejected.

### Internship requests

```json
{
  "tag": "internship",
  "data": [
    {
      "id": "internship-123",
      "company": "Example Company",
      "role": "Software Engineering Intern",
      "location": "Dallas, TX",
      "locations": ["Dallas, TX"],
      "applicationUrl": "https://example.com/jobs/123",
      "datePosted": 1787343255
    }
  ]
}
```

Successful response:

```json
{
  "tag": "internship",
  "success": true,
  "data": [
    {
      "id": "internship-123",
      "status": "classified",
      "categories": ["software_engineering"]
    }
  ]
}
```

Statuses are `classified`, `no_categories`, and
`zero_feature_abstention`. Categories retain canonical model order. Responses
exclude scores, thresholds, roles, and original metadata. Batches are atomic:
an invalid record rejects the entire batch and reports its zero-based
`recordIndex`. Empty arrays are valid. Ordering, duplicates, and duplicate IDs
are preserved.

### Training requests

Training is deliberately unavailable:

```json
{"tag":"training","data":[]}
```

```json
{
  "tag": "training",
  "success": false,
  "error": {
    "code": "NOT_IMPLEMENTED",
    "message": "Training is not currently supported."
  }
}
```

## Errors

Errors use `{"tag": ..., "success": false, "error": {"code": ..., "message": ...}}`.
The tag is `null` if it cannot be determined.

| Code | Meaning |
|---|---|
| `INVALID_FRAMING` | Invalid length or incomplete frame |
| `INVALID_ENCODING` | Payload is not valid UTF-8 |
| `INVALID_JSON` | Malformed JSON or a nonstandard numeric value |
| `INVALID_REQUEST` | Invalid request envelope |
| `UNKNOWN_TAG` | No handler is registered for the tag |
| `INVALID_INTERNSHIP` | Internship array or record schema is invalid |
| `OVERSIZED_MESSAGE` | Request exceeds the byte limit |
| `OVERSIZED_RESPONSE` | Generated response exceeds the byte limit |
| `OVERSIZED_BATCH` | Internship count exceeds the batch limit |
| `REQUEST_TIMEOUT` | Reading, processing, or writing timed out |
| `SERVER_CAPACITY` | Concurrent connection capacity is exhausted |
| `NOT_IMPLEMENTED` | Recognized functionality is unavailable |
| `INTERNAL_SERVICE_ERROR` | An unexpected handler/service failure occurred |

Errors never include stack traces, payload content, filesystem paths, or model
details. Invalid UTF-8, JSON, envelopes, tags, and records are recoverable on a
persistent connection. Framing failures close only the affected connection.

## Configuration

Configuration is read during startup. Only loopback bind addresses are accepted.

| Environment variable | Default | Purpose |
|---|---:|---|
| `ML_BIND_ADDRESS` | `127.0.0.1` | Loopback bind address |
| `ML_PORT` | `8765` | TCP port |
| `ML_MAX_REQUEST_SIZE` | `16777216` | Maximum request payload bytes |
| `ML_MAX_RESPONSE_SIZE` | `16777216` | Maximum response payload bytes |
| `ML_MAX_BATCH_SIZE` | `10000` | Maximum internships per request |
| `ML_MAX_CONNECTIONS` | `32` | Concurrent persistent connections |
| `ML_MAX_INFERENCE_OPERATIONS` | `1` | Concurrent model inference workers |
| `ML_READ_TIMEOUT` | `30` | Header/payload read timeout seconds |
| `ML_WRITE_TIMEOUT` | `30` | Response write timeout seconds |
| `ML_REQUEST_TIMEOUT` | `120` | Handler processing timeout seconds |
| `ML_SHUTDOWN_TIMEOUT` | `10` | Graceful shutdown/inference wait seconds |
| `ML_MODEL_BUNDLE` | packaged bundle | Explicit model bundle path |
| `ML_VECTORIZER` | packaged vectorizer | Explicit vectorizer path |

Scientific parameters, categories, thresholds, and learned state cannot be
configured. Inference uses one fixed worker by default. A timed-out request
retains its capacity slot until its synchronous inference actually ends.

## Development client

With the server running:

```sh
./.venv/bin/python -B -m ml.tcp.client --tag internship \
  --role "Software Engineering Intern"
./.venv/bin/python -B -m ml.tcp.client --tag training
```

This client is for local testing only; it is not the production Discord client.

## Extending routing

Implement the minimal async `RequestHandler.handle(data)` protocol, then add the
handler to the mapping constructed in `ml.main.create_router`. The router has no
TCP dependency, and the TCP server does not know concrete tags or classifiers.

## Logging

The composition root uses `shared.logs.log_config.get_logger`. Logs include
startup/shutdown, connection counts, request tags, batch sizes, durations,
outcomes, error codes, and resource-limit events. Roles, complete payloads,
features, scores, thresholds, predictions, and internship metadata are never
logged.

## Dependencies and verification

The service uses the repository-wide environment. NumPy 2.5.5 preserves all
production decisions from the artifact-recorded NumPy 2.2.6 environment. The
maximum observed training-only score difference is `3.33e-16`; the nearest
threshold margin is `4.44e-05`. Other scientific dependencies are exact-version
checked.

Run all ML tests (localhost tests require permission to bind ephemeral ports):

```sh
./.venv/bin/python -B -m unittest discover -s ml/tests -v
```

Run the operational benchmark:

```sh
./.venv/bin/python -B -m ml.tests.benchmark_tcp
```

The benchmark uses synthetic roles and reports artifact/server startup, direct
classification latency, end-to-end TCP latency for 1/10/100/1,000/10,000
records, four-client throughput, and process peak RSS. It is not a scientific
model evaluation.
