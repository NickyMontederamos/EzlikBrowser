# EzlikMan Browser — PyQt6 (Full Updated Build)

Dark metallic UI (steel/gunmetal base, chrome/silver highlights, warm bronze undertones, black contrast). 
Logo preference: **assets/EzlikBrowser.ico** → **assets/logo.png** → **assets/dragon.svg**.

Multi‑tab, split view, reader mode, screenshots, basic ad/tracker block, optional video download (yt‑dlp).
Omnibox supports multi‑engine prefixes and `all:` meta search.

## Run
```
python -m venv .venv
. ./.venv/Scripts/Activate   # Windows
pip install -r requirements.txt
python app.py
```

## Omnibox examples
- `g: react hooks` (Google)
- `b: rust rayon` (Bing)
- `yx: llama.cpp build` (Yandex)
- `ddg: privacy` (DuckDuckGo)
- `gh: fastapi` (GitHub)
- `yt: synthwave mix` (YouTube)
- `sx: stable diffusion` (SearxNG at http://localhost:8080)
- `all: kubernetes service types` (opens Google+Bing in split view, others in new tabs)
- Bare text uses your DEFAULT_ENGINE (Google by default).
