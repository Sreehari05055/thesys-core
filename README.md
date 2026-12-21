

<div align="center">

# Thesys

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue?style=flat)](https://www.python.org/downloads/)
[![License: AGPL-3.0](https://img.shields.io/github/license/Sreehari05055/thesys-core?style=flat)](LICENSE)
[![Issues](https://img.shields.io/github/issues/Sreehari05055/thesys-core?style=flat)](https://github.com/Sreehari05055/thesys-core/issues)

</div>



Research workspace: search open-access papers (OpenAlex and arXiv), upload PDFs, ask questions with on-page highlights, compare papers on a claim, and export citations.

Citations jump to the PDF. To run it yourself, see [Setup](#setup).

**Don't want AI answers?** Thesys never has to write one. In non-reasoning mode you get verbatim passages from your own papers, opened in the PDF, and you draw the conclusions.

- **No AI-written text.** Nothing is generated, so there is no summary or claim that can be made up. Every result is a passage that exists in your documents.
- **Lower token use.** No long answer is generated, which keeps usage and cost down.
- **You stay in control.** Use it when you don't trust AI answers, or need conclusions you can trace to the source.

If that's what you want, see [Non-reasoning mode](#non-reasoning-mode).

## Features

### Non-reasoning mode

Ask a question and Thesys retrieves passages from your papers, checks each one against your question, and keeps only the relevant ones. Each kept passage is tagged **Highly relevant** or **Relevant**, with the highly relevant ones first. Click a passage to jump to it in the PDF.

![Search with relevance tags and the passage highlighted in the PDF](screenshots/non_reasoning_search_2.png)

Every query stays in a dropdown, with the newest one open. Passages are ranked and tagged per query, and the tags are saved with the chat.

![Relevance-tagged passages for a query](screenshots/non_reasoning_search.png)

Turn **Compare** on to see where your papers agree or disagree on a claim. Each retrieved pair of passages is classified as corroboratory, contradictory, or neutral, and the side panel lists the pairs with confidence next to the supporting document passages.

![Compare in non-reasoning mode](screenshots/comparison_non_reasoning.png)

### Reasoning mode: written answers with citations

**Chat over your research papers.** Answers cite sources in the document. Click a citation to jump the preview. **Full** highlights the whole retrieved passage; **Focused** (default) paints a tighter highlight on the same passage. Toggle in the PDF header.

![Full on-PDF highlights from a cited passage](screenshots/full_highlights.png)

![Focused line highlights vs Full passage](screenshots/precise_highlights.png)

**Reader mode.** Open a paper full-width, select text, and ask about that span.

![Reader mode](screenshots/reader_mode.png)

**Document summaries.** Follows a general format of problem statement, methodology, key findings, limitations, and metrics. Citations still jump to the highlighted passage.

![Document summary](screenshots/summary.png)

**Figures and diagrams.** Ingest describes plots, pipelines, and other figures so chat and summaries can cite them. Click a citation to highlight the figure on the page.

![Figure citation highlight](screenshots/image_support.png)

**Compare papers.** Select two or more library PDFs (or none, to use your whole library), turn Compare on, and ask about one claim. Each retrieved pair of passages is classified as corroboratory, contradictory, or neutral; the side panel lists those pairs with confidence. Without `TYPESAFE_API_KEY`, compare is unavailable.

![Compare papers on a claim](screenshots/compare.png)

**Discover papers.** Search open-access literature from OpenAlex and arXiv in one pool, then preview a record, open the link, or add it to the library.

![Paper search](screenshots/search_papers.png)

**Library and export.** Session files in one place. Bibliography export as BibTeX, RIS, EndNote, or CSV.

![My Library](screenshots/my_library.png)

![Citation export](screenshots/exports.png)

## How it runs

- **Frontend:** React (Vite) on port `5000`
- **Backend:** FastAPI on port `8000`
- **RAG:** [docling-rs](https://github.com/docling-project/docling.rs) ingest → Chroma + BGE embeddings → BGE reranker
- **OCR:** off by default (`DO_OCR=false`); set `DO_OCR=true` for scanned PDFs
- **Chat:** OpenAI via LangChain
- **Compare and non-reasoning relevance:** TypeSafe Jev (`TYPESAFE_API_KEY`)
- **Paper search:** OpenAlex + arXiv (open-access; optional OpenAlex API key)
- **Citations:** CiteAs (uses `EMAIL`)

App data is under `backend/data/`. First ingest downloads embedding/rerank weights (Hugging Face). GPU helps; CPU works and is slower.

## Setup

### 1. Configure

Copy `backend/.env.example` to `backend/.env` and set:

| Variable | Needed for |
|---|---|
| `OPENAI_API_KEY` | Chat (required) |
| `EMAIL` | Citations via CiteAs (required) |
| `TYPESAFE_API_KEY` | [TypeSafe](https://typesafe.ai) Jev: Compare and non-reasoning search |
| `OPENALEX_API_KEY` | Paper search (optional) |
| `DO_OCR` | Set to `true` to OCR scanned or image-only PDFs on ingest (slower). Default `false`. |

### 2a. Run with Docker

```bash
docker compose up --build
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The first build is large, and the first ingest downloads Hugging Face weights inside the container. `docker compose down` keeps the `thesys-data` volume (papers and chat). `docker compose down -v` deletes it.

### 2b. Run without Docker

Needs Python 3.11+ and Node.js 20+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp frontend/.env.example frontend/.env
```

Start the backend, then the frontend, in separate terminals:

```bash
cd backend
python main.py
```

```bash
cd frontend
npm install
npm run dev
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The UI talks to `VITE_API_BASE_URL` (default `http://127.0.0.1:8000`).

## License

[AGPL-3.0](LICENSE). Maintained by [Sreehari](https://github.com/Sreehari05055). [Issues](https://github.com/Sreehari05055/thesys-core/issues) and pull requests are welcome; start from an issue if the change is large.
