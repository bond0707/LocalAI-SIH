# LocalAI — Sovereign Industrial AI Workbench

An offline edition of **Open WebUI** for Smart India Hackathon [SIH26117](sih_docs/problem_statement.md) at Mangalore Refinery and Petrochemicals Limited (MRPL). One workstation or server runs the models, stores conversations and processes documents. Other people can use a browser over a private HTTPS network.

## Start a prepared workstation

Use a disconnected network or enforce outbound firewall rules on the server **and** client devices. Back up an existing database, uploads, vector store and keys before the first start. The server applies database migrations.

From the repository root on macOS or Linux, run

```sh
make preflight
sh backend/start.sh
```

On Windows, run `backend\start_windows.bat`. Open [http://127.0.0.1:8080](http://127.0.0.1:8080) and create the first administrator locally. Further accounts are created by an administrator. A server restart ends active sessions.

For a new installation, [prepare the offline files and models](docs/OFFLINE.md#prepare-the-files) first. See the [macOS guide](sih_docs/setup_mac.md), [Windows guide](sih_docs/setup_win.md) and [isolated Docker setup](docs/OFFLINE.md#docker-on-a-single-workstation).

## Use it

| Goal | Where to start |
| --- | --- |
| Chat | Choose **Auto** or a specific installed model. Responses stream into private chat history. |
| Compare replies | When several models answer a prompt, choose **Use this response** on desktop or a model tab on mobile. **Merge Responses** combines the displayed alternatives using the selected local model. |
| Control memory | Open **Local models**. Administrators can load or unload weights. The default idle timeout is two minutes. Administrators can turn on **Memory saver** for immediate release after each reply or search. |
| Share a server | Create accounts in **Admin Panel → Users**. Use **Local models → Access** for people or groups. **All users** includes every signed-in account. Follow the [LAN setup](docs/OFFLINE.md#serve-a-private-network) before connecting other devices. |
| Review a scan | Choose **Scan text (OCR)** in the attachment menu. Correct the text and attach it, or send an image to a local vision model. |
| Search internal files | Attach a document or an authorized knowledge collection. Check the cited passage before using the answer. This needs a local embedding model. |
| Run Python | Review the code, optionally choose **Add local files**, then click **Run**. Use **Stop** to cancel a calculation. Files added at the code block stay in the browser. Additional packages must be staged locally. |
| Produce a file | Choose **Download response** on an assistant message to export Word, Excel or PowerPoint. Check results before approving or distributing them. |

For a rehearsal without opening a host port, follow the [two-client HTTPS test](docs/OFFLINE.md#rehearse-lan-access-without-publishing-ports). It creates a disposable internal Docker network and temporary accounts.

## Operating limits

- Model files, the compiled interface, OCR weights and dependencies must already be present. The running application does not install missing models, plugins or Python packages.
- The default launcher starts its own loopback Ollama process on port `11435` using the existing local model store. It limits concurrent inference and queues requests to reduce peak memory. A model must still fit the host.
- The server does not offer web search, cloud providers, remote tools, a host shell, public signup or public chat links. Client-side code runs in a disposable browser worker. Treat untrusted code and files with care.
- The host administrator controls local storage. Enable disk encryption and protect backups. Login separation is enforced by the application. It cannot protect data against someone who controls the operating system.
- A disconnected network or external egress controls are required for a verifiable air gap. The built-in Python socket counters cover only one part of the deployment. [Verify your deployment](docs/OFFLINE.md#verify-the-deployment) with synthetic data before using confidential material.

## Project guide

- [Change record](new_updates.md) lists the work in this edition and the verification results.
- [Offline operation and upgrades](docs/OFFLINE.md) covers setup, memory limits, TLS, backups and tests.
- [Architecture](sih_docs/architecture_rationale.md) describes the trust boundaries and model selection.
- [Acceptance checklist](sih_docs/task.md) maps the industrial use cases to verification steps.
- [Troubleshooting](TROUBLESHOOTING.md) and [security reporting](docs/SECURITY.md) cover operational issues.
- `backend/open_webui/` contains the FastAPI application. `src/` contains the Svelte UI. `backend/data/` is the default private storage location.

## License

This repository contains Open WebUI code and project-specific work. Review [LICENSE](LICENSE), [LICENSE_HISTORY](LICENSE_HISTORY), and [LICENSE_NOTICE](LICENSE_NOTICE) before redistributing builds or modified assets.
