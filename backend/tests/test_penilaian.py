"""Aturan skor, bukti, verifikasi, kelayakan, dan proyeksi indeks (IID dan IIPD) di app/penilaian.py.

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
            tahapan=k.PENERAPAN, status=k.DRAFT):
    return NS(nilai=list(daftar), mulai_penerapan=mulai, pengembangan_terbaru=kembang,
              rancang_bangun=rancang_bangun, urusan=urusan, tahapan=tahapan, status=status)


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


@pytest.mark.parametrize("pilihan,harapan", [(0, 0), (None, 0), (1, 1), (4, 4), (9, 4), (-2, 0)])
def test_pilihan_spd_perangkat_daerah_dibatasi_0_sampai_4(pilihan, harapan):
    assert p.skor_nilai(nilai(1, pilihan, tautan="https://x.id"), Decimal("1"), iga.MAKS_PILIHAN_SPD_PD) == harapan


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


# --------------------------------------------------------------------- kelayakan (IID dan IIPD)

def test_inovasi_wajar_tanpa_masalah():
    assert p.masalah_kelayakan(inovasi()) == []


@pytest.mark.parametrize("mulai,kembang", [
    (None, None), (date(1999, 1, 1), None), (date(2035, 1, 1), None), (date(2025, 3, 1), date(2010, 1, 1))])
def test_kelayakan_tidak_lagi_memeriksa_umur_inovasi(mulai, kembang):
    """Syarat umur (jendela penerapan) hanya berlaku untuk IID; kelayakan bersama IID dan IIPD tak menyentuhnya."""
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


# --------------------------------------------------------------------- syarat umur (khusus IID)

def test_waktu_penerapan_awal_wajib_untuk_iid():
    assert p.masalah_umur(inovasi(mulai=None), 2027) == ["Waktu penerapan awal belum diisi."]


@pytest.mark.parametrize("tahun,mulai,kembang,fragmen", [
    (2027, date(2027, 1, 1), None, "setelah 31 Desember 2026"),
    (2027, date(2024, 12, 31), None, "sebelum 2025"),
    (2027, date(2025, 3, 1), date(2027, 1, 1), "di luar rentang"),
    (2027, date(2025, 3, 1), date(2024, 12, 31), "di luar rentang"),
    (2026, date(2026, 1, 1), None, "setelah 31 Desember 2025"),
    (2026, date(2023, 12, 31), None, "sebelum 2024"),
    (2026, date(2024, 3, 1), date(2026, 1, 1), "di luar rentang"),
])
def test_masalah_rentang_waktu_iid(tahun, mulai, kembang, fragmen):
    pesan = p.masalah_umur(inovasi(mulai=mulai, kembang=kembang), tahun)
    assert len(pesan) == 1 and fragmen in pesan[0]


@pytest.mark.parametrize("tahun,mulai,kembang", [
    (2027, date(2025, 1, 1), None),                      # batas awal termasuk
    (2027, date(2026, 12, 31), None),                    # batas akhir termasuk
    (2027, date(2024, 6, 1), date(2025, 3, 1)),          # lama, tetapi dikembangkan pada rentang
    (2027, date(2025, 6, 1), date(2026, 12, 31)),
    (2026, date(2024, 1, 1), None),
    (2026, date(2025, 12, 31), None),
    (2026, date(2022, 6, 1), date(2024, 2, 1)),
])
def test_rentang_waktu_iid_yang_sah(tahun, mulai, kembang):
    assert p.masalah_umur(inovasi(mulai=mulai, kembang=kembang), tahun) == []


def test_jendela_umur_bergeser_menurut_tahun_penilaian():
    sama = inovasi(mulai=date(2025, 6, 1))
    assert p.masalah_umur(sama, 2026) == [] and p.masalah_umur(sama, 2027) == []
    lama = inovasi(mulai=date(2024, 6, 1))
    assert p.masalah_umur(lama, 2026) == [] and len(p.masalah_umur(lama, 2027)) == 1
    baru = inovasi(mulai=date(2026, 6, 1))
    assert len(p.masalah_umur(baru, 2026)) == 1 and p.masalah_umur(baru, 2027) == []


def test_rentang_jendela_sebagai_teks():
    assert p.rentang_jendela(2027) == "1 Januari 2025 s.d. 31 Desember 2026"
    assert p.rentang_jendela(2026) == "1 Januari 2024 s.d. 31 Desember 2025"


# --------------------------------------------------------------------- hasil gabungan

def test_nilai_inovasi_layak():
    h = p.nilai_inovasi(contoh_inovasi(), INDIKATOR, 2027)
    assert (h.skor_klaim, h.skor_terverifikasi) == (13, 9)
    assert (h.persen_klaim, h.persen_terverifikasi) == (12, 8)         # 13/111 = 11,7%; 9/111 = 8,1%
    assert h.klasifikasi_kematangan == "danger"
    assert h.wajib_belum_terisi == [] and h.masalah_kelayakan == [] and h.layak is True
    assert h.masalah_umur == [] and h.layak_iid is True


def test_tidak_layak_bila_ada_masalah_atau_wajib_kosong():
    pendek = p.nilai_inovasi(contoh_inovasi(rancang_bangun="singkat"), INDIKATOR, 2027)
    assert pendek.layak is False and len(pendek.masalah_kelayakan) == 1 and pendek.layak_iid is False
    wajib = p.nilai_inovasi(inovasi([nilai(2, 2, tautan="https://x.id")]), INDIKATOR, 2027)
    assert wajib.layak is False and [x.id for x in wajib.wajib_belum_terisi] == [1] and wajib.layak_iid is False


def test_inovasi_di_luar_jendela_umur_layak_untuk_iipd_tetapi_tidak_untuk_iid():
    tua = p.nilai_inovasi(contoh_inovasi(mulai=date(2022, 1, 1)), INDIKATOR, 2027)
    assert tua.layak is True and tua.masalah_kelayakan == []            # IIPD: tanpa syarat umur
    assert len(tua.masalah_umur) == 1 and tua.layak_iid is False        # IID: ditolak karena umur
    assert (tua.skor_klaim, tua.skor_terverifikasi) == (13, 9)          # skornya sendiri tidak berubah

    tanpa_tanggal = p.nilai_inovasi(contoh_inovasi(mulai=None), INDIKATOR, 2027)
    assert tanpa_tanggal.layak is True and tanpa_tanggal.masalah_umur == ["Waktu penerapan awal belum diisi."]
    assert tanpa_tanggal.layak_iid is False


def test_syarat_umur_dilewati_tanpa_tahun():
    h = p.nilai_inovasi(contoh_inovasi(mulai=date(1990, 1, 1)), INDIKATOR)
    assert h.masalah_umur == [] and h.layak_iid is h.layak is True


def test_layak_iid_butuh_layak_dan_umur_sekaligus():
    pendek_tua = p.nilai_inovasi(contoh_inovasi(rancang_bangun="singkat", mulai=date(2022, 1, 1)), INDIKATOR, 2027)
    assert pendek_tua.layak is False and len(pendek_tua.masalah_umur) == 1 and pendek_tua.layak_iid is False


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


# --------------------------------------------------------------------- SPD pemerintah daerah (IID)

SPD15 = [indikator(n, "2" if n <= 6 else "1") for n in range(1, 16)]       # jumlah bobot 6 x 2 + 9 x 1 = 21


def test_skor_spd_pemda_jumlah_bobot_kali_pilihan():
    daftar = [nilai(1, 3, tautan="https://x.id"), nilai(2, 2, berkas=[1]), nilai(3, 3),            # 3 tanpa bukti: 0
              nilai(4, 0, tautan="https://x.id"), nilai(99, 3, berkas=[2])]                        # 99 bukan indikator
    assert p.skor_spd_pemda(daftar, SPD15) == 6 + 4             # 2 x 3 + 2 x 2
    assert p.skor_spd_pemda([], SPD15) == 0 and p.skor_spd_pemda(daftar, []) == 0


def test_skor_spd_pemda_penuh_63_dan_pilihan_dijepit():
    penuh = [nilai(n, 3, tautan="https://x.id") for n in range(1, 16)]
    assert p.skor_spd_pemda(penuh, SPD15) == iga.MAKS_SPD == 63
    lebih = [nilai(n, 9, tautan="https://x.id") for n in range(1, 16)]
    assert p.skor_spd_pemda(lebih, SPD15) == 63


def test_skor_spd_pemda_tidak_menunggu_verifikasi():
    """SPD kabupaten diisi verifikator/admin sendiri: baris berstatus menunggu atau ditolak tetap dihitung."""
    daftar = [nilai(1, 3, tautan="https://x.id"), disetujui(2, 3, berkas=[1], keputusan=k.DITOLAK)]
    assert p.skor_spd_pemda(daftar, SPD15) == 6 + 6


# --------------------------------------------------------------------- SPD satu Perangkat Daerah (IIPD)

SPD6 = [indikator(n, "1") for n in range(1, 7)]


def spd_contoh():
    return [
        disetujui(1, 4, berkas=[1]),                         # 4, diterima
        nilai(2, 3, tautan="https://x.id"),                  # 3, menunggu
        nilai(3, 4),                                         # tanpa bukti: 0
        disetujui(4, 2, berkas=[2], keputusan=k.DITOLAK),    # 2, ditolak
        disetujui(99, 4, berkas=[3]),                        # indikator di luar daftar aktif: diabaikan
    ]


def test_jumlah_nilai_spd_pd_klaim_dan_terverifikasi():
    assert p.jumlah_nilai_spd_pd(spd_contoh(), SPD6, hanya_terverifikasi=False) == 9      # 4 + 3 + 0 + 2
    assert p.jumlah_nilai_spd_pd(spd_contoh(), SPD6, hanya_terverifikasi=True) == 4       # hanya yang diterima


def test_jumlah_nilai_spd_pd_gugur_bila_bukti_berubah():
    daftar = spd_contoh()
    daftar[0].daftar_berkas.append(NS(id=77))                # berkas ditambah sesudah diperiksa
    assert p.jumlah_nilai_spd_pd(daftar, SPD6, hanya_terverifikasi=True) == 0
    assert p.jumlah_nilai_spd_pd(daftar, SPD6, hanya_terverifikasi=False) == 9


def test_jumlah_nilai_spd_pd_maksimum_24_dan_pilihan_dijepit():
    penuh = [nilai(n, 9, berkas=[n]) for n in range(1, 7)]                 # 9 dijepit menjadi 4
    assert p.jumlah_nilai_spd_pd(penuh, SPD6, hanya_terverifikasi=False) == iga.MAKS_NILAI_SPD_PD == 24
    assert p.jumlah_nilai_spd_pd([], SPD6, hanya_terverifikasi=False) == 0
    assert p.jumlah_nilai_spd_pd(penuh, [], hanya_terverifikasi=False) == 0


# --------------------------------------------------------------------- hitungan proyeksi

def hasil(klaim, terverifikasi=0, layak=True, *, masalah_umur=()):
    umur = list(masalah_umur)
    return p.HasilNilai(skor_klaim=Decimal(klaim), skor_terverifikasi=Decimal(terverifikasi),
                        persen_klaim=0, persen_terverifikasi=0, klasifikasi_kematangan="danger",
                        wajib_belum_terisi=[], masalah_kelayakan=[], layak=layak,
                        masalah_umur=umur, layak_iid=layak and not umur)


UMUR_BERMASALAH = ["Penerapan sebelum 2025. Isi waktu pengembangan terbaru."]


# --------------------------------------------------------------------- IIPD per Perangkat Daerah

def test_proyeksi_iipd_klaim_hanya_menghitung_inovasi_tahap_penerapan():
    pasangan = [(inovasi(tahapan=k.PENERAPAN), hasil(100)), (inovasi(tahapan=k.PENERAPAN), hasil(80)),
                (inovasi(tahapan=k.UJI_COBA), hasil(90)), (inovasi(tahapan=k.INISIATIF), hasil(50))]
    r = p.proyeksi_iipd(pasangan, terverifikasi=False, jumlah_nilai_spd=Decimal(12))
    assert r["jumlah_inovasi"] == 2 and r["bukan_penerapan"] == 2
    assert r["pembagi"] == 2 and r["kursi_kosong"] == 0
    assert r["rata_skor_sipd"] == 90 and r["skor_jumlah_inovasi"] == Decimal("15.20")
    assert r["skor_spd"] == 50 and r["kontribusi_spd"] == Decimal("12.60")
    assert r["indeks"] == Decimal("54.68") and r["kategori"] == "Cukup Inovatif"
    assert r["indeks"] == iga.hitung_iipd(12, [100, 80])["indeks"]


def test_proyeksi_iipd_klaim_tidak_menuntut_inovasi_layak_atau_terverifikasi():
    pasangan = [(inovasi(status=k.DRAFT), hasil(60, layak=False))]
    assert p.proyeksi_iipd(pasangan, terverifikasi=False, jumlah_nilai_spd=Decimal(0))["jumlah_inovasi"] == 1


def test_proyeksi_iipd_terverifikasi_hanya_inovasi_terverifikasi_layak_dan_penerapan():
    pasangan = [
        (inovasi(status=k.TERVERIFIKASI), hasil(100, 90)),                        # dihitung
        (inovasi(status=k.DIAJUKAN), hasil(100, 100)),                            # belum diputuskan
        (inovasi(status=k.TERVERIFIKASI), hasil(100, 100, layak=False)),          # tidak lolos kelayakan
        (inovasi(status=k.TERVERIFIKASI, tahapan=k.UJI_COBA), hasil(100, 100)),   # bukan tahap Penerapan
    ]
    r = p.proyeksi_iipd(pasangan, terverifikasi=True, jumlah_nilai_spd=Decimal(24))
    assert r["jumlah_inovasi"] == 1 and r["bukan_penerapan"] == 1
    assert (r["pembagi"], r["kursi_kosong"]) == (2, 1)                            # satu inovasi tetap dibagi 2
    assert r["rata_skor_sipd"] == 45                                              # 90 / 2: skor terverifikasi, bukan klaim
    assert r["indeks"] == iga.hitung_iipd(24, [90])["indeks"]
    klaim = p.proyeksi_iipd(pasangan, terverifikasi=False, jumlah_nilai_spd=Decimal(24))
    assert klaim["jumlah_inovasi"] == 3 and klaim["bukan_penerapan"] == 1 and klaim["rata_skor_sipd"] == 100


def test_proyeksi_iipd_tanpa_inovasi_hanya_membawa_spd():
    r = p.proyeksi_iipd([], terverifikasi=True, jumlah_nilai_spd=Decimal(24))
    assert r["jumlah_inovasi"] == 0 and r["indeks"] == Decimal("25.20") and r["kategori"] == "Kurang Inovatif"
    assert (r["pembagi"], r["kursi_kosong"]) == (2, 2)


def test_proyeksi_iipd_batas_sepuluh_inovasi():
    pasangan = [(inovasi(status=k.TERVERIFIKASI), hasil(111, 111)) for _ in range(12)]
    r = p.proyeksi_iipd(pasangan, terverifikasi=True, jumlah_nilai_spd=Decimal(24))
    assert r["jumlah_inovasi"] == 12 and r["jumlah_inovasi_dihitung"] == 10 and r["sisa_batas_inovasi"] == 0
    assert r["indeks"] == Decimal("100.00")


def test_proyeksi_iipd_tidak_memakai_syarat_umur_atau_urusan():
    """Inovasi di luar jendela umur IID tetap dihitung IIPD, apa pun urusannya (tak perlu pelayanan dasar)."""
    pasangan = [(inovasi(status=k.TERVERIFIKASI, urusan="Pariwisata"), hasil(111, 111, masalah_umur=UMUR_BERMASALAH))]
    for terverifikasi in (False, True):
        r = p.proyeksi_iipd(pasangan, terverifikasi=terverifikasi, jumlah_nilai_spd=Decimal(24))
        assert r["jumlah_inovasi"] == 1 and r["skor_jumlah_inovasi"] == Decimal("7.60")


def test_iipd_opd_klaim_dan_terverifikasi_dari_baris_spd_dan_inovasi():
    pasangan = [(inovasi(status=k.TERVERIFIKASI), hasil(100, 80))]
    klaim, terverifikasi = p.iipd_opd(pasangan, spd_contoh(), SPD6)
    assert klaim["nilai_spd"] == 9 and terverifikasi["nilai_spd"] == 4
    assert klaim["rata_skor_sipd"] == 50 and terverifikasi["rata_skor_sipd"] == 40         # 100 / 2 dan 80 / 2
    assert klaim["indeks"] == iga.hitung_iipd(9, [100])["indeks"]
    assert terverifikasi["indeks"] == iga.hitung_iipd(4, [80])["indeks"]
    assert klaim["indeks"] > terverifikasi["indeks"]


# --------------------------------------------------------------------- IID Kabupaten

def yandas(*nama):
    """Inovasi Penerapan terverifikasi untuk tiap nama urusan, masing-masing berskor 111."""
    return [(inovasi(status=k.TERVERIFIKASI, urusan=u), hasil(111, 111)) for u in nama]


def iid(pasangan, *, terverifikasi=False, skor_spd=Decimal(0), **param):
    return p.proyeksi_iid(pasangan, terverifikasi=terverifikasi, skor_spd=skor_spd, **param)


def test_urusan_yandas_dicocokkan_tanpa_peduli_huruf_dan_spasi_dan_urut_menurut_daftar():
    daftar = [inovasi(urusan="  SOSIAL "), inovasi(urusan="kesehatan"), inovasi(urusan="Pariwisata"),
              inovasi(urusan=""), inovasi(urusan="Kesehatan")]
    assert p.urusan_yandas_terisi(daftar) == ["Kesehatan", "Sosial"]       # urutan daftar wajib; ganda sekali; non-wajib hilang
    assert p.urusan_yandas_terisi([]) == []


def test_proyeksi_iid_sama_dengan_rumus_murni():
    pasangan = yandas(*iga.URUSAN_YANDAS)
    r = iid(pasangan, skor_spd=Decimal(40))
    h = iga.hitung_indeks(40, [111] * 6, 6)
    for kolom in ("jumlah_inovasi", "pembagi", "kursi_kosong", "skor_spd", "rata_kematangan", "skor_jumlah_inovasi",
                  "skor_sid", "skor_total", "indeks", "kategori", "yandas_terpenuhi", "yandas_kurang"):
        assert r[kolom] == h[kolom], kolom
    assert r["yandas_terisi"] == list(iga.URUSAN_YANDAS) and r["yandas_kosong"] == []
    assert r["jendela_umur"] is None                                         # tanpa tahun tak ada jendela dicantumkan


def test_proyeksi_iid_hanya_menghitung_penerapan_dan_mencatat_sisanya():
    pasangan = yandas("Kesehatan") + [
        (inovasi(status=k.TERVERIFIKASI, urusan="Pendidikan", tahapan=k.UJI_COBA), hasil(111, 111)),
        (inovasi(status=k.TERVERIFIKASI, urusan="Sosial", tahapan=k.INISIATIF), hasil(111, 111))]
    for terverifikasi in (False, True):
        r = iid(pasangan, terverifikasi=terverifikasi)
        assert (r["jumlah_inovasi"], r["bukan_penerapan"], r["di_luar_jendela"]) == (1, 2, 0)
        assert r["yandas_terisi"] == ["Kesehatan"]                           # urusan inovasi non-Penerapan tak dihitung


def test_proyeksi_iid_mengabaikan_inovasi_di_luar_jendela_umur():
    pasangan = yandas("Kesehatan") + [
        (inovasi(status=k.TERVERIFIKASI, urusan="Pendidikan"), hasil(111, 111, masalah_umur=UMUR_BERMASALAH))]
    for terverifikasi in (False, True):
        r = iid(pasangan, terverifikasi=terverifikasi, tahun=2027)
        assert (r["jumlah_inovasi"], r["di_luar_jendela"]) == (1, 1)
        assert r["yandas_terisi"] == ["Kesehatan"]                           # urusannya pun tidak dihitung
        assert r["jendela_umur"] == "1 Januari 2025 s.d. 31 Desember 2026"
        assert r["indeks"] == iga.hitung_indeks(0, [111], 1)["indeks"]


def test_proyeksi_iid_klaim_menghitung_semua_yang_diisi_terverifikasi_hanya_yang_diputuskan():
    pasangan = [
        (inovasi(status=k.TERVERIFIKASI, urusan="Kesehatan"), hasil(100, 90)),            # dihitung keduanya
        (inovasi(status=k.DIAJUKAN, urusan="Pendidikan"), hasil(100, 100)),               # belum diputuskan
        (inovasi(status=k.TERVERIFIKASI, urusan="Sosial"), hasil(100, 100, layak=False)), # tidak layak
        (inovasi(status=k.DRAFT, urusan="Sosial"), hasil(60, layak=False)),               # draf
    ]
    klaim, verif = iid(pasangan), iid(pasangan, terverifikasi=True)
    assert klaim["jumlah_inovasi"] == 4 and klaim["yandas_terisi"] == ["Pendidikan", "Kesehatan", "Sosial"]
    assert verif["jumlah_inovasi"] == 1 and verif["yandas_terisi"] == ["Kesehatan"]
    assert float(verif["rata_kematangan"]) == pytest.approx(90 / 14, abs=0.01)             # skor terverifikasi / 14
    assert klaim["indeks"] > verif["indeks"]


@pytest.mark.parametrize("pembagi_minimal,min_urusan", [(14, 6), (12, 5), (10, 3)])
def test_proyeksi_iid_memakai_parameter_tahun_penilaian(pembagi_minimal, min_urusan):
    pasangan = yandas(*iga.URUSAN_YANDAS[:5])
    r = iid(pasangan, pembagi_minimal=pembagi_minimal, min_urusan=min_urusan)
    h = iga.hitung_indeks(0, [111] * 5, 5, pembagi_minimal=pembagi_minimal, min_urusan=min_urusan)
    assert (r["pembagi_minimal"], r["pembagi"], r["yandas_minimal"]) == (pembagi_minimal, pembagi_minimal, min_urusan)
    assert r["kursi_kosong"] == pembagi_minimal - 5
    assert r["skor_jumlah_inovasi"] == h["skor_jumlah_inovasi"] == (Decimal("1.90") if min_urusan <= 5 else 0)
    assert r["indeks"] == h["indeks"]


def test_proyeksi_iid_bawaan_14_dan_6():
    r = iid(yandas("Kesehatan"))
    assert (r["pembagi_minimal"], r["yandas_minimal"], r["yandas_kurang"]) == (iga.PEMBAGI_MINIMAL, iga.MIN_URUSAN_YANDAS, 5)


def test_proyeksi_iid_tanpa_inovasi_hanya_membawa_spd():
    r = iid([], skor_spd=Decimal(63))
    assert r["jumlah_inovasi"] == 0 and r["skor_total"] == 63 and r["indeks"] == Decimal("25.20")
    assert r["kategori"] == "Kurang Inovatif"


def test_proyeksi_iid_tanpa_data_tidak_dapat_dinilai():
    r = iid([])
    assert r["indeks"] == 0 and r["kategori"] == iga.KATEGORI_TIDAK_DINILAI


def test_proyeksi_iid_dan_iipd_menghitung_pembagi_berbeda_untuk_inovasi_yang_sama():
    pasangan = yandas("Kesehatan", "Pendidikan")
    assert iid(pasangan)["pembagi"] == 14                                    # IID kabupaten: pembagi minimal tahun itu
    assert p.proyeksi_iipd(pasangan, terverifikasi=False, jumlah_nilai_spd=Decimal(0))["pembagi"] == 2   # IIPD: MAKS(2, n)
