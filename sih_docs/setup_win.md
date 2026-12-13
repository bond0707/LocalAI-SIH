# Windows installation

Use the native Windows launcher from PowerShell with Python 3.11 and a local Ollama executable. See the [offline operations guide](../docs/OFFLINE.md) before upgrading or sharing a server. Use a private directory protected by Windows account permissions and disk encryption. Exclude it from cloud synchronization.

## Start an existing installation

Back up the complete `backend\data` directory, private configuration, keys and any separate database first. Run these commands from the project root.

```powershell
Get-Command ollama
& .\backend\.venv\Scripts\python.exe --version
& .\backend\.venv\Scripts\python.exe -m pip check
Test-Path .\build\index.html
Test-Path .\build\pyodide\pyodide.asm.wasm
Test-Path "$HOME\.ollama\models\manifests"
Test-Path "$HOME\.ollama\models\blobs"
& .\backend\start_windows.bat
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080). The launcher starts an independent model process on loopback using the local model store. Leave the console open. Use Ctrl+C to stop. On a fresh installation create the administrator locally. A restart invalidates all current sessions.

## Prepare a disconnected machine

1. Transfer the approved installers, Microsoft runtime dependencies, a Python 3.11 Windows wheelhouse, the compiled `build` directory and the local Ollama model store. Match the machine's CPU architecture. The store needs both manifests and blobs. Verify checksums before installation.
2. Install the local software and create a fresh Python environment. Replace `D:\Approved\wheelhouse` with the staged location.

```powershell
py -3.11 -m venv backend\.venv
& .\backend\.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-index --find-links=D:\Approved\wheelhouse -r backend\requirements.txt
& .\backend\.venv\Scripts\python.exe -m pip check
```

3. Only when building the frontend locally, use Node 22, the existing npm lockfile and a complete pre-staged cache.

```powershell
npm.cmd ci --offline --no-audit --no-fund
npm.cmd run build
```

4. If using a custom model directory, set `$env:OLLAMA_MODELS = 'D:\Approved\Models'` in the launch console. Alternatively use forward slashes in a private `.env` file. See [the settings example](../.env.example). Do not overwrite existing private configuration.
5. Launch, open **Local models → Server checks**, confirm verified OCR weights and local search, then try a small model. Use Task Manager to check memory and GPU pressure. Stop any unnecessary second inference service.

## Private HTTPS clients

Create accounts locally and follow [the LAN instructions](../docs/OFFLINE.md#serve-a-private-network). Use restricted paths such as `C:/LocalAI-Secrets/server-chain.pem` and `C:/LocalAI-Secrets/server-key.pem` outside the repository. Allow only the web server's configured TCP port from the intended subnet in the appropriate Windows Firewall profile. Block Internet egress at the network boundary and check the rule from a separate managed client. Keep the model and database ports private.

These instructions describe the Windows launch path. Verify them on a Windows test machine with your approved drivers and wheels before deployment.
