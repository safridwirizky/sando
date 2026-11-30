"""Aturan skor, bukti, verifikasi, dan kelayakan inovasi (app/penilaian.py).

Murni -- objek tiruan ``SimpleNamespace`` menggantikan model basis data:
``pytest tests/test_penilaian.py``. Rumus indeks itu sendiri diuji di ``test_skor.py``.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from app import iga
from app import konstanta as k
from app import penilaian as p

KATA_300 = " ".join(["kata"] * 300)


def nilai(indikator_id, pilihan=0, *, berkas=(), tautan="", verifikasi=k.MENUNGGU,
          snap_berkas=None, snap_tautan="", snap_pilihan=0):
    return NS(indikator_id=indikator_id, pilihan=pilihan, daftar_berkas=[NS(id=i) for i in berkas],
              tautan=tautan, verifikasi=verifikasi, verifikasi_bukti_berkas=snap_berkas,
              verifikasi_bukti_tautan=snap_tautan, verifikasi_bukti_pilihan=snap_pilihan)


def disetujui(indikator_id, pilihan, *, berkas=(), tautan="", keputusan=k.DITERIMA):
    """Baris yang sudah diputuskan verifikator, dengan potret bukti yang persis sama."""
    return nilai(indikator_id, pilihan, berkas=berkas, tautan=tautan, verifikasi=keputusan,
                 snap_berkas=sorted(berkas), snap_tautan=tautan, snap_pilihan=pilihan)


def indikator(id, bobot, wajib=False):
    return NS(id=id, bobot=Decimal(bobot), wajib=wajib)


def inovasi(daftar=(), *, mulai=date(2025, 6, 1), kembang=None, rancang_bangun=KATA_300, urusan="",
            tahapan=k.PENERAPAN):
    return NS(nilai=list(daftar), mulai_penerapan=mulai, pengembangan_terbaru=kembang,
              rancang_bangun=rancang_bangun, urusan=urusan, tahapan=tahapan)


# --------------------------------------------------------------------- bukti dan skor baris

def test_ada_bukti_berkas_atau_tautan():
    assert p.ada_bukti(nilai(1, 3)) is False
    assert p.ada_bukti(nilai(1, 3, berkas=[10])) is True
    assert p.ada_bukti(nilai(1, 3, tautan="https://contoh.go.id/bukti")) is True


def test_klaim_tanpa_bukti_bernilai_nol():
    assert p.skor_nilai(nilai(1, 3), Decimal("5")) == 0
    assert p.skor_nilai(nilai(1, 3, berkas=[1]), Decimal("5")) == 15
    assert p.skor_nilai(nilai(1, 2, tautan="https://x.id"), Decimal("2.5")) == Decimal("5.0")


@pytest.mark.parametrize("pilihan,harapan", [(0, 0), (None, 0), (1, 4), (3, 12), (9, 12), (-2, 0)])
def test_pilihan_dibatasi_0_sampai_3(pilihan, harapan):
    assert p.skor_nilai(nilai(1, pilihan, berkas=[1]), Decimal("4")) == harapan


# --------------------------------------------------------------------- keputusan verifikator

@pytest.mark.parametrize("keputusan", [k.DITERIMA, k.DITOLAK])
def test_keputusan_berlaku_selama_bukti_tetap(keputusan):
    assert p.verifikasi_efektif(disetujui(1, 2, berkas=[3, 1], tautan="https://x.id", keputusan=keputusan)) == keputusan


def test_menunggu_tetap_menunggu():
    assert p.verifikasi_efektif(nilai(1, 2, berkas=[1])) == k.MENUNGGU


def test_urutan_berkas_tidak_berpengaruh():
    n = disetujui(1, 2, berkas=[1, 3])
    n.daftar_berkas.reverse()
    assert p.verifikasi_efektif(n) == k.DITERIMA


@pytest.mark.parametrize("ubah", ["tambah_berkas", "hapus_berkas", "ganti_berkas", "ubah_tautan", "ubah_pilihan"])
def test_perubahan_bukti_mengembalikan_ke_menunggu(ubah):
    n = disetujui(1, 2, berkas=[1, 2], tautan="https://x.id")
    assert p.verifikasi_efektif(n) == k.DITERIMA                      # kontrol
    if ubah == "tambah_berkas":
        n.daftar_berkas.append(NS(id=3))
    elif ubah == "hapus_berkas":
        n.daftar_berkas.pop()
    elif ubah == "ganti_berkas":
        n.daftar_berkas[-1] = NS(id=99)                               # jumlah sama, isi berbeda
    elif ubah == "ubah_tautan":
        n.tautan = "https://x.id/lain"
    else:
        n.pilihan = 3
    assert p.verifikasi_efektif(n) == k.MENUNGGU


def test_potret_kosong_cocok_dengan_baris_tanpa_berkas():
    n = nilai(1, 1, tautan="https://x.id", verifikasi=k.DITERIMA, snap_berkas=None,
              snap_tautan="https://x.id", snap_pilihan=1)
    assert p.verifikasi_efektif(n) == k.DITERIMA


# --------------------------------------------------------------------- skor satu inovasi

INDIKATOR = [indikator(1, "3", wajib=True), indikator(2, "2"), indikator(3, "5")]


def contoh_inovasi(**kw):
    return inovasi([
        disetujui(1, 3, berkas=[1]),                               # 3 x 3 = 9, diterima
        nilai(2, 2, tautan="https://x.id"),                        # 2 x 2 = 4, menunggu
        nilai(3, 3),                                               # tanpa bukti: 0
        disetujui(99, 3, berkas=[2]),                              # indikator di luar daftar: diabaikan
    ], **kw)


def test_skor_klaim_dan_terverifikasi():
    i = contoh_inovasi()
    assert p.skor_inovasi(i, INDIKATOR, hanya_terverifikasi=False) == 13
    assert p.skor_inovasi(i, INDIKATOR, hanya_terverifikasi=True) == 9


def test_skor_terverifikasi_hilang_bila_bukti_berubah_tetapi_klaim_tetap():
    i = contoh_inovasi()
    i.nilai[0].tautan = "https://x.id/baru"                           # bukti berubah sesudah diperiksa
    assert p.skor_inovasi(i, INDIKATOR, hanya_terverifikasi=True) == 0
    assert p.skor_inovasi(i, INDIKATOR, hanya_terverifikasi=False) == 13


def test_baris_ditolak_tidak_menyumbang_skor_terverifikasi():
    i = inovasi([disetujui(1, 3, berkas=[1], keputusan=k.DITOLAK)])
    assert p.skor_inovasi(i, INDIKATOR, hanya_terverifikasi=True) == 0
    assert p.skor_inovasi(i, INDIKATOR, hanya_terverifikasi=False) == 9


def test_inovasi_kosong_bernilai_nol():
    assert p.skor_inovasi(inovasi(), INDIKATOR, hanya_terverifikasi=False) == 0
    assert p.skor_inovasi(contoh_inovasi(), [], hanya_terverifikasi=False) == 0


def test_indikator_mandatori_yang_kosong():
    wajib = [indikator(1, "3", wajib=True), indikator(2, "2", wajib=True), indikator(3, "5")]
    i = inovasi([nilai(1, 2), nilai(2, 0)])
    assert [x.id for x in p.wajib_belum_terisi(i, wajib)] == [2]       # 1 terisi; 2 berpilihan nol; 3 tak wajib
    assert [x.id for x in p.wajib_belum_terisi(inovasi(), wajib)] == [1, 2]
    assert p.wajib_belum_terisi(inovasi([nilai(1, 1), nilai(2, 3)]), wajib) == []


# --------------------------------------------------------------------- kelayakan

def test_inovasi_wajar_tanpa_masalah():
    assert p.masalah_kelayakan(inovasi()) == []


def test_waktu_penerapan_awal_wajib():
    assert p.masalah_kelayakan(inovasi(mulai=None)) == ["Waktu penerapan awal belum diisi."]


@pytest.mark.parametrize("mulai,kembang,fragmen", [
    (date(2027, 1, 1), None, "setelah 31 Desember 2026"),
    (date(2024, 12, 31), None, "sebelum 2025"),
    (date(2025, 3, 1), date(2027, 1, 1), "di luar rentang"),
    (date(2025, 3, 1), date(2024, 12, 31), "di luar rentang"),
])
def test_masalah_rentang_waktu(mulai, kembang, fragmen):
    pesan = p.masalah_kelayakan(inovasi(mulai=mulai, kembang=kembang))
    assert len(pesan) == 1 and fragmen in pesan[0]


@pytest.mark.parametrize("mulai,kembang", [
    (date(2025, 1, 1), None),                      # batas awal termasuk
    (date(2026, 12, 31), None),                    # batas akhir termasuk
    (date(2024, 6, 1), date(2025, 3, 1)),          # lama, tetapi dikembangkan pada rentang
    (date(2025, 6, 1), date(2026, 12, 31)),
])
def test_rentang_waktu_yang_sah(mulai, kembang):
    assert p.masalah_kelayakan(inovasi(mulai=mulai, kembang=kembang)) == []


@pytest.mark.parametrize("jumlah,lolos", [(299, False), (300, True), (301, True), (0, False)])
def test_rancang_bangun_minimal_300_kata(jumlah, lolos):
    pesan = p.masalah_kelayakan(inovasi(rancang_bangun=" ".join(["kata"] * jumlah)))
    assert (pesan == []) is lolos
    if not lolos:
        assert pesan == [f"Rancang bangun baru {jumlah} kata, minimal 300."]


def test_kata_dihitung_dari_pemisah_spasi_apa_pun_dan_none_dianggap_kosong():
    assert p.masalah_kelayakan(inovasi(rancang_bangun=("kata\n\t " * 300))) == []
    assert p.masalah_kelayakan(inovasi(rancang_bangun=None)) == ["Rancang bangun baru 0 kata, minimal 300."]


def test_beberapa_masalah_dikumpulkan():
    assert len(p.masalah_kelayakan(inovasi(mulai=None, rancang_bangun="singkat"))) == 2


# --------------------------------------------------------------------- hasil gabungan

def test_nilai_inovasi_layak():
    h = p.nilai_inovasi(contoh_inovasi(), INDIKATOR)
    assert (h.skor_klaim, h.skor_terverifikasi) == (13, 9)
    assert (h.persen_klaim, h.persen_terverifikasi) == (12, 8)         # 13/111 = 11,7%; 9/111 = 8,1%
    assert h.klasifikasi_kematangan == "danger"
    assert h.wajib_belum_terisi == [] and h.masalah_kelayakan == [] and h.layak is True


def test_tidak_layak_bila_ada_masalah_atau_wajib_kosong():
    pendek = p.nilai_inovasi(contoh_inovasi(rancang_bangun="singkat"), INDIKATOR)
    assert pendek.layak is False and len(pendek.masalah_kelayakan) == 1
    wajib = p.nilai_inovasi(inovasi([nilai(2, 2, tautan="https://x.id")]), INDIKATOR)
    assert wajib.layak is False and [x.id for x in wajib.wajib_belum_terisi] == [1]


def test_klasifikasi_mengikuti_skor_klaim_bukan_terverifikasi():
    banyak = [indikator(n, "37") for n in range(1, 4)]                  # 3 x (37 x 3) = 333 > 111 -> hijau
    i = inovasi([nilai(n, 3, berkas=[n]) for n in range(1, 4)])
    h = p.nilai_inovasi(i, banyak)
    assert h.skor_klaim == 333 and h.skor_terverifikasi == 0
    assert h.klasifikasi_kematangan == "hijau"


@pytest.mark.parametrize("skor,harapan", [("0", 0), ("1", 1), ("55.5", 50), ("111", 100), ("222", 200)])
def test_persen_dari_skor_maksimum_111(skor, harapan):
    assert p.persen(Decimal(skor)) == harapan and isinstance(p.persen(Decimal(skor)), int)


def test_hasil_nilai_tak_bisa_diubah():
    h = p.nilai_inovasi(inovasi(), INDIKATOR)
    with pytest.raises(AttributeError):
        h.layak = True                                                  # dataclass beku


# --------------------------------------------------------------------- urusan dan proyeksi

def test_urusan_wajib_pelayanan_dasar_dicocokkan_tanpa_peduli_huruf_dan_spasi():
    daftar = [inovasi(urusan="  kesehatan "), inovasi(urusan="PENDIDIKAN"), inovasi(urusan="Pariwisata"),
              inovasi(urusan=""), inovasi(urusan=None)]
    assert p.urusan_yandas_terisi(daftar) == ["Pendidikan", "Kesehatan"]          # urutan resmi, bukan urutan masuk
    assert p.urusan_yandas_terisi([]) == []


def hasil(klaim, terverifikasi=0, layak=True):
    return p.HasilNilai(skor_klaim=Decimal(klaim), skor_terverifikasi=Decimal(terverifikasi),
                        persen_klaim=0, persen_terverifikasi=0, klasifikasi_kematangan="danger",
                        wajib_belum_terisi=[], masalah_kelayakan=[], layak=layak)


def test_proyeksi_penuh_untuk_admin_dan_verifikator():
    pasangan = [(inovasi(urusan="Pendidikan"), hasil(50)), (inovasi(urusan="Kesehatan"), hasil(40))]
    r = p.proyeksi(pasangan, terverifikasi=False, bisa_verifikasi=True, skor_spd=Decimal("30"))
    assert r["mode"] == "daerah" and r["jumlah_inovasi"] == 2 and r["pembagi"] == iga.PEMBAGI_MINIMAL
    assert r["skor_spd"] == 30 and r["skor_spd_maks"] == iga.MAKS_SPD
    assert r["rata_kematangan"] == Decimal("6.43")                      # (50 + 40) / 14
    assert r["skor_jumlah_inovasi"] == 0                                # baru 2 dari 6 urusan wajib
    assert r["yandas_terisi"] == ["Pendidikan", "Kesehatan"]
    assert r["yandas_kosong"] == [u for u in iga.URUSAN_YANDAS if u not in ("Pendidikan", "Kesehatan")]
    assert len(r["yandas_terisi"]) + len(r["yandas_kosong"]) == len(iga.URUSAN_YANDAS)


def test_proyeksi_tanpa_skor_spd_dianggap_nol():
    r = p.proyeksi([(inovasi(), hasil(14))], terverifikasi=False, bisa_verifikasi=True, skor_spd=None)
    assert r["skor_spd"] == 0 and r["rata_kematangan"] == 1


def test_semua_urusan_wajib_terisi_membuka_skor_jumlah_inovasi():
    pasangan = [(inovasi(urusan=u), hasil(10)) for u in iga.URUSAN_YANDAS]
    r = p.proyeksi(pasangan, terverifikasi=False, bisa_verifikasi=True, skor_spd=None)
    assert r["yandas_kosong"] == [] and r["skor_jumlah_inovasi"] == Decimal("6") * iga.BOBOT_JUMLAH_INOVASI


def test_proyeksi_terverifikasi_hanya_menghitung_inovasi_layak_dan_skor_terverifikasi():
    pasangan = [(inovasi(urusan="Pendidikan"), hasil(50, 42, layak=True)),
                (inovasi(urusan="Kesehatan"), hasil(60, 56, layak=False))]
    r = p.proyeksi(pasangan, terverifikasi=True, bisa_verifikasi=True, skor_spd=Decimal("0"))
    assert r["jumlah_inovasi"] == 1 and r["yandas_terisi"] == ["Pendidikan"]
    assert r["rata_kematangan"] == Decimal("3.00")                      # 42 / 14
    klaim = p.proyeksi(pasangan, terverifikasi=False, bisa_verifikasi=True, skor_spd=Decimal("0"))
    assert klaim["jumlah_inovasi"] == 2


def test_proyeksi_operator_opd_memakai_rumus_perangkat_daerah():
    pasangan = [(inovasi(tahapan=k.PENERAPAN, urusan="Pendidikan"), hasil(30)),
                (inovasi(tahapan=k.UJI_COBA), hasil(90)),               # bukan tahap Penerapan: tidak dihitung
                (inovasi(tahapan=k.PENERAPAN), hasil(60))]
    r = p.proyeksi(pasangan, terverifikasi=False, bisa_verifikasi=False, skor_spd=Decimal("63"))
    assert r["mode"] == "perangkat_daerah" and r["jumlah_inovasi"] == 2
    assert r["pembagi"] == iga.PEMBAGI_MINIMAL_PD and r["rata_kematangan"] == Decimal("30.00")   # 90 / 3
    assert r["skor_spd"] is None and r["skor_spd_maks"] is None         # SPD tidak berlaku untuk OPD
    assert r["yandas_terisi"] == [] and r["yandas_kosong"] == []


def test_rata_satu_desimal():
    assert p.rata_satu_desimal(Decimal("10"), 3) == Decimal("3.3")
    assert p.rata_satu_desimal(Decimal("5"), 0) == Decimal("5.0")       # tanpa data: tidak membagi nol
    assert p.rata_satu_desimal(Decimal("0"), 0) == 0
