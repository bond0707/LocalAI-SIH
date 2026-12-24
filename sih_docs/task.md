# SIH26117 implementation and acceptance checklist

Use this checklist for the offline build on `ved`. It maps the [MRPL brief](problem_statement.md) to the [current architecture](architecture_rationale.md) and distinguishes checks in the repository from evidence the host operator must collect. Earlier setup notes described separate network services and published demonstration credentials. Retire those credentials on any installation that used them.

## Requirements

| ID | Requirement | Evidence or remaining check |
| --- | --- | --- |
| M1 | Self-hosted deployment | Native launcher and a three-container workstation deployment. Test from a backup before upgrading a production database. |
| M2 | Multiple local weights | Chat and vision models come from a pre-staged Ollama store. An administrator shares selected models with users. |
| M3 | Automatic routing | Unit tests cover general, coding, reasoning and vision requests. The integration test checks real text and image inference. |
| M4 | Adding, loading and unloading models | Add trusted files offline. Verify load, cancellation, busy refusal, manual unload, idle release, memory saver and memory use on target hardware. |
| M5 | Local document search | Embedded Chroma and local embeddings, with private file indexes and separate collection grants. Test a read-only grant and revoke it. |
| M6 | Multimodal understanding | Use an installed model advertising vision. Check labels on synthetic images and compare with the source manually. |
| M7 | Local OCR | RapidOCR with verified weights and PDFium. Test mixed digital and image-only pages. Language and handwriting quality need representative samples. |
| M8 | Multi-step work | Scan, review, search, draft and export in one conversation. A user controls attachment, execution and download. |
| M9 | Iterative refinement | Run a reviewed script, inspect the output, ask the model to correct errors and rerun. Correction quality depends on the model. |
| M10 | Code sandbox | Pyodide runs in a disposable browser worker. Test no network, no shared globals, file boundaries and a deadline. |
| M11 | Spreadsheet processing | Read CSV, XLS and XLSX locally. Download a Markdown table as XLSX. Inspect generated sums and averages in a spreadsheet viewer. |
| M12 | Calculations with working | Ask for inputs, units, assumptions and intermediate results. Cross-check with an independent calculation. |
| M13 | Deliverables | Open and inspect DOCX, PPTX and XLSX exports. Re-index each file and search for a known tag. |
| M14 | Local file handling | Supply only selected input copies to a Python run and download the result. Host filesystem access stays disabled. |
| M15 | Verifiable network isolation | Review the administrator's socket counts and inspect host and client traffic independently. Physical separation and firewall validation are site tasks. |
| M16 | Hardening | Offline policy and route restrictions, access controls and staged assets. Review OS, browser, dependency and model provenance for every deployment. |

## Repeatable demonstrations

Use synthetic data and a clean, disposable installation. [Run the supplied tests](../docs/OFFLINE.md#verify-the-deployment) before the demonstration. Keep evidence from a private installation on premises.

### 1. Choose models for different tasks

1. Make at least one chat model and one vision model available to a test account. Open **Local models** and record the idle state.
2. With **Auto**, ask for a short plain-text summary. Then attach an image labelled “Pump 402” and ask for the printed number. Verify the selected model supports the input. A single capable model may handle several tasks.
3. Manually switch in the same conversation. Confirm earlier messages survive a reload. Wait for idle expiry or use **Unload** as administrator. A second ordinary user must see only their authorized weights.

### 2. From scan to deliverables

1. Scan a synthetic inspection report and review the extracted identifier and date. Create a private collection with a test memo containing a known reference. Grant read access to one account.
2. Ask for a draft approval note with background, evidence, open questions and a review line. Compare each statement with the scan and the cited memo. Require an explicit indication of any missing information.
3. Use **Download response** for Word. Request a table of counts and export Excel. Request a short briefing with section headings and export PowerPoint.
4. Open the files locally. Verify cell types, calculated summaries, text and pagination. Revoke the collection grant and confirm a new lookup is denied. Previously viewed content, downloads and chat messages may remain with the reader.

### 3. Code and correction

Ask for a Python program to total the values 5, 7 and 30. Inspect it and choose **Run**. Check the output against 42. Exercise a harmless calculation error in a separate run and give the traceback to the model for correction. Review the edit before rerunning. A deliberately slow test must time out without preventing a fresh job.

### 4. Vision and scanned pages

Compare the same typed label as a PNG, an image-only PDF and a mixed PDF. Check extraction against the original. Separately assess synthetic handwriting, ambiguous characters, rotated pages, drawings and photographs using site-representative samples. Escalate uncertain identifications to a human reviewer.

### 5. Network independence

Run the [two-client rehearsal](../docs/OFFLINE.md#rehearse-lan-access-without-publishing-ports) to verify shared inference and separate histories over private HTTPS. Repeat from two actual client devices with the intended site certificate.

Start cold with internet access denied. Keep the authorized LAN path available for a multi-user test. Verify login, chat, search, OCR, Python and exports. Compare **Local models → Server checks** with independent browser, DNS and host firewall observations. Include Ollama and native processes. For a standalone demonstration disconnect the network adapters before launch and repeat on loopback. Record actual results and test dates for the target site.
