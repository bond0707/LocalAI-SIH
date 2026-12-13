# macOS installation

This edition of Open WebUI uses native Ollama on Apple silicon, a compiled local interface, and a private Python 3.11 environment. Use the [offline operations guide](../docs/OFFLINE.md) for trusted staging, upgrades, network policy and multiple users.

## Existing workstation

Back up the complete private data directory before opening an older database. The default location is `backend/data/`. Keep the backup, `.env` and private keys outside any served or synchronized folder.

From the project root, check that the prepared runtime is present.

```sh
command -v ollama
backend/.venv/bin/python --version
backend/.venv/bin/python -m pip check
test -s build/index.html
test -s build/pyodide/pyodide.asm.wasm
test -d "$HOME/.ollama/models/manifests"
test -d "$HOME/.ollama/models/blobs"
```

The home directory checks assume the default model store. If you have copied the approved store to another local volume, set `OLLAMA_MODELS` to its absolute path. It must contain both directories. Set `LOCALAI_WHEELS` only when preparing a new UI build with optional Pyodide packages.

```sh
sh backend/start.sh
```

Use [http://127.0.0.1:8080](http://127.0.0.1:8080). Leave the terminal running while using chat. Stop with Ctrl+C. The launcher controls its separate model process. It does not install Ollama, start a package manager or change an already running desktop service.

## Clean offline installation

1. Stage approved macOS installers, a wheelhouse built for the exact Python and Mac architecture, the Ollama store, and either the compiled frontend or a complete npm cache. Install any required native libraries from the approved media before disconnecting. Node is only needed to build the frontend.
2. Create the virtual environment and verify it using these commands. Replace the media path with your actual wheelhouse.

```sh
python3.11 -m venv backend/.venv
backend/.venv/bin/python -m pip install --no-index --disable-pip-version-check --find-links=/Volumes/Approved/wheelhouse -r backend/requirements.txt
backend/.venv/bin/python -m pip check
```

3. If `build/` was not transferred, use Node 22 and the prepared npm cache.

```sh
npm ci --offline --no-audit --no-fund
npm run build
```

4. Use a private `.env` only for required overrides. See [the settings example](../.env.example). Leave the signing key blank on a new installation to generate a private key locally. Preserve your existing private key during upgrades.
5. Start as described above. Create the first administrator on loopback, open **Local models → Server checks**, and verify the OCR and search status. Send a test message. Attach a synthetic scan and check the recognized text. Then unload the model while the queue is idle.
6. Keep one user per browser profile. For other devices follow [Serve a private network](../docs/OFFLINE.md#serve-a-private-network). Never expose the Ollama port directly.

## Resource planning

Use a small quantized chat model first. Native Ollama can use unified memory and Metal. Model files on disk, context state, vision features, the embedding model and browser Python all consume resources. Watch memory pressure in Activity Monitor. Shorten the context and keep-alive limits before trying larger weights. On an overloaded system stop unused inference services.
