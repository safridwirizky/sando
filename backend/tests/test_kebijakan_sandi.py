"""Kebijakan kata sandi lokal (app/kebijakan_sandi.py).
Murni: ``pytest tests/test_kebijakan_sandi.py``."""
import pytest

from app.kebijakan_sandi import BATAS_KEMIRIPAN, MIN_PANJANG, UMUM, periksa_sandi


def test_sandi_yang_baik_lolos():
    assert periksa_sandi("Gunung-Kelimutu-2026") == []
    assert periksa_sandi("Kb7#mQ2!xz") == []                       # tepat 10 karakter


def test_terlalu_pendek():
    galat = periksa_sandi("Kb7#mQ2!x")                             # 9 karakter
    assert galat == [f"Kata sandi ini terlalu pendek. Minimal {MIN_PANJANG} karakter."]
    assert MIN_PANJANG == 10 and periksa_sandi("") != []


@pytest.mark.parametrize("sandi", ["password123", "Password123", "  PASSWORD123  ", "qwertyuiop", "Rotendao2026"])
def test_sandi_umum_ditolak_tanpa_peduli_huruf_besar_dan_spasi(sandi):
    assert "Kata sandi ini terlalu umum." in periksa_sandi(sandi)


def test_seluruhnya_angka():
    assert periksa_sandi("4829175306") == ["Kata sandi ini seluruhnya angka."]
    galat = periksa_sandi("1234567890")                             # angka sekaligus umum
    assert len(galat) == 2 and "umum" in " ".join(galat) and "angka" in " ".join(galat)


def test_galat_dikumpulkan_bukan_berhenti_di_yang_pertama():
    assert len(periksa_sandi("12345")) == 2                        # pendek + angka


def test_kemiripan_hanya_diperiksa_bila_atribut_diberikan():
    sandi = "budisantoso1"
    assert periksa_sandi(sandi) == []                              # akun baru: tak ada pembanding
    galat = periksa_sandi(sandi, atribut=[("nama pengguna", "budi.santoso")])
    assert galat == ["Kata sandi terlalu mirip dengan nama pengguna."]


def test_kemiripan_dengan_bagian_nilai_dan_beberapa_atribut():
    atribut = [("nama pengguna", "dispusip"), ("nama", "Budi Santoso"), ("NIP", "198701012010011001"),
               ("email", "budi@rotendao.go.id")]
    assert periksa_sandi("Santoso!Kuat", atribut=atribut) == ["Kata sandi terlalu mirip dengan nama."]
    assert "Kata sandi terlalu mirip dengan nama pengguna." in periksa_sandi("DISPUSIP-2026", atribut=atribut)
    galat = periksa_sandi("198701012010011001", atribut=atribut)    # angka + mirip NIP
    assert "Kata sandi terlalu mirip dengan NIP." in galat and "Kata sandi ini seluruhnya angka." in galat
    assert periksa_sandi("Gunung-Kelimutu-2026", atribut=atribut) == []


def test_atribut_kosong_atau_none_dilewati():
    assert periksa_sandi("Gunung-Kelimutu-2026", atribut=[("email", ""), ("NIP", None)]) == []


def test_batas_kemiripan_sama_dengan_django():
    assert BATAS_KEMIRIPAN == 0.7


def test_daftar_sandi_umum_konsisten():
    """Sesuai dokumentasi modul: huruf kecil semua dan hanya yang >= 10 karakter (yang lebih
    pendek sudah gugur oleh aturan panjang)."""
    assert UMUM and all(x == x.lower() and len(x) >= MIN_PANJANG for x in UMUM)
