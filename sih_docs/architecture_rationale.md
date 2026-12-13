# Architecture of the offline workbench

A single local server provides chat and document processing to authorized browser users. It can run on the same workstation as the browser. The server owner controls the storage, model files, hardware, network and backups.

```mermaid
flowchart TD
    A["Browser on the host"] --> B["Open WebUI · FastAPI · one worker"]
    C["Managed LAN browsers"] -->|Private HTTPS| B
    A --> X["Disposable, offline Python worker in each browser"]
    C --> X
    B --> D["Local SQLite or loopback PostgreSQL"]
    B --> E["Local files and embedded Chroma"]
    B --> F["PDFium and verified RapidOCR models"]
    B --> G["Bounded model queue"]
    G --> H["Ollama · numeric loopback"]
    H --> I["Staged chat, vision and embedding weights"]
```

## Why one application worker

Each browser has a signed HttpOnly login cookie. The server keeps a short-lived session record and verifies the connection for live chat events. Changes to roles and passwords revoke sessions. The session table, live sockets and inference queue share one process. Multiple Uvicorn workers or several replicas would need a different coordination design. Restarting the application drops all login records.

Operator controls live in [the server policy](../backend/open_webui/local_policy.py). An operator can grant a shared model without granting access to another user's messages, uploads or settings. The application checks individual resources when it receives file references and before retrieval. A server administrator with access to the filesystem or database can still read stored content.

## How models are chosen

The application lists local manifests and asks Ollama for capabilities. It excludes cloud entries and separates the embedding model from chat. After applying permissions, **Auto** detects an image or classifies a text request by task. Among suitable candidates it prefers loaded weights, then smaller models. A user can select a model explicitly. Availability and permissions are checked again before use.

The [scheduler](../backend/open_webui/local_models.py) admits one heavy request at a time. The default capacity is 12 including the running job, with at most three per user. A streaming reply holds its slot through the end of the stream. Manual memory changes require an idle server. Idle expiry, the context window and response limits control peak resource use. They cannot make an oversized model fit.

## Documents and outputs

PDFium extracts existing PDF text and renders pages that need OCR. RapidOCR runs on CPU with verified local weights. **Scan text** offers a review step before sending text to chat. Ordinary file uploads persist locally and can be indexed with an on-host embedding model. Chroma stores the search index inside the installation. Changing embedding models requires re-indexing. Treat retrieved passages as untrusted evidence and check the cited source.

Generated Python runs in a fresh browser worker inside an opaque frame. Its network policy forbids connections. A message channel passes code, selected file copies and results. There is no host shell. This places computation on the client, which still needs sufficient memory. Use managed browsers and review code before running it. The export service on the server writes Office files from response text without executing supplied expressions.

## Deployment boundaries

- The native launcher can serve loopback or a private HTTPS origin. It starts its own local runner by default. The socket audit hook covers ordinary Python socket calls. Apply separate host and client egress restrictions.
- The supplied Docker deployment serves the local workstation. The app and model runner share a network namespace with loopback only. A separate gateway relays requests over a Unix socket. It binds the published web port and restricts new sockets before accepting traffic.
- Browser policies block remote scripts, images and requests. They cannot control browser extensions, OS backups, user exports or other programs. No in-app badge proves physical isolation.

See the [operator guide](../docs/OFFLINE.md) for the exact configuration and [acceptance checklist](task.md) for reproducible tests.
