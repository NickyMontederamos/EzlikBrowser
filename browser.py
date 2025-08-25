
import os, sys, pathlib, datetime
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import (
    QWebEngineProfile,
    QWebEnginePage,
    QWebEngineDownloadRequest,
    QWebEngineSettings,
)
from i18n import STRINGS
from adblock import SimpleInterceptor, load_blocklist

try:
    import yt_dlp
    YT_AVAILABLE = True
except Exception:
    YT_AVAILABLE = False

HOME_URL = "https://duckduckgo.com/?kae=d&k7=1"  # default; omnibox can override
APP_DIR = pathlib.Path(__file__).parent.resolve()
SCREENSHOT_DIR = APP_DIR / "screenshots"
BLOCKLIST_PATH = APP_DIR / "blocklist.txt"

# Multi-engine map
ENGINE_URLS = {
    "g":  "https://www.google.com/search?q={q}&hl=en&gl=us&pws=0",
    "b":  "https://www.bing.com/search?q={q}&setlang=en",
    "br": "https://search.brave.com/search?q={q}&source=web",
    "ddg":"https://duckduckgo.com/?q={q}&kp=-1",
    "yx": "https://yandex.com/search/?text={q}",
    "w":  "https://en.wikipedia.org/wiki/Special:Search?search={q}",
    "gh": "https://github.com/search?q={q}&type=repositories",
    "so": "https://stackoverflow.com/search?q={q}",
    "yt": "https://www.youtube.com/results?search_query={q}",
    "sx": "http://localhost:8080/search?q={q}",
}
DEFAULT_ENGINE = "g"

def ensure_dirs():
    SCREENSHOT_DIR.mkdir(exist_ok=True)

def qenc(s: str) -> str:
    return bytes(QtCore.QUrl.toPercentEncoding(s)).decode()

class BrowserPane(QtWidgets.QWidget):
    """A single pane with its own WebEngineView and Profile (for isolation)."""
    def __init__(self, lang="en"):
        super().__init__()
        self.lang = lang
        self.strings = STRINGS[self.lang]

        self.profile = QWebEngineProfile(self)  # isolated cookies/storage
        self.profile.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        self.profile.settings().setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
        self.profile.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        self.profile.settings().setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)

        patterns = load_blocklist(str(BLOCKLIST_PATH))
        self.interceptor = SimpleInterceptor(patterns, on_block=self._on_block)
        self.profile.setUrlRequestInterceptor(self.interceptor)

        self.view = QWebEngineView(self)
        page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(page)
        self.view.setUrl(QtCore.QUrl(HOME_URL))

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(self.view)

    def _on_block(self, url):
        pass

    def load_url(self, s: str):
        s = s.strip()
        if "://" in s or s.startswith("about:"):
            self.view.setUrl(QtCore.QUrl(s))
            return

        # prefix mode "xx: query" or "all: query"
        if ":" in s and len(s.split(":", 1)[0]) <= 3:
            prefix, q = s.split(":", 1)
            prefix = prefix.lower().strip()
            q = q.strip()

            if prefix == "all":
                engines = ["g", "b"]  # first two go to split-view panes
                u1 = ENGINE_URLS["g"].format(q=qenc(q))
                u2 = ENGINE_URLS["b"].format(q=qenc(q))
                # Tell MainWindow to split and set URLs
                mw = self.window()
                if hasattr(mw, "open_split_with"):
                    mw.open_split_with(u1, u2)
                    # open extras as new tabs
                    for eng in ["br", "yx"]:
                        mw.tabs.add_new_tab(ENGINE_URLS[eng].format(q=qenc(q)))
                else:
                    self.view.setUrl(QtCore.QUrl(u1))
                return

            if prefix in ENGINE_URLS:
                u = ENGINE_URLS[prefix].format(q=qenc(q))
                self.view.setUrl(QtCore.QUrl(u))
                return

        # default engine
        u = ENGINE_URLS.get(DEFAULT_ENGINE, ENGINE_URLS["g"]).format(q=qenc(s))
        self.view.setUrl(QtCore.QUrl(u))

    def run_reader_mode(self):
        js = r"""
        (function(){
            try {
                const styleId = 'ez_reader_css';
                let s = document.getElementById(styleId);
                if (s) { s.remove(); return 'off'; }
                s = document.createElement('style'); s.id = styleId;
                s.innerHTML = `
                    header, nav, aside, footer, [role="banner"], [role="navigation"], [role="complementary"], .ad, .ads, .advert, .promo, .subscribe, .cookie, .newsletter { display:none !important; }
                    body { background:#0d1016 !important; color:#e8eaee !important; }
                    article, main, #main, .content, .post, .article { 
                        max-width: 850px; margin: 32px auto !important; padding: 0 20px;
                        font-size: 18px; line-height: 1.7;
                        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Inter, Arial, sans-serif;
                    }
                    img, video { max-width: 100% !important; height: auto !important; }
                    a { color: #b0c7ff !important; }
                    h1,h2,h3 { margin-top: 1.2em; }
                `;
                document.documentElement.appendChild(s);
                return 'on';
            } catch(e){ return 'error'; }
        })();
        """
        self.view.page().runJavaScript(js)

    def screenshot(self):
        pix = self.view.grab()
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = SCREENSHOT_DIR / f"screenshot_{ts}.png"
        pix.save(str(path))

    def video_download(self, parent=None):
        if not YT_AVAILABLE:
            QtWidgets.QMessageBox.information(parent, "yt-dlp", STRINGS[self.lang]["video_dl_missing"])
            return
        url = self.view.url().toString()
        save_dir = QtWidgets.QFileDialog.getExistingDirectory(parent, "Save to…", str(pathlib.Path.home() / "Downloads"))
        if not save_dir:
            return

        def run_dl():
            ydl_opts = {"outtmpl": os.path.join(save_dir, "%(title)s.%(ext)s"), "noplaylist": True}
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])
                QtWidgets.QMessageBox.information(parent, "Done", STRINGS[self.lang]["saved_to"].format(path=save_dir))
            except Exception as e:
                QtWidgets.QMessageBox.critical(parent, "Download failed", str(e))

        worker = QtCore.QThread()
        obj = QtCore.QObject()
        obj.moveToThread(worker)
        worker.started.connect(run_dl)
        worker.start()

class TabWidget(QtWidgets.QTabWidget):
    def __init__(self, lang="en", status_cb=None):
        super().__init__()
        self.lang = lang
        self.status_cb = status_cb
        self.setDocumentMode(True)
        self.setTabsClosable(True)
        self.setMovable(True)
        self.tabCloseRequested.connect(self.close_tab)
        self.add_new_tab(HOME_URL)

    def current_pane(self) -> BrowserPane:
        w = self.currentWidget()
        if isinstance(w, QtWidgets.QSplitter):
            return w.widget(0)
        return w

    def add_new_tab(self, url=None):
        pane = BrowserPane(lang=self.lang)
        if url:
            pane.load_url(url)
        idx = self.addTab(pane, "New Tab")
        self.setCurrentIndex(idx)
        pane.view.titleChanged.connect(lambda t, p=pane: self._update_title(p, t))
        pane.view.urlChanged.connect(lambda u, p=pane: self._update_title(p, p.view.title()))
        return pane

    def _update_title(self, pane, title):
        i = self.indexOf(pane) if isinstance(pane, QtWidgets.QWidget) else -1
        if i >= 0:
            self.setTabText(i, title[:20] + ("…" if len(title) > 20 else ""))

    def close_tab(self, index):
        if self.count() == 1:
            self.widget(index).deleteLater()
            self.add_new_tab(HOME_URL)
            self.removeTab(index)
        else:
            w = self.widget(index)
            self.removeTab(index)
            w.deleteLater()

    def toggle_split(self):
        w = self.currentWidget()
        if isinstance(w, QtWidgets.QSplitter):
            left = w.widget(0)
            w.widget(1).deleteLater()
            self.removeTab(self.currentIndex())
            idx = self.insertTab(self.currentIndex(), left, self.tabText(self.currentIndex()))
            self.setCurrentIndex(idx)
        else:
            pane_left = w
            pane_right = BrowserPane(lang=self.lang)
            pane_right.load_url(pane_left.view.url().toString())
            split = QtWidgets.QSplitter()
            split.addWidget(pane_left)
            split.addWidget(pane_right)
            split.setSizes([1,1])
            self.removeTab(self.currentIndex())
            idx = self.insertTab(self.currentIndex(), split, self.tabText(self.currentIndex()))
            self.setCurrentIndex(idx)

class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, lang="en"):
        super().__init__()
        self.lang = lang
        self.strings = STRINGS[self.lang]
        self.setWindowTitle(self.strings["app_name"])

        # Icon preference: ico -> png -> svg
        icon_ico = (pathlib.Path(__file__).parent / "assets" / "EzlikBrowser.ico")
        icon_png = (pathlib.Path(__file__).parent / "assets" / "logo.png")
        icon_svg = (pathlib.Path(__file__).parent / "assets" / "dragon.svg")
        icon_path = icon_ico if icon_ico.exists() else (icon_png if icon_png.exists() else icon_svg)
        self.setWindowIcon(QtGui.QIcon(str(icon_path.resolve())))

        self.resize(1280, 800)

        self.tabs = TabWidget(lang=self.lang, status_cb=self.statusBar().showMessage)
        self.setCentralWidget(self.tabs)

        self._build_toolbar()
        self._build_menus()

        self.statusBar().showMessage(self.strings["status_ready"])

        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+L"), self, activated=self.addr_edit.setFocus)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+T"), self, activated=lambda: self.tabs.add_new_tab(HOME_URL))
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+W"), self, activated=lambda: self.tabs.close_tab(self.tabs.currentIndex()))
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Shift+S"), self, activated=self.tabs.toggle_split)
        QtGui.QShortcut(QtGui.QKeySequence("F9"), self, activated=self.reader_mode)
        QtGui.QShortcut(QtGui.QKeySequence("F12"), self, activated=self.screenshot)

    def _build_toolbar(self):
        tb = QtWidgets.QToolBar()
        tb.setIconSize(QtCore.QSize(18,18))
        self.addToolBar(tb)

        s = self.strings
        icon_back = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_ArrowBack)
        icon_forward = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_ArrowForward)
        icon_reload = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_BrowserReload)
        icon_stop = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_BrowserStop)
        icon_home = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_DirHomeIcon)

        self.act_back = tb.addAction(icon_back, s["back"], lambda: self.tabs.current_pane().view.back())
        self.act_forward = tb.addAction(icon_forward, s["forward"], lambda: self.tabs.current_pane().view.forward())
        self.act_reload = tb.addAction(icon_reload, s["reload"], lambda: self.tabs.current_pane().view.reload())
        self.act_stop = tb.addAction(icon_stop, s["stop"], lambda: self.tabs.current_pane().view.stop())
        self.act_home = tb.addAction(icon_home, s["home"], lambda: self.tabs.current_pane().load_url(HOME_URL))

        tb.addSeparator()

        self.addr_edit = QtWidgets.QLineEdit()
        self.addr_edit.setPlaceholderText(s["url_placeholder"])
        self.addr_edit.returnPressed.connect(self._go_address)
        addr_widget = QtWidgets.QWidget()
        addr_layout = QtWidgets.QHBoxLayout(addr_widget)
        addr_layout.setContentsMargins(0,0,0,0)
        addr_layout.addWidget(self.addr_edit)
        tb.addWidget(addr_widget)

        tb.addSeparator()

        self.btn_reader = tb.addAction("📰 " + s["reader_mode"], self.reader_mode)
        self.btn_split = tb.addAction("🧩 " + s["split_view"], self.toggle_split)
        self.btn_shot = tb.addAction("📸 " + s["screenshot"], self.screenshot)

        self.btn_dl = tb.addAction("⬇ " + s["video_dl"], self.video_dl)
        self.btn_dl.setEnabled(YT_AVAILABLE)

        self.btn_newtab = tb.addAction("➕ " + s["new_tab"], lambda: self.tabs.add_new_tab(HOME_URL))
        self.btn_closetab = tb.addAction("✖ " + s["close_tab"], lambda: self.tabs.close_tab(self.tabs.currentIndex()))

    def _build_menus(self):
        menubar = self.menuBar()
        s = self.strings
        m_lang = menubar.addMenu(s["language"])
        act_en = m_lang.addAction("Alt+E " + s["english"])
        act_fil = m_lang.addAction("Alt+T " + s["tagalog"])
        act_en.triggered.connect(lambda: self._switch_lang("en"))
        act_fil.triggered.connect(lambda: self._switch_lang("fil"))

    def _switch_lang(self, lang):
        self.lang = lang
        self.strings = STRINGS[self.lang]
        self.menuBar().clear()
        self._build_menus()
        self._relabel_toolbar()
        self.setWindowTitle(self.strings["app_name"])

    def _relabel_toolbar(self):
        s = self.strings
        self.act_back.setText(s["back"])
        self.act_forward.setText(s["forward"])
        self.act_reload.setText(s["reload"])
        self.act_stop.setText(s["stop"])
        self.act_home.setText(s["home"])
        self.btn_reader.setText("📰 " + s["reader_mode"])
        self.btn_split.setText("🧩 " + s["split_view"])
        self.btn_shot.setText("📸 " + s["screenshot"])
        self.btn_dl.setText("⬇ " + s["video_dl"])
        self.btn_newtab.setText("➕ " + s["new_tab"])
        self.btn_closetab.setText("✖ " + s["close_tab"])
        self.addr_edit.setPlaceholderText(s["url_placeholder"])

    def _go_address(self):
        url = self.addr_edit.text().strip()
        self.tabs.current_pane().load_url(url)

    def toggle_split(self):
        self.tabs.toggle_split()
        w = self.tabs.currentWidget()
        if isinstance(w, QtWidgets.QSplitter):
            self.btn_split.setText("🧩 " + STRINGS[self.lang]["unsplit_view"])
        else:
            self.btn_split.setText("🧩 " + STRINGS[self.lang]["split_view"])

    def reader_mode(self):
        self.tabs.current_pane().run_reader_mode()

    def screenshot(self):
        ensure_dirs()
        pix = self.tabs.current_pane().view.grab()
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = SCREENSHOT_DIR / f"screenshot_{ts}.png"
        pix.save(str(path))
        self.statusBar().showMessage(STRINGS[self.lang]["save_screenshot"].format(path=str(path)), 5000)

    def video_dl(self):
        self.tabs.current_pane().video_download(self)

    # Used by "all:" search
    def open_split_with(self, left_url: str, right_url: str):
        w = self.tabs.currentWidget()
        if isinstance(w, QtWidgets.QSplitter):
            left = w.widget(0); right = w.widget(1)
            left.view.setUrl(QtCore.QUrl(left_url))
            right.view.setUrl(QtCore.QUrl(right_url))
        else:
            # toggle and set
            self.tabs.toggle_split()
            w = self.tabs.currentWidget()
            if isinstance(w, QtWidgets.QSplitter):
                w.widget(0).view.setUrl(QtCore.QUrl(left_url))
                w.widget(1).view.setUrl(QtCore.QUrl(right_url))

def run_app(lang="en"):
    app = QtWidgets.QApplication(sys.argv)
    # Apply metallic theme
    with open((pathlib.Path(__file__).parent / "metallic.qss"), "r", encoding="utf-8") as f:
        app.setStyleSheet(f.read())
    w = MainWindow(lang=lang)
    w.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    ensure_dirs()
    run_app("en")
