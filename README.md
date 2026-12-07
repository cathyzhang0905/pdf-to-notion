# notion-pdf

A standalone Python tool to import PDFs into Notion as **PPT-style slideshows**. Each page becomes a full-width image block you can scroll through like a presentation.

Also works as a **Claude Code skill** — just copy `SKILL.md` and Claude will handle it conversationally.

## Features

- 📄 Converts every PDF page to a high-quality image
- 🖼️ Inserts pages as image blocks in Notion (scroll like a slideshow)
- 🎨 Auto-generates a unique cover photo (Unsplash) and icon (DiceBear) per document
- 🗂️ Works with **any** Notion database (title property detected automatically) or a plain parent page
- 🏷️ Sets Status and Tags when your database has them
- 💬 Plain-language error messages (e.g. "share the database with your integration")
- 🔐 All API keys loaded from `.env` — nothing hardcoded

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure API keys

```bash
cp .env.example .env
```

Edit `.env` and fill in your keys:

| Variable | Required | Where to get it |
|---|---|---|
| `NOTION_TOKEN` | ✅ | notion.so/profile/integrations → New integration |
| `NOTION_DATABASE_ID` | one of these two | Database ID or the full database link |
| `NOTION_PARENT_PAGE_ID` | one of these two | Page ID or the full page link |
| `UNSPLASH_ACCESS_KEY` | Optional | [unsplash.com/developers](https://unsplash.com/developers) — for cover images |

Then open your database (or page) in Notion → **•••** → **Connections** → add your integration.

### 3. Run

```bash
python3 notion_pdf_import.py "/path/to/file.pdf"
```

That's it. No Claude Code required.

## Usage

```bash
python3 notion_pdf_import.py "/path/to/file.pdf" [options]
```

| Option | Default | Description |
|---|---|---|
| `--title` | filename | Override the Notion page title |
| `--status` | — | Sets the database's `Status` property, if it has one |
| `--tags` | — | Comma-separated tags for a multi-select `Tags` property, if it has one |
| `--dpi` | `150` | Lower it (e.g. `100`) for very long PDFs |
| `--no-cover` / `--no-icon` | — | Skip the cover photo / icon |
| `--dry-run` | — | Only convert the PDF and report; nothing is sent to Notion |

**Example:**
```bash
python3 notion_pdf_import.py "~/Downloads/report.pdf" \
  --title "Q1 AI Research Report" \
  --status "Reading" \
  --tags "AI,Research"
```

## Using as a Claude Code Skill (optional)

If you use [Claude Code](https://claude.ai/code), you can install this as a skill so Claude handles it conversationally:

```bash
mkdir -p ~/.claude/skills/notion-pdf-slideshow
cp SKILL.md notion_pdf_import.py ~/.claude/skills/notion-pdf-slideshow/
```

Then just tell Claude:
> "Import this PDF into Notion"

Claude will ask for the file path and run the script automatically.

## How it works

```
PDF file
  └─ pypdfium2 → JPEG images (150 DPI)
       └─ Notion file upload API → stored in your own workspace
            └─ Notion API → image blocks in new page
                              + Unsplash cover photo
                              + DiceBear icon
```

## Requirements

- Python 3.9+
- macOS / Linux / Windows
- Free API accounts: Notion, Unsplash (optional)

## License

MIT

---

## About the builder

Built by **Cathy** ([@cathyzhang0905](https://github.com/cathyzhang0905)) — AI-native PM. Senior PM at DiDi, pivoting to AI-native product roles. I build tools at the intersection of [agent oversight](https://github.com/cathyzhang0905/agent-cockpit) and [personal information processing](https://github.com/cathyzhang0905).

Interested in **agent collaboration / vertical agents / AI PM workflows / eval methodology**? Open an issue or reach me at [@cathyzhang0905](https://github.com/cathyzhang0905).
