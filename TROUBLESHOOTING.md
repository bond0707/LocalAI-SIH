# Troubleshooting the offline workbench

Start with synthetic input. Keep logs, configuration, screenshots and documents on the machine. Use the [operator guide](docs/OFFLINE.md) for staging, backup and network checks. Avoid running two application processes against the same data.

## The browser shows a blank page or a server error

- Run `make preflight` from the project root. On Windows use `backend\.venv\Scripts\python.exe -B scripts\check-offline.py`. Missing files must be supplied from a trusted offline package set.
- Start the native application with `sh backend/start.sh` or `backend\start_windows.bat`. Keep its console open. Visit the configured URL, normally [the local app](http://127.0.0.1:8080). Docker serves [port 3000](http://127.0.0.1:3000) on the host.
- A missing or outdated `build/` can cause a blank page or mismatched scripts. Build from the current checkout using `npm run build` with staged packages, then restart the server. Sign out, close other tabs and retry in a clean browser profile.
- Check that the web port is free. The managed Ollama service also needs its own unused loopback port, normally `11435`. Configure `LOCALAI_OLLAMA_PORT` to change it.

## Accounts or conversations appear to be missing

Stop if an existing system offers a new administrator signup. Check `DATA_DIR`, the database location and Docker volume names before proceeding. A new volume starts with no accounts. A separate installation will not show native user data automatically. Restore a consistent backup if needed.

Create the first account from the server on loopback before enabling LAN mode. Subsequent accounts are created in **Admin Panel → Users**. Ensure the account has the **User** role. A pending account cannot chat. A restart, expiration, credential change or role change requires a new login. Use different OS or browser profiles for different people.

## No chat models appear

- As administrator, inspect **Local models → Server checks**. Confirm that Ollama is ready and the staged store contains both manifests and blobs. `scripts/check-offline.py --hash-models` can verify a managed native store.
- A regular account needs a grant. Open **Local models → Access** and grant the account or its group access. Check **All users** when every signed-in account should have the model. An embedding model by itself cannot answer chat. A cloud alias or a remote server is unavailable.
- If an operator manages Ollama separately, check its loopback address and apply the [offline runtime settings](docs/OFFLINE.md#start-locally) to that process. Never expose the raw model endpoint to clients.

## Slow responses, memory pressure or busy model controls

Check the queue in **Local models**. Cancel an unwanted generation and wait for the request to finish. Administrators can unload an idle model or the search model. Select smaller weights, lower `LOCALAI_CONTEXT_LIMIT` and `LOCALAI_OUTPUT_LIMIT` together or shorten `LOCALAI_KEEP_ALIVE`. Restart after changing environment settings. Large files can require several embedding batches. Changing tasks on a low-memory server can reload weights.

## A scan or attachment fails

- Use **Scan text (OCR)** for an image or scanned PDF. Verify the three local weights under **Server checks**. Resize or split oversized inputs. Check the extracted text manually before attaching it.
- For a raw photograph, use a local model with vision support. OCR extracts printed text and may miss diagram structure or handwriting.
- A regular upload needs a working local search model. Check `RAG_EMBEDDING_MODEL`. Re-index documents after changing the embedding model. Ensure the current account can read the referenced collection.
- Convert encrypted, macro-enabled or legacy presentation and word-processing files locally to modern Office documents or PDF. Split large archives. Save a spreadsheet with calculated values or export CSV if cells appear empty.

## Python fails or a package is missing

The **Run** button uses the browser. Use a current managed browser with WebAssembly enabled. Core Python works with the built assets. Additional packages need matching, verified Pyodide wheels staged at build time. Rebuild and restart after staging them. Use `/mnt/uploads` for input copies and `/mnt/output` for output files. Download the outputs before leaving the conversation. Each run starts fresh.

## A LAN client receives a refusal or certificate warning

Use the exact hostname and port in `LOCALAI_SITE_ORIGIN`. Match `PORT` to that HTTPS origin. Check private DNS, certificate names and validity, internal CA trust, the server bind address and the client subnet. Check firewall policy for the one web port. Requests through unexpected host names, forwarded headers and cross-site origins are refused. Do not disable TLS or authentication to resolve a routing issue.

## An offline check reports a blocked connection

Pause confidential work. Repeat the action with synthetic data, check for stale configuration and review the server, model process and client network logs locally. The administrator counters cover ordinary Python socket events since startup. They cannot certify the whole machine. Follow the [verification procedure](docs/OFFLINE.md#verify-the-deployment).
