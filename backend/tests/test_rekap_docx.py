"""Pembuat rekap Word (app/rekap_docx.py): perapian teks narasi hasil salin-tempel dan struktur
berkas .docx yang dihasilkan. Murni (tanpa basis data): ``pytest tests/test_rekap_docx.py``."""
import io
import zipfile
from datetime import date

import pytest
from docx import Document
from docx.oxml.ns import qn

from app import rekap_docx as rd


def ringkas(teks, bagian=""):
    return [(b.jenis, b.teks) for b in rd.susun_blok(teks, bagian)]


# --------------------------------------------------------------------- perapian teks

def test_baris_terpotong_paksa_disambung():
    terpotong = (
        "Sistem ini dirancang sebagai solusi terhadap pengelolaan arsip yang masih dilakukan\n"
        "secara konvensional, seperti penyimpanan dokumen dalam bentuk fisik, kesulitan\n"
        "menemukan kembali dokumen, serta risiko kerusakan atau kehilangan arsip.\n"
        "\n"
        "Paragraf kedua berdiri sendiri."
    )
    hasil = ringkas(terpotong)
    assert len(hasil) == 2 and hasil[0][0] == "p", hasil
    assert all("\n" not in t for _, t in hasil)


def test_nomor_manual_menjadi_butir_num():
    hasil = ringkas("Tujuan:\n1. Meningkatkan efektivitas\n2.Mempermudah pencarian\n3) Mengurangi risiko")
    assert [j for j, _ in hasil] == ["p", "num", "num", "num"], hasil
    assert hasil[1][1] == "Meningkatkan efektivitas"


def test_butir_bernomor_yang_terpotong_disambung():
    hasil = rd.susun_blok("1. Butir pertama yang panjang dan terpotong\npaksa di sini.\n2. Butir kedua.")
    assert hasil[0].teks == "Butir pertama yang panjang dan terpotong paksa di sini."
    assert hasil[1].nomor == 2


def test_bullet_beragam_menjadi_bul():
    hasil = ringkas("•\tDatabase angkatan kerja\n•\tProfil skill\n- Dashboard")
    assert [j for j, _ in hasil] == ["bul"] * 3, hasil


def test_baris_pendek_tanpa_titik_yang_disusul_isi_jadi_subjudul():
    hasil = ringkas("Gambaran Umum Sistem\n\nSistem ini dibangun untuk mendukung pengelolaan arsip digital.")
    assert hasil[0] == ("sub", "Gambaran Umum Sistem"), hasil


def test_isi_satu_baris_pendek_tetap_paragraf():
    assert ringkas("Efesiensi Waktu") == [("p", "Efesiensi Waktu")]


def test_pengulangan_judul_bagian_dibuang():
    assert ringkas("TUJUAN INOVASI\nMeningkatkan layanan.", "Tujuan") == [("p", "Meningkatkan layanan.")]
    assert ringkas("Hasil Inovasi:\nTersedia 1 aplikasi.", "Dampak/Hasil") == [("p", "Tersedia 1 aplikasi.")]


def test_kata_bertanda_hubung_terpotong_disambung_tanpa_spasi():
    assert ringkas("Penerapan Si-\nVERA memangkas waktu verifikasi.") == [
        ("p", "Penerapan Si-VERA memangkas waktu verifikasi.")]


def test_label_huruf_pendek_jadi_subjudul_dan_daftar_dimulai_ulang():
    hasil = ringkas("a. Jangka Pendek :\n1. Satu\n2. Dua\nb. Jangka Menengah :\n1. Tiga")
    assert [j for j, _ in hasil] == ["sub", "num", "num", "sub", "num"], hasil


def test_alur_berpanah_menjadi_blok_alur():
    hasil = ringkas("Dokumen diterima\n↓\nDigitalisasi dokumen\n↓\nPenyimpanan")
    assert all(j == "alur" for j, _ in hasil) and len(hasil) == 5, hasil


def test_butir_berhuruf_panjang_jadi_daftar_huruf():
    hasil = ringkas("a. Meningkatkan efektivitas dan efisiensi proses monitoring tindak lanjut\n"
                    "usulan masyarakat.\nb. Kedua.")
    assert [j for j, _ in hasil] == ["abj", "abj"], hasil


def test_dua_baris_utuh_bertitik_tidak_digabung():
    hasil = ringkas("Paragraf satu panjang sekali yang berdiri sendiri dan diakhiri titik di ujung baris.\n"
                    "Paragraf dua juga panjang dan berdiri sendiri pada baris yang berbeda dari sumber.")
    assert len(hasil) == 2, hasil


def test_teks_kosong_dan_none():
    assert rd.susun_blok("  \n\n ") == []
    assert rd.susun_blok(None) == []


# --------------------------------------------------------------------- struktur .docx

@pytest.fixture(scope="module")
def contoh():
    return [
        rd.ItemRekap(
            nama="SIRINDU – Sistem Informasi Reminder", opd="DISPUSIP", status="diajukan",
            status_label="Menunggu verifikasi",
            rancang_bangun="Sistem ini dibangun untuk mengelola data.\n\nFitur utama:\n• Reminder\n• Dashboard",
            tujuan="1. Meningkatkan layanan\n2. Mempercepat proses",
            manfaat="Mempermudah akses dokumen",
            hasil="",
        ),
        rd.ItemRekap(
            nama="SIPEKA", opd="PKM_KORBAFO", status="draft", status_label="Draft",
            rancang_bangun="Rancang bangun SIPEKA.",
            tujuan="1. Tujuan satu\n2. Tujuan dua",
            manfaat="Manfaat.", hasil="Hasil.",
        ),
    ]


@pytest.fixture(scope="module")
def dok(contoh):
    data = rd.buat_rekap_docx(contoh, tanggal=date(2026, 10, 22), tahapan="Uji Coba")
    assert zipfile.ZipFile(io.BytesIO(data)).testzip() is None      # hasil berupa zip .docx yang utuh
    return Document(io.BytesIO(data))


def test_halaman_dan_margin(dok):
    sec = dok.sections[0]
    assert (sec.page_width.twips, sec.page_height.twips) == (11906, 16838)          # A4
    assert (sec.top_margin.twips, sec.right_margin.twips, sec.bottom_margin.twips,
            sec.left_margin.twips) == (1440, 1440, 1300, 1440)


def test_judul_subjudul_tanggal_header_footer(dok):
    teks_dok = [p.text for p in dok.paragraphs]
    assert teks_dok[0] == "REKAPITULASI RANCANG BANGUN, TUJUAN, MANFAAT, DAN HASIL INOVASI DAERAH"
    assert teks_dok[1] == "Kabupaten Rote Ndao – Inovasi Uji Coba"
    assert teks_dok[2] == "Diunduh 22 Oktober 2026 · 2 inovasi"
    sec = dok.sections[0]
    assert "Kabupaten Rote Ndao" in sec.header.paragraphs[0].text
    pie_xml = sec.footer._element.xml
    assert "PAGE" in pie_xml and "NUMPAGES" in pie_xml


def test_tabel_daftar(dok):
    tabel = dok.tables[0]
    assert len(tabel.rows) == 3 and len(tabel.columns) == 4
    assert tabel.rows[0]._tr.xpath("./w:trPr/w:tblHeader") != []         # judul berulang tiap halaman
    assert tabel.rows[1]._tr.xpath("./w:trPr/w:cantSplit") != []         # baris tak terbelah antarhalaman
    assert [int(g.get(qn("w:w"))) for g in tabel._tbl.tblGrid.findall(qn("w:gridCol"))] == [600, 3800, 2700, 1926]
    assert [c.text for c in tabel.rows[1].cells] == [
        "1", "SIRINDU – Sistem Informasi Reminder", "DISPUSIP", "Menunggu verifikasi"]
    assert tabel.rows[2]._tr.xpath(".//w:shd[@w:fill='F5F7FA']") != []   # warna selang-seling


def test_heading_per_inovasi(dok, contoh):
    h1 = [p for p in dok.paragraphs if p.style.name == "Heading 1"]
    h2 = [p for p in dok.paragraphs if p.style.name == "Heading 2"]
    assert [p.text for p in h1] == ["1. SIRINDU – Sistem Informasi Reminder", "2. SIPEKA"]
    assert h1[0].paragraph_format.page_break_before is True
    assert not h1[1].paragraph_format.page_break_before
    assert len(h2) == 1 + 4 * len(contoh)                                 # +1 untuk "Daftar Inovasi"
    assert [p.text for p in h2[1:5]] == ["Rancang Bangun", "Tujuan", "Manfaat", "Dampak/Hasil"]


def test_gaya_font_dan_jarak(dok):
    gaya_xml = dok.styles.element.xml
    assert "asciiTheme" not in gaya_xml and "majorHAnsi" not in gaya_xml   # Arial, bukan tema Calibri
    assert 'w:after="200"' not in gaya_xml.split("</w:docDefaults>")[0]


def test_bagian_kosong_diisi_tanda_strip(dok):
    bagian_hasil = []
    ambil = False
    for p in dok.paragraphs:
        if p.style.name == "Heading 2" and p.text == "Dampak/Hasil":
            ambil = True
            continue
        if ambil:
            bagian_hasil.append(p.text)
            break
    assert bagian_hasil == ["-"], bagian_hasil


def test_butir_daftar_memakai_numpr_asli(dok):
    daftar = [p for p in dok.paragraphs if p.style.name == "List Paragraph"]
    assert daftar and all(p._p.xpath("./w:pPr/w:numPr") for p in daftar)
    assert not any(p.text[:2] in ("1.", "2.", "• ") for p in daftar), [p.text for p in daftar]


def test_numbering_sah_menurut_skema_ooxml(dok):
    daftar = [p for p in dok.paragraphs if p.style.name == "List Paragraph"]
    numbering = dok.part.numbering_part.element
    anak = [c.tag for c in numbering]
    terakhir_abstrak = max(i for i, t in enumerate(anak) if t == qn("w:abstractNum"))
    pertama_num = min(i for i, t in enumerate(anak) if t == qn("w:num"))
    assert terakhir_abstrak < pertama_num                                  # semua abstractNum mendahului num

    id_daftar_nomor = [p._p.xpath("./w:pPr/w:numPr/w:numId/@w:val")[0] for p in daftar
                       if p.text.startswith(("Meningkatkan", "Mempercepat", "Tujuan satu", "Tujuan dua"))]
    assert len(set(id_daftar_nomor)) == 2, id_daftar_nomor                 # tiap daftar mulai dari 1
    id_valid = {n.get(qn("w:numId")) for n in numbering.findall(qn("w:num"))}
    assert all(p._p.xpath("./w:pPr/w:numPr/w:numId/@w:val")[0] in id_valid for p in daftar)
