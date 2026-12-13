"""Tests for 2-level hierarchical HybridClassifier, dynamic Kuliah subfolders, and recommender."""

from __future__ import annotations

from pathlib import Path

from petitsort.classifier import HybridClassifier, discover_kuliah_subfolders, extract_year_month
from petitsort.config import Settings


def test_extract_year_month_and_discover_subfolders(tmp_path: Path) -> None:
    p1 = tmp_path / "Screenshot 2026-11-15 at 10.56.53.png"
    p1.write_bytes(b"png")
    assert extract_year_month(p1) == "2026-11"

    kuliah = tmp_path / "Kuliah"
    (kuliah / "Digital Forensic").mkdir(parents=True)
    (kuliah / "Network Penetration Testing").mkdir(parents=True)
    (kuliah / ".hidden").mkdir()
    assert discover_kuliah_subfolders(kuliah) == ["Digital Forensic", "Network Penetration Testing"]


def test_hierarchical_l1_l2_and_no_auto_create(tmp_path: Path) -> None:
    k_dir = tmp_path / "Documents" / "Kerjaan" / "2026-10"
    u_net = tmp_path / "Documents" / "Kuliah" / "Netcom & Praktikum"
    u_pen = tmp_path / "Documents" / "Kuliah" / "Network Penetration Testing"
    dl = tmp_path / "Downloads"
    for d in (k_dir, u_net, u_pen, dl):
        d.mkdir(parents=True)

    for i in range(5):
        (k_dir / f"project_{i}.txt").write_text(
            f"Quarterly client invoice contract proposal project report meeting budget {i}",
            encoding="utf-8",
        )
        (u_net / f"net_{i}.txt").write_text(
            f"Routing OSPF VLAN switch packet tracer praktikum jaringan komputer semester {i}",
            encoding="utf-8",
        )
        (u_pen / f"pentest_{i}.txt").write_text(
            f"Penetration testing Kali Linux Nmap port scanning vulnerability enumeration exploit {i}",
            encoding="utf-8",
        )

    settings = Settings(confidence_threshold=0.55, allow_auto_create_subfolders=False)
    clf = HybridClassifier(tmp_path / "model.joblib")
    info = clf.train(settings, base_home=tmp_path)
    assert info["trained"] is True
    assert set(info["kuliah_subfolder_counts"]) == {"Netcom & Praktikum", "Network Penetration Testing"}

    # Random filename with penetration-testing content routes to existing Network Penetration Testing
    pentest_doc = dl / "random_8812.txt"
    pentest_doc.write_text(
        "Kali Linux Nmap vulnerability port scanning enumeration penetration testing report",
        encoding="utf-8",
    )
    dec = clf.classify(pentest_doc, settings, base_home=tmp_path)
    assert dec.category == "Kuliah"
    assert dec.dest_dir == u_pen.resolve()
    assert dec.needs_create is False

    # Screenshot on Desktop routes to ~/Pictures/Screenshots/YYYY-MM
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    shot = desktop / "Screenshot 2026-12-09 at 23.18.24.png"
    shot.write_bytes(b"png")
    dec_shot = clf.classify(shot, settings, base_home=tmp_path)
    assert dec_shot.category == "Screenshots"
    assert dec_shot.dest_dir == (tmp_path / "Pictures" / "Screenshots" / "2026-12").resolve()

    # Universal sorting: non-document files route by rule/extension rather than Ignored
    img = dl / "photo_2026-12-01.jpg"
    vid = dl / "clip_2026-12-01.mp4"
    vid_rule = dl / "Invoice_Demo_2026-12.mp4"
    arc = dl / "bundle_2026-12-01.zip"
    code = dl / "tool.py"
    other = dl / "firmware_2026-12.bin"
    for p in (img, vid, vid_rule, arc, code, other):
        p.write_bytes(b"x")

    assert clf.classify(img, settings, base_home=tmp_path).dest_dir == (tmp_path / "Pictures" / "Images" / "2026-12").resolve()
    assert clf.classify(vid, settings, base_home=tmp_path).dest_dir == (tmp_path / "Movies" / "2026-12").resolve()
    assert clf.classify(vid_rule, settings, base_home=tmp_path).dest_dir == (tmp_path / "Documents" / "Kerjaan" / "2026-12").resolve()
    assert clf.classify(arc, settings, base_home=tmp_path).dest_dir == (tmp_path / "Documents" / "Archives" / "2026-12").resolve()
    assert clf.classify(code, settings, base_home=tmp_path).dest_dir == (tmp_path / "Documents" / "Code").resolve()
    assert clf.classify(other, settings, base_home=tmp_path).dest_dir == (tmp_path / "Documents" / "Other" / "2026-12").resolve()
