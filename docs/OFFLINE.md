# Operating an offline LocalAI server

Choose a dedicated workstation for one person, or a private HTTPS server for several people. Each installation uses a single application worker so the login records, live browser connections and inference queue stay synchronized.

## Prepare the files

Separate provisioning from operation. Acquire reviewed packages and models on a trusted staging machine with the same OS and CPU architecture. Transfer them on approved media and verify their checksums before installation. Keep production documents and credentials off the staging machine.

| Item | What to stage |
| --- | --- |
| Server | Python 3.11, a compatible offline installation of Ollama, and the Python wheels for `backend/requirements.txt`. Include the host libraries required by the wheels. |
| UI | A completed `build/` from this checkout. Building requires Node 22, npm and the packages in `package-lock.json`. Serving the compiled app needs no Node process. |
| Models | Both `manifests/` and `blobs/` from a trusted Ollama model store. Include at least one local chat model and `nomic-embed-text` for indexed search. Add a vision model if desired. Model licenses and hardware requirements vary. |
| OCR | The pinned RapidOCR wheel includes three ONNX files. `LOCALAI_OCR_DIR` can point to an alternate copy with the same SHA-256 hashes. PDFium reads text PDFs and renders pages that need OCR. |
| Browser Python | Pyodide core comes from the locked npm package. Optional wheels and every dependency must match the same Pyodide release. Set `LOCALAI_WHEELS` to a directory of matching wheels before the UI build. The build checks their hashes. |

On an authorized staging host a wheelhouse can be built with `python3.11 -m pip wheel --wheel-dir wheelhouse -r backend/requirements.txt`. Select compatible CPU packages for PyTorch when GPU inference is handled by Ollama. Test a clean installation before transferring the files. The top-level Python pins alone do not lock every transitive dependency. Keep a signed inventory of the exact transferred artifacts.

Use the checked-in npm lockfile. A connected staging host can use `npm ci --no-audit --no-fund`. With a complete local npm cache, use the following commands from this repository on the disconnected build host.

```sh
npm ci --offline --no-audit --no-fund
npm run build
```

Skip `npm ci` when the matching modules are already installed. A missing npm package or required wheel is a staging issue. Do not enable runtime downloads to resolve one.

On macOS or Linux, install from a prepared wheelhouse into a fresh environment.

```sh
python3.11 -m venv backend/.venv
backend/.venv/bin/python -m pip install --disable-pip-version-check --no-index --find-links=/media/approved/wheelhouse -r backend/requirements.txt
backend/.venv/bin/python -m pip check
```

See [macOS](../sih_docs/setup_mac.md) or [Windows](../sih_docs/setup_win.md) for native launch details. Prefer transferring the completed UI when the serving machine has no Node toolchain.

## Check a staged installation

From the project folder on macOS or Linux, run `make preflight`. The direct command for a full model integrity check is

```sh
backend/.venv/bin/python -B scripts/check-offline.py --hash-models
```

On Windows use `backend\.venv\Scripts\python.exe -B scripts\check-offline.py --hash-models`. Omit `--hash-models` for fast size checks. The full check can read tens of gigabytes. Both versions check for packages, compare installed versions with the staging pins, verify the three OCR weights and optional browser packages, and check the web and model configuration. Warnings indicate operator decisions such as replacing a sample key or reconciling a version difference. An error exits with a nonzero status. The checker skips model inspection for an operator-managed Ollama service.

A matching checksum confirms consistency with the local manifest. Obtain manifests and weights through a trusted process. The checker does not migrate a database, start services, test physical isolation or confirm that a model fits in RAM.

## Upgrade safely

1. Stop the old application and make an encrypted, restorable backup of `backend/data/` or the configured `DATA_DIR`. Include its hidden signing key, uploads, database, vector index, the operator configuration and a separate PostgreSQL backup if used. Preserve the previous application version for recovery. Test restoration away from production.
2. Review the existing `.env` privately against [the example](../.env.example). Keep it outside served directories and out of Git. Use local storage and embedded Chroma. A nonlocal database, external vector server or remote Ollama URL causes startup to fail. Migrate external indexes separately before changing stores. Changing embedding models requires re-indexing affected documents.
3. Remove published example secrets and obsolete integration credentials. The launcher ignores the old sample signing key and generates a private key at `DATA_DIR/.webui_secret_key` if no suitable key is set. A separately supplied key must contain at least 32 random characters. Back it up securely. Changing an older key can invalidate previously encrypted integration settings. Cloud integrations stay disabled.
4. Keep the same data directory and DB configuration to retain accounts. The first startup may migrate tables. A fresh Docker volume is a separate installation. Do not point two app servers at the same data. If an existing installation unexpectedly offers first-user signup, stop and verify the storage paths.
5. Existing browser sessions must sign in again. Clear site data belonging to the old build on shared computers, including cached pages and drafts. Use separate browser profiles or OS accounts for different people.

## Start locally

```sh
sh backend/start.sh
```

Visit [http://127.0.0.1:8080](http://127.0.0.1:8080). On a new installation, create the administrator while the host is physically controlled and listening only on loopback. Use a unique password of 12 to 128 characters. On an existing installation, sign in with its administrator account. Use Ctrl+C for a foreground shutdown.

The launcher starts its own Ollama process at `127.0.0.1:11435` and uses the existing model store at `~/.ollama/models` unless `OLLAMA_MODELS` is set. Ollama uses a separate home under the private data directory. The normal desktop Ollama service can coexist on a different port but consumes its own resources. Stop unnecessary services and keep all other model servers private.

For an operator-managed Ollama instance set `LOCALAI_MANAGE_OLLAMA=false` and use a numeric loopback `OLLAMA_BASE_URL` such as `http://127.0.0.1:11434`. Apply `OLLAMA_NO_CLOUD=1`, `OLLAMA_MAX_LOADED_MODELS=1` and `OLLAMA_NUM_PARALLEL=1` to **that process** before it starts. The application cannot configure a daemon already running. See [Ollama's FAQ](https://docs.ollama.com/faq) for cloud and memory settings. Use a dedicated account and machine so other local users and processes cannot bypass the web application through the unauthenticated loopback API.

## Serve a private network

1. Complete local setup, create the administrator and stop the application. Under **Admin Panel → Users**, add a separate account with role **User** for each person. Give passwords to their owners through an approved private channel. Users can change their own password.
2. As the model owner, open **Local models → Access**. Search for a person or group, then choose **Grant**. Changes apply immediately to subsequent requests. Group grants include future group members. For every verified account, use **All users**. To restrict access, clear **All users** and revoke any applicable individual or group grants. These grants are independent. Users can refresh the model list to see changes. Weights stay on the server.
3. Have the internal DNS or managed hosts file resolve `chat.intra` to the server's private address. Install the trusted internal CA on each client. Use a certificate whose subject alternative name includes this host. Store the key and certificate outside all frontend, static, upload and cache directories. Restrict the key to the service account.
4. Configure the server's private `.env`. Use the same hostname, scheme and port everywhere.

```dotenv
PORT=8443
LOCALAI_SITE_ORIGIN=https://chat.intra:8443
LOCALAI_TLS_CERT=/secure/localai/server-chain.pem
LOCALAI_TLS_KEY=/secure/localai/server-key.pem
```

5. Choose an RFC 1918 IPv4 or unique-local IPv6 address for the server. Configure `HOST` to bind a specific private address if desired. Remove an old `HOST=127.0.0.1` override when you intend to listen on the LAN. With no explicit bind address, the launcher listens on all IPv4 interfaces in HTTPS mode. Allow TCP 8443 **only from the intended private client subnet** at the firewall. Deny WAN ingress and egress on IPv4 and IPv6. Never forward the port on an Internet router. Deny network access to Ollama, the database, SSH and other administrative services except where a separately controlled management network requires them.
6. Run `make preflight` and check the displayed expiry date and any bind warnings. Restart and open `https://chat.intra:8443` on a client. The app checks the exact host, scheme, browser origin and direct peer address. Use the native launcher directly. Forwarded headers are ignored. A second spelling, a reverse proxy and a certificate warning are not supported shortcuts.
7. Verify using a test account that the model answers, the user's history is separate, and an unshared model is unavailable. Repeat after revoking access. For loopback-only operation, remove the three LAN settings and any wildcard host override before restarting.

Preflight and startup both check the private HTTPS name, certificate dates and matching key. The [in-memory TLS handshake](https://docs.python.org/3.11/library/ssl.html#ssl.SSLContext.wrap_bio) uses the supplied server certificate as a local test anchor. It opens no connection and leaves the system trust store unchanged. This checks the server identity against the configured hostname or IP address. A client still needs to verify its own trusted chain and reach the site address.

A private LAN still carries the prompts, uploads and responses between client and server. Protect both endpoints. A user with access to a model does not automatically get access to another person's files or chats.

## Control memory

| Setting | Default | Effect |
| --- | ---: | --- |
| `LOCALAI_KEEP_ALIVE` | 120 | Idle retention in seconds, 0 to 900. Zero requests immediate release after inference. An explicit manual preload then lasts up to 60 seconds. |
| `LOCALAI_CONTEXT_LIMIT` | 4096 | Maximum context tokens per request, 1024 to 32768. Reduce it if a model does not fit. |
| `LOCALAI_OUTPUT_LIMIT` | 2048 | Maximum generated tokens, at least 128 and no greater than the context limit. |
| `LOCALAI_QUEUE_LIMIT` | 12 | Total active and queued inference requests, 1 to 64. Each user may have up to three outstanding. |
| `LOCALAI_OLLAMA_PORT` | 11435 | Loopback port for the managed model process. |

An administrator can enable **Local models → Memory saver** when the queue is idle. It sets retention to zero for subsequent chat and embedding requests from all users. Requests can be slower when weights reload. Use **Unload** to release a model that was already idle. Disabling the switch or restarting restores the configured timeout. A site with `LOCALAI_KEEP_ALIVE=0` keeps immediate release enabled. Manual preload still allows a short warm-up, up to 60 seconds in memory saver mode.

Select a model to use it on the next message, or have an administrator preload it. The server serializes generation and document embeddings. A manual memory change returns a busy response if inference is active or waiting. Cancelling a stream frees the slot. The queue times out after five minutes. A loaded model can still be replaced by the next requested model, including an embedding model. One loaded model does not guarantee that every installed model will fit.

**Auto** chooses from models the current user can run. It considers image support, coding and reasoning cues, then favors an already loaded suitable model and smaller on-disk weights. These are heuristics. Select a specific model for reproducible tasks. Stage additional reviewed local manifests and blobs while the runner is stopped, restart and refresh the list. Cloud aliases and embedding-only models are excluded from chat.

## Work with several replies

When a prompt has more than one reply, the arrows select earlier or later versions. Desktop shows separate cards for different models. Choose **Use this response** before following up. On narrow screens, select a model tab. The saved conversation retains the other branches. Editing an earlier turn with **Save** changes it in place. **Send** creates another branch.

**Merge Responses** sends the displayed alternatives to the selected model on the same server. It runs another inference and may wait behind other users. Review the combined text and the separate originals. Stop or retry a merge without deleting the originals. Model availability and permissions still apply.

## Docker on a single workstation

Before starting Docker, isolate the host and check legacy service restart policies. Old containers can automatically reopen web, database, document or vector service ports on every network interface. Stop unwanted services before reconnecting any LAN. Do not remove existing volumes.

The default Compose project is `localai-offline`. It starts with its own private data volume. Check `docker compose config --volumes` and `docker compose ls -a` before a migration. If an earlier install used a different project name, preserve that volume, take an offline backup and test recovery in a separate installation. Avoid overriding `COMPOSE_PROJECT_NAME` with an old stack name.

Use a recent Linux container engine with Compose supporting `start_interval` and build targets. This configuration publishes **only** `127.0.0.1:3000`. Use the native HTTPS launcher for a multi-device LAN. Docker Desktop on a Mac may use CPU inference while native Ollama can use Metal.

Stage the exact Linux image references in [Dockerfile](../Dockerfile) and [docker-compose.yaml](../docker-compose.yaml) using your approved registry or image archives. The two build targets reuse the upstream Python environment and a separate slim relay image. The build verifies installed Python package versions and uses no network for its commands. The Docker engine may attempt to resolve missing image metadata. Preload all images and enforce disconnect at the host.

On the build host with the frontend already compiled, run

```sh
docker compose config --quiet
docker compose build --pull=false open-webui gateway
docker image save --output localai-images.tar localai-sih:offline localai-sih-gateway:offline ollama/ollama:latest
```

Verify the Ollama tag resolves to the pinned digest before archiving. Keep archives outside the project and encrypt any sensitive deployment media. On the serving host, load the verified archive if transferring between machines.

```sh
docker image load --input localai-images.tar
export OLLAMA_MODELS="$HOME/.ollama/models"
docker compose config --images
docker compose up -d --no-build --pull never --wait
docker compose ps
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000). If the archive format drops registry digest tags, verify the imported image against your approved inventory before using `LOCALAI_OLLAMA_IMAGE` with a verified local image reference. Keep `--pull never`. The model store bind mount is read-only and must contain both manifests and blobs.

The UI container shares Ollama's loopback-only namespace. It listens on a Unix socket. A small relay accepts the published TCP connection and forwards bytes only to that socket. After binding, its Linux [libseccomp filter](https://man7.org/linux/man-pages/man3/seccomp_rule_add.3.html) denies creation of new non-Unix sockets. It checks IPv4 and IPv6 socket denial before accepting traffic. The relay has no model or database mount. Host firewall controls remain necessary for the browser, Docker engine, host services and other programs.

Stop with `docker compose stop`. The `webui-data` volume holds the database, keys, files and indexes. Keep its backup with the same access restrictions. Avoid `down --volumes` on any real deployment. Model updates require replacing the staged store while the service is stopped.

## Work with documents and code

- The scan preview accepts local raster images and PDFs. It returns extracted text for review without creating a library file. Attach only the text you have reviewed. Sending it places the text in the conversation. Normal uploads persist locally and can create an index.
- Files are limited to 20 MiB each, with five items per message. The HTTP request ceiling is 25 MiB including encoding overhead. The scanner accepts up to 500 PDF pages, 40 OCR pages, 24 megapixels per raster image and two million extracted characters. Split large files. Zoom or crop small labels. Validate numbers, units, handwriting and engineering drawings against the original.
- Local storage keeps display names in the database. New files use an ID and optional extension under the private uploads folder. The server calculates the raw file hash during upload. Only the owner may edit or delete an original file. A collection reader can download files while the collection grant and membership remain active. A model grant alone gives no access to uploads.
- Back up uploads and the database together. Original absolute paths must refer to ordinary files directly inside the current uploads directory and match their file IDs. Use a real directory without symbolic links. Restore older data at the original path or reimport from a trusted copy. Re-index collections after moving data. Confirm access with the owning account.
- The local readers handle text and source files, CSV, TSV, HTML, DOCX, XLSX, XLS, PPTX, ODT, EPUB and MSG. They do not visit links. Convert legacy DOC/PPT, macro-enabled or encrypted files locally before upload. Use static values or recalculate and save spreadsheets before indexing. Hidden sheets are skipped. The readers do not evaluate formulas.
- Office and ebook archives are limited to 2,000 entries and 20 MiB expanded, with a tighter limit for highly compressed packages. Use up to 50 worksheets, 25,000 rows, 256 columns and 250,000 cells per sheet, 500 slides and two million characters overall. Large batches may need splitting into fewer than 2,500 search chunks.
- Search uses local Ollama embeddings and embedded Chroma. Review source excerpts. Text in documents can contain misleading model instructions. Approve sensitive decisions and calculations yourself.
- Each message accepts up to five attachments, including inline images. Image validation runs before the chat is queued. Use one of the supported raster formats and stay within 24 megapixels. Inline data and other message fields share the request size limit.
- On a Python code block, **Add local files** selects inputs for that block in this tab. The browser reads them when you click **Run**. Remove individual files with the button beside the name. A rerun gets fresh copies. Navigating away or refreshing clears this selection. Chat attachments use the separate, server-side upload path. Keep sensitive outputs out of chat unless you mean to share them with the local server.
- **Stop** ends the current calculation. A second manual run in this conversation waits for you to retry after the first finishes. With the editor focused, Ctrl or Command + Shift + F formats Python locally when the Black package and its dependencies are staged.
- A Python job runs in a new worker inside a sandboxed iframe. `/mnt/uploads` contains the explicitly made available inputs. Write results into `/mnt/output`. Each run has 30 seconds, up to 262,144 code characters, up to 100 selected files and folders totaling 20 MiB, and bounded text output. Inputs are copied for each run. Changes to those copies last only for the current run. A missing wheel causes a local error.
- The build records SHA-256 hashes for the four Python runtime files and available wheels. The browser checks the manifest against a fingerprint in the compiled app and verifies each required file before starting the worker. If a check fails, restore the complete matching build from trusted media and refresh the browser. These checks detect mismatched or damaged files. They rely on the integrity of the original build and server. JavaScript, browser memory limits and the browser's own security model still matter. Run reviewed code only. A Python job does not have host-shell or arbitrary host file access.
- Response exports create in-memory `.docx`, `.xlsx` and `.pptx` documents in the application. Markdown tables work best for spreadsheets. Numeric columns can receive fixed SUM and AVERAGE formulas. Generated text is never interpreted as a supplied spreadsheet formula. Review and protect downloaded files on the client.

## Verify the deployment

Use synthetic data, with the Internet link disconnected. Verify local DNS as needed. Inspect client and host firewall logs or a network capture throughout login, model switching, OCR, chat, file search, Python and exports. Include IPv6, DNS, QUIC and native child processes in the review. Browser extensions, sync, translation, online spelling services and automatic cloud backups can bypass application controls. Use managed, offline browser profiles.

Open **Local models → Server checks** as an administrator to see the search model, OCR weights and Python connection counts. The administrator’s `GET /api/v1/network/audit` returns counts of allowed connections and blocked attempts since startup. It contains no prompts, addresses or filenames. [CPython audit events](https://docs.python.org/3/library/sys.html#sys.addaudithook) do not cover every native library, browser process or Ollama. A zero count is useful diagnostic evidence, never proof of a machine-wide air gap. Keep packet captures local and treat them as sensitive.

On a prepared development machine, run the following from the project root. Integration tests use disposable accounts and storage. They require the staged test models `smollm2:1.7b` and `nomic-embed-text`. Set `LOCALAI_TEST_MODEL` for another small chat model. The optional vision check below also needs `qwen3.5:0.8b`. Browser tests need Playwright and an installed Chrome or Chromium.

```sh
backend/.venv/bin/python -m unittest discover -s backend/test
npm run test:frontend -- --run
npm run build
backend/.venv/bin/python scripts/test-sandbox.py
backend/.venv/bin/python scripts/test-local.py --onboarding
backend/.venv/bin/python scripts/test-local.py --vision qwen3.5:0.8b --gateway --tls --browser
docker compose build --pull=false open-webui gateway
backend/.venv/bin/python scripts/test-local.py --compose --browser
backend/.venv/bin/python scripts/test-local.py --private-lan
```

The onboarding test first checks that the server rejects LAN startup without an administrator. It then creates an administrator locally, restarts the disposable server with HTTPS and signs in from a new browser profile. The browser trusts only the temporary test key for that run. The test uses loopback and leaves the machine trust store unchanged. Confirm the real network, organizational CA, client trust, backup recovery, memory budget and user load on the intended hardware. The Compose test uses a new random project name and removes only its own disposable volumes.

### Rehearse LAN access without publishing ports

Run `--private-lan` separately after building the local images. The test starts a temporary internal Docker network. It registers the administrator over loopback, creates two synthetic accounts and shares the model specified by `LOCALAI_TEST_MODEL`. The default test model is `smollm2:1.7b`. It restarts the native application launcher over HTTPS using an ephemeral certificate. Two client containers on distinct private addresses sign in and use the same model. They sign out and back in to check chat ownership. Only the model service can mount the staged model directory, read-only.

The rehearsal checks private addresses, certificate validation, cookies, actual inference, chat isolation and log markers. It uses no published host ports or existing data volume. Teardown removes the temporary project and its database. The test does not change the workstation deployment or establish connectivity from physical devices. Test the intended DNS name, certificate trust, firewall rules and hardware capacity separately at the site.

## Local data and session lifecycle

The app keeps saved web citations and search results readable without loading remote pages or icons. Desktop notifications use generic text. In-app alerts can still show private content. Lock your screen when away.

The server stores conversations, files, model grants and account data locally. Use full-disk encryption, a dedicated OS identity and protected backups. Retain data only as permitted by your organization. Deleting an item from the app does not erase its copies in backups, earlier exports or browser storage.

Sessions last up to twelve hours. Browser requests use a signed HttpOnly cookie. The interface holds a session fingerprint which is insufficient on its own. A client using the HTTP API must keep the cookie from sign-in. Signing out revokes that session. Password changes, role changes and deleting an account invalidate that account's sessions. Restarting the single worker invalidates all sessions. On a shared browser close the profile and clear its local site data after use.
