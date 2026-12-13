"""Hierarchical 2-Level Hybrid Rules + TF-IDF ML Classifier & Folder Recommender."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import logging
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import unquote

import docx
import joblib
import openpyxl
from pypdf import PdfReader
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import Pipeline

from petitsort.config import MODEL_PATH, Settings

logging.getLogger("pypdf").setLevel(logging.ERROR)

DOC_EXTS = frozenset({".pdf", ".docx", ".xlsx", ".txt", ".md"})
EXTRA_DOC_EXTS = frozenset({
    ".doc", ".xls", ".ppt", ".pptx", ".csv", ".rtf",
    ".pages", ".numbers", ".key", ".epub", ".odt", ".ods", ".odp",
})
IMAGE_EXTS = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif", ".gif", ".svg",
    ".bmp", ".tiff", ".tif", ".ico", ".psd", ".ai", ".raw", ".cr2", ".nef",
})
VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv"})
INSTALLER_EXTS = frozenset({".dmg", ".iso", ".pkg", ".exe", ".msi", ".appimage"})
ARCHIVE_EXTS = frozenset({".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst"})
AUDIO_EXTS = frozenset({".mp3", ".wav", ".m4a", ".aac", ".ogg", ".aiff", ".opus"})
CODE_EXTS = frozenset({
    ".py", ".js", ".ts", ".tsx", ".jsx", ".swift", ".go", ".rs", ".java",
    ".c", ".cpp", ".h", ".json", ".yaml", ".yml", ".toml", ".xml", ".sql",
    ".sh", ".html", ".css", ".ipynb", ".pcap", ".pcapng", ".cap",
})
SCREENSHOT_EXTS = frozenset({".png", ".jpg", ".jpeg", ".mov", ".mp4"})
SKIP_DIRS = frozenset({
    ".venv", "venv", "node_modules", "__pycache__", ".git",
})

_YM_DASH_RE = re.compile(r"(20\d{2})[-_](0[1-9]|1[0-2])")
_DMY_COMPACT_RE = re.compile(r"(?:^|[^0-9])(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2])(20\d{2})(?:[^0-9]|$)")
_SCREENSHOT_NAME_RE = re.compile(r"^(Screenshot|Screen Recording)\b", re.IGNORECASE)

_STOP_TOPIC_WORDS = frozenset({
    "modul", "practicum", "praktikum", "lecture", "notes", "materi", "soal",
    "jawaban", "tugas", "individu", "kelompok", "laporan", "final", "draft",
    "revisi", "file", "document", "dokumen", "pdf", "docx", "xlsx", "cdl",
    "lec", "lab", "exam", "ujian", "dasar", "pengantar", "the", "and", "for",
    "with", "from", "that", "this", "yang", "dan", "untuk", "pada", "dalam",
})


@dataclass
class Decision:
    category: str
    method: str
    confidence: float
    dest_dir: Path | None
    reason: str
    predicted_label: str | None = None
    recommended_new_folder: str | None = None
    needs_create: bool = False


def extract_year_month(path: Path) -> str:
    """Infer YYYY-MM from filename date patterns, falling back to file mtime."""
    name = path.name
    m = _YM_DASH_RE.search(name)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m2 = _DMY_COMPACT_RE.search(name)
    if m2:
        return f"{m2.group(3)}-{m2.group(2)}"
    try:
        ts = path.stat().st_mtime
    except OSError:
        return datetime.now().strftime("%Y-%m")
    return datetime.fromtimestamp(ts).strftime("%Y-%m")


@lru_cache(maxsize=256)
def _extract_text_cached(path_str: str, mtime_ns: int, size: int, max_chars: int) -> str:
    """Cache extracted text by path, mtime_ns, and size."""
    del mtime_ns, size
    path = Path(path_str)
    ext = path.suffix.lower()
    chunks: list[str] = [unquote(path.stem).replace("_", " ").replace("-", " ")]
    try:
        if ext == ".pdf":
            reader = PdfReader(path_str)
            for page in reader.pages[:3]:
                txt = page.extract_text() or ""
                if txt:
                    chunks.append(txt)
        elif ext == ".docx":
            doc = docx.Document(path_str)
            for p in doc.paragraphs[:120]:
                if p.text.strip():
                    chunks.append(p.text.strip())
            for tbl in doc.tables[:4]:
                for row in tbl.rows[:15]:
                    row_txt = " ".join(c.text.strip() for c in row.cells if c.text.strip())
                    if row_txt:
                        chunks.append(row_txt)
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(path_str, read_only=True, data_only=True)
            try:
                chunks.extend(wb.sheetnames)
                for sheet_name in wb.sheetnames[:2]:
                    ws = wb[sheet_name]
                    for idx, row in enumerate(ws.iter_rows(values_only=True)):
                        if idx >= 40:
                            break
                        vals = [str(v) for v in row if v is not None]
                        if vals:
                            chunks.append(" ".join(vals))
            finally:
                wb.close()
        elif ext in {".txt", ".md"}:
            chunks.append(path.read_text(encoding="utf-8", errors="ignore")[:max_chars])
    except Exception:
        pass
    joined = " ".join(chunks)
    joined = re.sub(r"\s+", " ", joined).strip()
    return joined[:max_chars]


def extract_text(path: Path, max_chars: int = 8000) -> str:
    """Extract normalized filename + readable text from PDF, DOCX, XLSX, TXT, MD."""
    try:
        st = path.stat()
        return _extract_text_cached(str(path), st.st_mtime_ns, st.st_size, max_chars)
    except OSError:
        return unquote(path.stem).replace("_", " ").replace("-", " ")[:max_chars]


def discover_kuliah_subfolders(kuliah_root: Path) -> list[str]:
    """Return sorted existing non-hidden subfolder names inside Kuliah."""
    if not kuliah_root.exists():
        return []
    return sorted(
        d.name for d in kuliah_root.iterdir()
        if d.is_dir() and not d.name.startswith(".") and not d.is_symlink()
    )


def suggest_new_subfolder(
    path: Path,
    text: str,
    existing_folders: list[str],
    vectorizer: TfidfVectorizer | None = None,
) -> str | None:
    """Suggest a concise new subfolder name from filename topic or top TF-IDF n-grams."""
    existing_low = {f.lower() for f in existing_folders}

    raw = unquote(path.stem)
    raw = re.sub(r"^20\d{6,12}_?", "", raw)
    raw = re.sub(r"\b(tk|tp)\d+[-_ ]?(w\d+[-_ ]?s\d+[-_ ]?r\d+)?\b", " ", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\bln\s*0?\d+\b", " ", raw, flags=re.IGNORECASE)
    raw = re.sub(r"[^A-Za-z ]+", " ", raw)
    words = [
        w for w in raw.split()
        if len(w) >= 3 and w.lower() not in _STOP_TOPIC_WORDS
    ]
    if len(words) >= 2:
        cand = " ".join(w.capitalize() for w in words[:3])
        if 4 <= len(cand) <= 40 and cand.lower() not in existing_low:
            return cand

    if vectorizer is not None and len(text.strip()) >= 20:
        try:
            vec = vectorizer.transform([text])
            arr = vec.toarray()[0]
            feats = vectorizer.get_feature_names_out()
            for idx in arr.argsort()[::-1][:10]:
                if arr[idx] <= 0:
                    break
                term = str(feats[idx]).strip()
                parts = [p for p in term.split() if len(p) >= 4 and p.isalpha() and p not in _STOP_TOPIC_WORDS]
                if parts:
                    cand = " ".join(p.capitalize() for p in parts[:3])
                    if 4 <= len(cand) <= 40 and cand.lower() not in existing_low:
                        return cand
        except Exception:
            pass
    return None


class HybridClassifier:
    """Stage 1 rules + Stage 2 Level-1 (Kerjaan/Kuliah) & Level-2 (Kuliah subfolder) TF-IDF."""

    def __init__(self, model_path: Path = MODEL_PATH) -> None:
        self.model_path = model_path
        self._bundle: dict[str, Any] | None = None
        self._load_model()

    def _load_model(self) -> None:
        if self.model_path.exists():
            try:
                self._bundle = joblib.load(self.model_path)
            except Exception:
                self._bundle = None

    def model_info(self) -> dict[str, Any]:
        if not self._bundle:
            return {"trained": False, "model_path": str(self.model_path)}
        return {
            "trained": True,
            "model_path": str(self.model_path),
            "trained_at": self._bundle.get("trained_at"),
            "doc_counts": self._bundle.get("doc_counts", {}),
            "kuliah_subfolder_counts": self._bundle.get("kuliah_subfolder_counts", {}),
            "metrics": self._bundle.get("metrics_l1", self._bundle.get("metrics", {})),
            "metrics_l2": self._bundle.get("metrics_l2", {}),
        }

    def _pick_kuliah_subfolder(
        self,
        path: Path,
        text: str,
        kuliah_root: Path,
        forced_name: str | None = None,
    ) -> tuple[Path, float]:
        existing = discover_kuliah_subfolders(kuliah_root)
        if not existing:
            return kuliah_root, 0.5

        name_low = unquote(path.name).lower()
        if forced_name:
            for sub in existing:
                if sub.lower() == forced_name.lower():
                    return kuliah_root / sub, 1.0

        # Direct keyword affinity to existing subfolders (no new folder creation!)
        if any(k in name_low for k in ("pen test", "penetration", "nmap", "kali", "enumeration", "port scanning", "firewall")):
            for sub in existing:
                if "penetration" in sub.lower():
                    return kuliah_root / sub, 0.95
        if any(k in name_low for k in ("forensik", "forensic", "_df")):
            for sub in existing:
                if "forensic" in sub.lower():
                    return kuliah_root / sub, 0.95
        if any(k in name_low for k in ("ujian", "exam", "final", "uts", "uas")):
            for sub in existing:
                if "ujian" in sub.lower():
                    return kuliah_root / sub, 0.90

        # Level-2 ML subfolder classifier
        l2_pipe: Pipeline | None = self._bundle.get("pipeline_l2") if self._bundle else None
        if l2_pipe is not None and len(text.strip()) >= 20:
            probs = l2_pipe.predict_proba([text])[0]
            classes = list(l2_pipe.classes_)
            best_idx = int(probs.argmax())
            best_sub = str(classes[best_idx])
            conf = float(probs[best_idx])
            if best_sub in existing and conf >= 0.35:
                return kuliah_root / best_sub, round(conf, 4)

        for fallback in ("Netcom & Praktikum",):
            if fallback in existing:
                return kuliah_root / fallback, 0.5
        return kuliah_root / existing[0], 0.4

    def classify_by_rules(
        self, path: Path, settings: Settings, base_home: Path | None = None
    ) -> Decision | None:
        ext = path.suffix.lower()
        name_low = unquote(path.name).lower()
        ym = extract_year_month(path)

        desktop_dir = (base_home / "Desktop" if base_home else Path.home() / "Desktop").resolve()
        try:
            is_desktop = path.parent.resolve() == desktop_dir
        except OSError:
            is_desktop = False

        if is_desktop and ext in SCREENSHOT_EXTS and _SCREENSHOT_NAME_RE.match(path.name):
            dst = settings.resolve_dir("screenshots_dir", base_home) / ym
            return Decision("Screenshots", "RULE", 1.0, dst, "desktop_screenshot")

        if ext in INSTALLER_EXTS:
            return Decision("Installers", "RULE", 1.0, settings.resolve_dir("installers_dir", base_home), "installer_ext")

        if ext == ".flac":
            return Decision("Music", "RULE", 1.0, settings.resolve_dir("music_flac_dir", base_home), "flac_ext")

        if ext in AUDIO_EXTS:
            return Decision("Music", "RULE", 1.0, settings.resolve_dir("music_dir", base_home), "audio_ext")

        rules = settings.rules
        if any(k in name_low for k in rules.get("absensi", [])):
            return Decision("Absensi", "RULE", 1.0, settings.resolve_dir("absensi_dir", base_home), "rule_absensi")

        if any(k in name_low for k in rules.get("kerjaan", [])):
            return Decision("Kerjaan", "RULE", 1.0, settings.resolve_dir("kerjaan_dir", base_home) / ym, "rule_kerjaan")

        if any(k in name_low for k in rules.get("ai_declarations", [])):
            return Decision("Kuliah", "RULE", 1.0, settings.resolve_dir("ai_declarations_dir", base_home), "rule_ai_decl")

        kuliah_root = settings.resolve_dir("kuliah_dir", base_home)
        if any(k in name_low for k in rules.get("kuliah_forensic", [])):
            dst, _ = self._pick_kuliah_subfolder(path, "", kuliah_root, forced_name="Digital Forensic")
            return Decision("Kuliah", "RULE", 1.0, dst, "rule_forensic")

        if any(k in name_low for k in rules.get("kuliah", [])):
            text = extract_text(path) if ext in DOC_EXTS else ""
            dst, _ = self._pick_kuliah_subfolder(path, text, kuliah_root)
            existing = discover_kuliah_subfolders(kuliah_root)
            vec = None
            if self._bundle and self._bundle.get("pipeline_l2"):
                vec = self._bundle["pipeline_l2"].named_steps.get("tfidf")
            rec = suggest_new_subfolder(path, text, existing, vec)
            return Decision(
                "Kuliah", "RULE", 1.0, dst, "rule_kuliah",
                recommended_new_folder=rec,
            )

        if ext in IMAGE_EXTS:
            return Decision("Images", "RULE", 1.0, settings.resolve_dir("images_dir", base_home) / ym, "image_ext")

        if ext in VIDEO_EXTS:
            return Decision("Videos", "RULE", 1.0, settings.resolve_dir("videos_dir", base_home) / ym, "video_ext")

        if ext in ARCHIVE_EXTS:
            return Decision("Archives", "RULE", 1.0, settings.resolve_dir("archives_dir", base_home) / ym, "archive_ext")

        if ext in CODE_EXTS:
            return Decision("Code", "RULE", 1.0, settings.resolve_dir("code_dir", base_home), "code_ext")

        return None

    def classify(
        self, path: Path, settings: Settings, base_home: Path | None = None
    ) -> Decision:
        rule_dec = self.classify_by_rules(path, settings, base_home=base_home)
        if rule_dec is not None:
            return rule_dec

        ext = path.suffix.lower()
        if ext not in DOC_EXTS:
            ym = extract_year_month(path)
            return Decision(
                "Other", "RULE", 1.0,
                settings.resolve_dir("other_dir", base_home) / ym,
                f"other_ext:{ext or 'none'}",
            )

        if not self._bundle:
            return Decision("NeedsReview", "NO_MODEL", 0.0, None, "ml_model_not_trained")

        text = extract_text(path)
        if len(text.strip()) < 20:
            return Decision("NeedsReview", "NO_TEXT", 0.0, None, "empty_or_scanned_pdf")

        pipe_l1: Pipeline = self._bundle.get("pipeline_l1") or self._bundle.get("pipeline")
        probs = pipe_l1.predict_proba([text])[0]
        classes = list(pipe_l1.classes_)
        best_idx = int(probs.argmax())
        label = str(classes[best_idx])
        conf = float(probs[best_idx])

        ym = extract_year_month(path)
        kuliah_root = settings.resolve_dir("kuliah_dir", base_home)
        existing_kuliah = discover_kuliah_subfolders(kuliah_root)
        vec_l1 = pipe_l1.named_steps.get("tfidf")
        rec_new = suggest_new_subfolder(path, text, existing_kuliah, vec_l1) if label == "Kuliah" else None

        if label == "Kerjaan":
            suggested_dst = settings.resolve_dir("kerjaan_dir", base_home) / ym
            l2_conf = conf
        else:
            suggested_dst, l2_conf = self._pick_kuliah_subfolder(path, text, kuliah_root)

        if conf < settings.confidence_threshold:
            return Decision(
                category="NeedsReview",
                method="ML_LOW_CONF",
                confidence=round(conf, 4),
                dest_dir=suggested_dst,
                reason=f"below_threshold:{conf:.2f}<{settings.confidence_threshold:.2f}",
                predicted_label=label,
                recommended_new_folder=rec_new,
            )

        needs_create = False
        if (
            label == "Kuliah"
            and settings.allow_auto_create_subfolders
            and l2_conf < 0.45
            and rec_new is not None
        ):
            suggested_dst = kuliah_root / rec_new
            needs_create = True

        return Decision(
            category=label,
            method="ML",
            confidence=round(conf, 4),
            dest_dir=suggested_dst,
            reason=f"ml_classified:{label}",
            predicted_label=label,
            recommended_new_folder=rec_new,
            needs_create=needs_create,
        )

    def _collect_docs(self, root: Path) -> list[tuple[Path, str]]:
        out: list[tuple[Path, str]] = []
        if not root.exists():
            return out
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if d not in SKIP_DIRS and not d.startswith(".")
            ]
            for fn in filenames:
                if fn.startswith(".") or fn.startswith("~$"):
                    continue
                p = Path(dirpath) / fn
                if p.is_symlink() or p.suffix.lower() not in DOC_EXTS:
                    continue
                txt = extract_text(p)
                if len(txt.strip()) >= 20:
                    out.append((p, txt))
        return out

    def _fit_pipeline(
        self, texts: list[str], labels: list[str], min_df: int = 2, max_features: int = 8000
    ) -> tuple[Pipeline, dict[str, Any]]:
        pipe = Pipeline([
            (
                "tfidf",
                TfidfVectorizer(
                    ngram_range=(1, 2),
                    min_df=min_df,
                    max_features=max_features,
                    sublinear_tf=True,
                ),
            ),
            (
                "clf",
                LogisticRegression(
                    max_iter=1000,
                    class_weight="balanced",
                ),
            ),
        ])
        counts: dict[str, int] = {}
        for lb in labels:
            counts[lb] = counts.get(lb, 0) + 1
        min_count = min(counts.values())
        n_splits = min(5, min_count)
        metrics: dict[str, Any] = {"cv_splits": n_splits}
        if n_splits >= 2:
            cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
            acc = cross_val_score(pipe, texts, labels, cv=cv, scoring="accuracy")
            f1 = cross_val_score(pipe, texts, labels, cv=cv, scoring="f1_macro")
            metrics["cv_accuracy"] = round(float(acc.mean()), 4)
            metrics["cv_f1_macro"] = round(float(f1.mean()), 4)
        pipe.fit(texts, labels)
        metrics["vocab_size"] = len(pipe.named_steps["tfidf"].vocabulary_)
        return pipe, metrics

    def train(self, settings: Settings, base_home: Path | None = None) -> dict[str, Any]:
        kerjaan_root = settings.resolve_dir("kerjaan_dir", base_home)
        kuliah_root = settings.resolve_dir("kuliah_dir", base_home)

        k_docs = self._collect_docs(kerjaan_root)
        u_docs = self._collect_docs(kuliah_root)

        if len(k_docs) < 2 or len(u_docs) < 2:
            raise ValueError(
                f"Need at least 2 readable docs per class (got Kerjaan={len(k_docs)}, Kuliah={len(u_docs)})"
            )

        l1_texts = [t for _, t in k_docs] + [t for _, t in u_docs]
        l1_labels = ["Kerjaan"] * len(k_docs) + ["Kuliah"] * len(u_docs)
        pipe_l1, metrics_l1 = self._fit_pipeline(l1_texts, l1_labels, min_df=2, max_features=8000)

        # Level-2 Kuliah subfolder model (auto-discovers existing subfolders)
        subfolders = discover_kuliah_subfolders(kuliah_root)
        l2_texts: list[str] = []
        l2_labels: list[str] = []
        sub_counts: dict[str, int] = {}
        for sub in subfolders:
            docs = self._collect_docs(kuliah_root / sub)
            if len(docs) >= 2:
                sub_counts[sub] = len(docs)
                for _, t in docs:
                    l2_texts.append(t)
                    l2_labels.append(sub)

        pipe_l2 = None
        metrics_l2: dict[str, Any] = {}
        if len(sub_counts) >= 2:
            pipe_l2, metrics_l2 = self._fit_pipeline(l2_texts, l2_labels, min_df=1, max_features=6000)

        bundle = {
            "pipeline_l1": pipe_l1,
            "pipeline_l2": pipe_l2,
            "metrics_l1": metrics_l1,
            "metrics_l2": metrics_l2,
            "trained_at": datetime.now().isoformat(timespec="seconds"),
            "doc_counts": {"Kerjaan": len(k_docs), "Kuliah": len(u_docs)},
            "kuliah_subfolder_counts": sub_counts,
        }
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, self.model_path)
        self._bundle = bundle
        return {
            "trained": True,
            "doc_counts": bundle["doc_counts"],
            "kuliah_subfolder_counts": sub_counts,
            "metrics": metrics_l1,
            "metrics_l2": metrics_l2,
            "trained_at": bundle["trained_at"],
            "model_path": str(self.model_path),
        }
