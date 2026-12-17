# Moss Lantern

Moss Lantern syncs OptiSigns help articles from Zendesk to OptiBot’s OpenAI vector store.

## Local setup · Python 3.12 and PowerShell

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m pipeline.main --limit 30
```

To include the YouTube guide and upload the articles, set `OPENAI_API_KEY` in `.env` and append `--article 360051014713 --upload` to the last command.

## Chunking strategy

The [uploader](pipeline/uploader.py) splits Markdown at **3,800 UTF-8 bytes** or less, preferring paragraph breaks, then line breaks and spaces. Each chunk repeats the title and URL so OptiBot can cite any passage.

The uploader sends each chunk as a separate file and sets a **4,096-token cap** with **zero overlap** in OpenAI to avoid extra splits and duplicate text.

**[Railway job log](logs/railway-2026-12-17.txt)** · 31 articles · 122 indexed chunks · 0 failures  
The [Docker job](Dockerfile) runs daily at 00:00 UTC, using SHA-256 hashes in `/app/data` to skip unchanged articles.

## “How do I add a YouTube video?”

In OpenAI Playground, use the [system prompt](prompt.txt) and connect File Search to the `vector_store_id` in `data/upload_state.json`.

|                                                       1. Question and file search                                                       |                                                               2. Step-by-step answer                                                                |                                                        3. Source and citations                                                        |
| :-------------------------------------------------------------------------------------------------------------------------------------: | :-------------------------------------------------------------------------------------------------------------------------------------------------: | :-----------------------------------------------------------------------------------------------------------------------------------: |
| [![OptiBot searches the uploaded documents for the YouTube question](screenshots/01-file-search.jpeg)](screenshots/01-file-search.jpeg) | [![OptiBot explains how to add a video in Files/Assets and configure playback](screenshots/02-instructions.jpeg)](screenshots/02-instructions.jpeg) | [![OptiBot links to the original guide and cites three Markdown files](screenshots/03-citations.jpeg)](screenshots/03-citations.jpeg) |
