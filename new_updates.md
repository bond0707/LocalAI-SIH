# LocalAI change record

**13 December 2026** · Offline workstation and private network edition of Open WebUI

This record covers the application, deployment, tests and documentation changed in this checkout. The [operator guide](docs/OFFLINE.md) has the installation and recovery steps. The original [problem statement](sih_docs/problem_statement.md) remains the project brief.

## What changes for an operator

- Back up the database, uploads, vector index, operator settings and keys before running the new server on an existing installation. It runs migrations on startup. Development tests use disposable data.
- On a prepared macOS or Linux workstation, run `make preflight` and then `sh backend/start.sh` from this folder. On Windows, use `backend\start_windows.bat`. Open [the local application](http://127.0.0.1:8080). A compiled UI, local packages and model files must be present.
- The first administrator registers on loopback. The administrator creates further accounts in **Admin Panel → Users**. Use **Local models → All users** to grant access to specific weights. Serve one private HTTPS origin to share that installation. Keep the model API private.
- Existing cloud settings and allow-all switches no longer take effect. The old published example secret is ignored. A generated server key lives in `DATA_DIR/.webui_secret_key`. Preserve it in encrypted backups. A restart signs users out.
- This checkout targets a single application worker, one active inference at a time and a bounded queue. The server can handle several signed-in users. Size the model to the host's memory and latency requirements.
- Use an isolated network or independent egress controls on the server and browsers. Built-in diagnostics cover a subset of the traffic. Keep OS updates, browser sync, extensions and automatic backups under local control.

## Chat and model management

- Added **Local models** on the chat toolbar, with refresh, selected and loaded indicators, capabilities, sizes, memory, queue state, load and unload actions, access controls and server checks. Model administration requires an administrator. Users see models they are allowed to run.
- Added local discovery from Ollama manifests and capabilities, matching the running weights against installed files. Filters exclude remote models, cloud aliases and embeddings from the chat picker. A local search model has separate status.
- Added **Auto** selection for chat, code, calculations and visual input. Selection considers permissions, the required capabilities, loaded models and size. The chosen model travels with the response. Manual selection is available.
- Centralized scheduling for chat, embeddings and model operations. Limited parallel and queued requests, capped context and output, checked options, protected active jobs against manual unload and released capacity on cancellation. Removed duplicate stream framing and disabled unneeded background generations.
- Added a dedicated managed Ollama service on loopback using the existing model store, cloud features disabled, one loaded model and one inference slot. The default idle window is 120 seconds. The launcher checks availability and shuts down its child. An externally managed loopback service is an explicit operator choice.

## Privacy and access control

- Added startup policy and locked settings across environment variables, database-backed preferences and provider configuration. Bound the model service and optional PostgreSQL to numeric loopback addresses. Kept local file storage, embedded Chroma and SQLite as defaults.
- Disabled online services, direct browser providers, outbound webhooks, remote document retrieval, remote code tools, login integrations, telemetry, version checks, model pulls, public sharing and provider configuration routes. Removed paths that accepted arbitrary provider requests or unscoped retrieval collections.
- Added CPython socket checks and count-only administrator diagnostics, request size limits, same-origin and Host validation, private peer checks, HTTPS requirements for LAN, strict browser policies, no-store private responses, download protections and guarded redirects.
- Added a single-winner first-account flow, Argon2 for new passwords, password length checks, login records, strict HttpOnly cookies and a non-authorizing browser fingerprint. Linked Socket.IO connections to live logins. Logout, account and credential changes invalidate affected sessions.
- Restricted chat histories, task events, files, folders, notes, collections, skills and tool data to their authorized users. Removed preference and credential fields from directory responses. Added checks for inline images, attachments, collection IDs and model permissions at dispatch.
- Removed the old unowned IndexedDB chat-export prompt without deleting old browser data. Bound drafts to a login and reset stale tabs on an account change. Removed automatic submission, remote imports and tool activation from chat links. Disabled cross-window prompt submission, external Markdown navigation and interactive generated HTML previews.


## Local documents, code and exports

- Added offline OCR with hash checks for all three bundled RapidOCR models, a local inference session, PDFium page extraction and OCR fallback for scanned pages. Limited pages, pixel counts, total text and concurrent work.
- Added **Scan text (OCR)** to the attachment menu. The preview is editable before attaching. Users can still send supported images to a permitted local vision model. The search pipeline uses local embeddings and embedded Chroma.
- Added a disposable browser Python environment. The handler and frame use a private message channel, a fresh worker, browser restrictions, local file copies, an output directory, a timeout and size limits. Removed the old unrestricted worker. The runner uses offline Pyodide core and optional locally verified wheels. The UI defaults tool use to asking for permission.
- Added **Download response** for Word documents, Excel workbooks and PowerPoint slides. The export service renders local text and tables, keeps model-supplied formulas inert and creates supported numeric summaries itself. Repaired local PDF and response handling.
- Hardened rendered content, media and links against external loads. Disabled online speech, remote file pickers and unsupported settings in the active offline interface.

## Deployment and development

- Updated native entry points, sample environment, Make targets and helper scripts. Added a read-only preflight for the Python installation, TLS configuration, UI assets, optional package hashes, OCR weights and model manifests. `--hash-models` reads and verifies every referenced local blob.
- Reworked Docker packaging for a disconnected app and Ollama network namespace, plus a separate loopback-published gateway to a private Unix socket. Added gateway socket restrictions, explicit image versions, local-only startup, a restricted build context and separate volumes. Updated legacy launch paths and Compose overrides.
- Updated build settings, Python requirements and browser sandbox preparation. Excluded keys, model files, databases, wheelhouses, certificates, test output and backup folders from Git. Removed credential-bearing CSV debug output and reduced concurrent password hashing during bulk import.


## Integration and tests

- Integrated the existing `main` vision classifier and multimodal tests from `b4c3bc145` into `ved`. The authenticated path uses that classifier with local inventory, access checks and the shared queue. The old standalone streaming path stays disabled.
- Converted routing tests to run with the Python standard library. Added tests for model access, queue cancellation, memory limits, offline configuration, private network boundaries, file inputs, mixed PDF pages, OCR, exports and safe links.
- Added `scripts/test-local.py` for isolated real-model, browser, gateway, HTTPS and Docker tests, including role changes, cookie binding, grant revocation, cross-account access denial, two tabs and chat history after switching models. Added `scripts/test-sandbox.py` for browser code execution, file handling, network isolation, packages, timeouts and cleanup.
- Updated the main README, setup guides, architecture, security guidance and [offline operator guide](docs/OFFLINE.md). The development checkout and GitHub contain application source and test fixtures. Production data and optional model binaries stay outside version control.


## Follow-up on document privacy and reliability

- Removed the cloud document parser dispatch, online search handlers, provider configuration routes and remote embedding initialization from the retrieval path. Removed inactive server code-execution, raw database download, global file deletion and raw vector deletion handlers. Closed direct bulk index writes. Removed service-based speech processing from file uploads.
- Replaced the document conversion fallback with local text, HTML, CSV, TSV, Word, spreadsheet, slide, ODT, EPUB and Outlook message readers. Files are read in place. Restricted archive members, decompression, extracted characters, spreadsheet dimensions, slide count, concurrent parsing and indexed chunks. Added safe XML parsing and removed the unneeded document intelligence, general conversion and DOCX extraction dependencies.
- Local embedding batches yield the model queue between batches. Index timeouts now cancel pending work. The server caps retrieval query sizes and uses canonical file records for knowledge ingestion. A denied collection write leaves the source file hash and status untouched.
- Removed unsupported media conversion branches and restricted the transcript exporter to bounded work outside the request loop. Exported PDFs treat markup as text. Added upload, re-indexing and read-only sharing tests, including revocation.
- Rewrote [troubleshooting](TROUBLESHOOTING.md) and the [SIH acceptance checklist](sih_docs/task.md) for the local services, test evidence and remaining site checks. The former sample service credentials should be retired wherever used.

## Group permissions and interface fixes

- Applied the same offline policy to group creation, edits, saved defaults, sessions and individual access checks. Older flags cannot turn on disabled online services. New and partial groups start with just their explicit grants. Site defaults are inherited, and resetting a group clears its extra grants.
- Removed unavailable permission switches and a permissions debug log. Replaced shared mutable permission objects with typed copies. Guarded member and preview panels until a group exists.
- Typed the translation store at the Svelte context boundary and removed redundant local declarations in account and Markdown components. Corrected chat list fields, missing date handling, banner identifiers and collapsible titles.
- Added browser-side permission tests and a live administrator and member test for persistence, grant, revocation and disabled services. `make check` passed 76 Python tests and 12 frontend tests. The live API run passed. `npm run check` reported 4,797 errors and 196 warnings, down from 7,816 errors and 200 warnings on the original checkout. The remaining inherited diagnostics still need work.

## Private uploads and diagnostic output

- Replaced cloud file adapters with one local store. Removed the unused S3, Google Cloud Storage and Azure Blob configuration, tagging, SDK pins and whole-store deletion implementation. The new store streams a bounded upload to an exclusive file, computes its checksum, and cleans partial writes. Display names are separate from server-generated storage keys.
- Added checks for file identity, path boundaries, links, invalid names, empty uploads and duplicate writes. Documented legacy path handling and backup requirements in [the operator guide](docs/OFFLINE.md). Removed server paths from file responses. HTML content always downloads. Removed implicit channel associations and limited upload metadata to known references.
- Restricted file changes to the owner. Reading another account’s file requires current membership of that file in a permitted knowledge collection. Disabled feature records, a model grant or a stale collection name do not grant downloads.
- Removed logging of prompts, model payloads, embedding inputs, document contents and metadata, administrator contacts and collection names from the affected handlers. Added checks for synthetic passwords, email addresses, prompts and document markers in service and browser diagnostics.
- Verified 81 Python tests and a new browser/API run, including checksums, private metadata, download handling, rename, deletion and log privacy. The native gateway, vision, TLS and idle-release run also passed. Preflight found all local assets and flagged the retired example key and a different local `aiohttp` version.

## 23 December 2026 · Sharing a private model server

- Added **Local models → Access** with account and group search, grant counts, immediate grant and revoke actions, mobile support and clear handling of the independent **All users** grant. Only the administrator who owns a model can change it.
- Extended the sharing API with validated account or group targets. It serializes grant changes, rejects invalid targets and preserves other grants. Recipients no longer receive other recipients' IDs, model parameters or attachment metadata from model detail and discovery responses.
- Added API and browser tests for group and individual access, revocation, malformed requests, mobile controls, recipient privacy and the all-users switch. Rechecked native chat, scanned files, local vision, Python, idle release, the gateway, legacy settings and HTTPS on loopback. Tests passed. The production build passed. The workspace type check remains at 4,797 errors and 196 warnings.
- Assigned the Docker deployment a distinct default project name, `localai-offline`. Documented legacy automatic restarts, migration, volume separation and access management in the README, troubleshooting and offline guide. The deployment does not import old containers or data automatically.

## 23 December 2026 · First run, private navigation and Python execution

- Changed the welcome and signup screens to explain local administration, password length, OCR and Python. The welcome video uses native muted playback with a still image for reduced motion. This fixes a late click handler trying to replay a removed video after signup. Added starter prompts for working with reports, numbers, tables, code and shift notes. Custom prompts still take precedence.
- Limited navigation from rendered links, middle clicks and popups to the application origin. Local downloads still work. Sanitized sign-in footers and banners. Replaced remote search and citation icons with bundled assets. Removed archived search links and embedded citation pages. Stored HTML excerpts display as text. Local file citations link to their authorized file and page. Kept excerpts aligned with their page and relevance data when some scores are absent.
- Removed private text from desktop notifications. In-app alerts render plain text. Added handling for blocked audio playback. Corrected the root component's startup and cleanup of event listeners, session subscriptions, timers, fetch handling and the socket connection. Typed the startup events, file and citation records, configuration fields and channel and emoji stores.
- Added early inline image checks before saving chat history, moved that work off the request loop and applied the five-attachment allowance across files and inline image parts. Checked numeric model settings and stop sequences, preserving the server's output, memory and context limits.
- Added a build fingerprint for the offline Python manifest. The browser verifies the manifest, runtime, standard library and required wheels before launching a job. The workstation preflight checks all four runtime files and available wheels. Added limits for file names, paths, file and directory counts, code length and input totals. File operations now report errors and avoid partial updates. Corrected Python instructions so the model reads from `/mnt/uploads` and writes results to `/mnt/output`. Each execution gets fresh copies.
- Extended the native launcher, Chrome setup, citation, Python integrity, file, attachment and model tests. Added `scripts/test-local.py --onboarding` to check local-only first registration, LAN startup refusal, HTTPS login, cookies and a real inference request with a temporary certificate. Added operating and verification notes to the [offline guide](docs/OFFLINE.md).
- Verification passed for the production build, 82 backend tests, 15 frontend tests, Python in Chrome, native onboarding, the private gateway, HTTPS, OCR, real vision and two-user model operations. The Python connection audit reported 94 allowed connections and zero blocked attempts in the native API run. This covers instrumented Python connections only. The full workspace type check still reports 4,665 errors and 196 warnings across 279 files.

## 23 December 2026 · Python files and cancellation

- Added **Add local files** and **Stop** on Python code blocks. Selected files stay in that block in the current tab. Input size and duplicate names are checked before execution. Each run receives fresh copies. An in-progress manual run blocks another manual calculation in the same chat. Cancellation is tied to the job, and leaving the block cancels its active run.
- Moved the administrator's formatting shortcut to the same local Black formatter used by other accounts. It runs only for a focused Python editor. The code is sent to the formatter as bytes. Edits made while formatting take precedence. Removed the formatter output log.
- Fixed formatted and downloaded file results. The Python output parser separates text, images and named downloads, validates names, limits visible download controls, and leaves other data as text. Typed the editor and calculation state. Updated the README and operating instructions.
- Added Chrome checks for local-only CSV input, duplicate names, removal, immediate cancellation, reruns, focused formatting and the downloaded result. The test also watches for synthetic file markers in outgoing HTTP and WebSocket traffic. Added automated checks for cancellation ownership, local Black formatting and output parsing. The production build, 82 backend tests, 18 frontend tests, the Python suite, native chat and multi-account browser workflow passed. The full type check reports 4,598 errors and 196 warnings across 279 files.
- Full workstation preflight verified 10 model manifests, 45 blob digests, three OCR weights, four Python runtime assets and 46 optional wheels. The installed 345 Python packages passed dependency checks. The ignored sample signing key and native `aiohttp` version warning remain installation-specific.

## 24 December 2026 · Shared server memory controls

- Added the administrator-only **Memory saver** switch in **Local models**. When enabled, the server requests immediate model release for future replies and embedding requests. The next request may take longer. Existing idle weights have a separate **Unload** control.
- The live setting applies to all users of this server. Active or queued inference prevents changes. A restart or disabling the switch restores the operator's configured timeout. A zero startup timeout cannot be raised in the browser. Manual preload in memory saver mode is capped at 60 seconds. Updated the README, [operator guide](docs/OFFLINE.md#control-memory) and SIH checklist.
- Added tests for permission checks, strict input, refusal during active inference, actual weight release after a member's reply, restoring the configured timeout and the administrator interface. Verified 83 backend tests, 18 frontend tests, the production build, native vision and HTTPS, then rebuilt the Docker images and passed the isolated Compose API and browser run. The full type check remains at 4,598 errors and 196 warnings.

## 24 December 2026 · Two-client HTTPS rehearsal

- Added `scripts/test-local.py --private-lan` and `scripts/verify_lan.py`. The test reuses staged images and a read-only model directory. It creates a separate internal Docker network, one disposable database, a short-lived certificate and two client containers. No host ports are published. Each client has its own account, its own private IP address and access to the same model. Updated the README, operating guide and SIH demonstration steps.
- Verified local administrator setup, switching the test server to HTTPS, certificate-checked sign-in from both clients, actual replies from a shared model and separate histories after signing in again. Clients could read their own records and could not read each other's records. The log check found no test password, account, title or prompt markers. The temporary deployment was removed. Site DNS, firewall, device trust and load tests still require the target network and hardware.

## 24 December 2026 · Chat messages, source attribution and table downloads

- Removed legacy page-script execution, provider action buttons and their request code, external speech and unused feedback submission from the chat view. The isolated Python runner and local downloads remain available.
- Fixed Cancel after removing an attachment from an edit. Corrected which messages receive the note insertion action, preserved right-to-left preferences and handled missing file fields and invalid branch selections. Clearing a reply clears its rendered content, and finished replies flush pending streaming updates.
- Unified inline and expanded citation order. File IDs distinguish files with the same name. Numbered buttons, a keyboard-accessible group menu and plain-text fallback for invalid references now work inside formatted text. Added tests using two same-name documents and an archived web source.
- Removed table content from console output. CSV downloads preserve quoted text, UTF-8, signed numeric values and line breaks, and prefix formula-like text with an apostrophe. Added a local Blob export declaration, tightened message, Markdown and model types, and verified single tildes, double strikethrough and code formatting.
- Verified 83 backend and 23 frontend tests, a production build, local model load, switching, vision, OCR, multi-user isolation and the browser workflow, including cancellation, citations, CSV download, Python files, two-turn chat and two-tab sign-out. The project-wide type check still reports 4,286 errors and 193 warnings.

## 24 December 2026 · Complete chat histories and comparing local replies

- Fixed editing longer conversations so the saved transcript includes the full selected branch, even when only the last page is visible. Kept alternative replies in history. Guarded against missing, inconsistent or circular saved links. Delayed saves and events check the active chat before writing back. Read-only previews no longer save changes.
- Added explicit **Use this response** buttons for desktop and default model tabs on mobile. Older replies without a model index still group by model. Updated the README and [conversation guide](docs/OFFLINE.md#work-with-several-replies).
- Fixed **Merge Responses** so Stop works before a model starts streaming. A failed merge clears the busy state and keeps the previous result. Navigating away cancels the pending request. Only the selected alternatives go to the local model.
- Removed Google Drive and OneDrive pickers from the chat attachment menu, plus diagnostic output containing prompts, file details, extracted text and model selections. Updated the input components to default to asking for tool approval, including when given an unknown mode.
- Added branch navigation and browser tests. Verified all 83 backend tests, 27 frontend tests, a production build, native HTTPS, vision, OCR and a browser session with an 18-turn history and two alternate replies. Verified desktop and mobile selection, cancellation before the first token, a real local merge, persistence after reload and recovery from a simulated stream failure. The type check reports 3,970 errors and 191 warnings across the remaining project.

## 24 December 2026 · Private server startup checks

- Unified address and port checks for preflight and launch. Added an offline TLS handshake before the server starts. The supplied certificate must match the configured HTTPS hostname or IP address, be valid at the current time and match its private key. Both files must stay outside the frontend, static, upload and cache directories.
- Preflight reports the server certificate expiry in UTC and warns when a LAN setup is bound to loopback. Updated the [private server guide](docs/OFFLINE.md#serve-a-private-network) with the local check and client trust requirement.
- Verified five focused tests using temporary keys, DNS names, IP addresses and missing or invalid configuration. The identity checks passed with socket creation and address lookups disabled. The browser test verified refusal of LAN setup before local registration, administrator creation and sign-in with a real local reply over HTTPS on loopback. No trust store or live deployment was changed.
