
from PyQt6.QtWebEngineCore import QWebEngineUrlRequestInterceptor

class SimpleInterceptor(QWebEngineUrlRequestInterceptor):
    def __init__(self, patterns, on_block=None):
        super().__init__()
        self.patterns = [p.strip().lower() for p in patterns if p.strip() and not p.strip().startswith("#")]
        self.on_block = on_block

    def interceptRequest(self, info):
        url = info.requestUrl().toString().lower()
        for pat in self.patterns:
            if pat in url:
                info.block(True)
                if self.on_block:
                    self.on_block(url)
                return
        info.block(False)

def load_blocklist(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.readlines()
    except Exception:
        return []
