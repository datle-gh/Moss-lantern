# Moss Lantern

Moss Lantern syncs help articles from Zendesk to OptiBot’s OpenAI vector store.

## Local setup · Python 3.12 and PowerShell

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m pipeline.main --limit 30
```

Set `OPENAI_API_KEY` or `API_KEY` in `.env`. Docker includes guides and uploads automatically with a key.

Build with `docker build -t moss-lantern .` and run `docker run --rm --env-file .env -v moss-data:/app/data moss-lantern`.

## Chunking strategy and daily sync

The [uploader](pipeline/uploader.py) splits Markdown into files of up to **3,800 UTF-8 bytes**, preferring paragraph, line and word breaks. Each file repeats the title and URL for citations. A **4,096-token cap** with **zero overlap** avoids extra splits and duplicate text.

**[Daily job logs](logs/)** · The [Railway job](Dockerfile) checks SHA-256 hashes at 00:00 UTC. At 00:37 UTC, [GitHub Actions](.github/workflows/railway-logs.yml) uses the `RAILWAY_TOKEN` secret to archive a dated summary.

## “How do I add a YouTube video?”

In OpenAI Playground, use the [system prompt](prompt.txt) and connect File Search to the `vector_store_id` in `data/upload_state.json`.

|                                                       1. Question and file search                                                       |                                                               2. Step-by-step answer                                                                |                                                        3. Source and citations                                                        |
| :-------------------------------------------------------------------------------------------------------------------------------------: | :-------------------------------------------------------------------------------------------------------------------------------------------------: | :-----------------------------------------------------------------------------------------------------------------------------------: |
| [![OptiBot searches the uploaded documents for the YouTube question](screenshots/01-file-search.jpeg)](screenshots/01-file-search.jpeg) | [![OptiBot explains how to add a video in Files/Assets and configure playback](screenshots/02-instructions.jpeg)](screenshots/02-instructions.jpeg) | [![OptiBot links to the original guide and cites three Markdown files](screenshots/03-citations.jpeg)](screenshots/03-citations.jpeg) |
