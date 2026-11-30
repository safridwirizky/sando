"""Akun dan tiket masuk untuk SSO Esa Office: bagian yang menyentuh basis data.

Protokol OIDC (jaringan + kriptografi) ada di ``app/esa_office.py``; modul ini menerima
identitas yang sudah terbukti sah dan memutuskan akun SANDO mana yang boleh dipakainya.

Aturan yang sengaja ketat:
  * Akun ditautkan lewat (penyedia, subject), bukan nama, NIP, atau telepon. NIP hanya dipakai
    satu kali, untuk menautkan akun SANDO lama yang belum punya identitas eksternal;
    verifikator/admin dengan kata sandi lokal hanya ditautkan bila NIP-nya terdaftar di
    ``ESA_OFFICE_TAUTKAN_NIP``.
  * Perangkat daerah dipetakan lewat ID stabil (``OPD.esa_id``). Pengisian otomatis dari nama
    hanya bila tepat satu OPD yang cocok persis dan belum dipetakan; bila ID itu atau namanya
    bentrok, login ditolak -- salah menempatkan pengguna di OPD lain berarti membuka data OPD itu.
  * Peran (admin/verifikator/operator) tidak pernah datang dari Esa Office: akun baru selalu
    operator OPD. Operator selalu mengikuti perangkat daerah dari Esa Office (perpindahan ASN
    tercatat di log aktivitas); verifikator/admin tidak dipindahkan.
  * Akun yang dinonaktifkan di SANDO tidak pernah diaktifkan kembali oleh login.
  * Login yang ditolak tidak meninggalkan jejak: seluruh perubahan dilakukan dalam satu
    transaksi yang baru di-commit di akhir ``selesai_login``.

Fungsi di sini tidak men-commit kecuali ``tukar_tiket`` (menghanguskan tiket sebelum
membandingkan tantangan) dan ``selesai_login`` (menyimpan akun beserta tiketnya).
"""
import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta
from typing import Any, cast

from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from . import konstanta as k
from .config import Settings
from .esa_office import (
    MASA_TIKET, PENYEDIA, POLA_VERIFIER, AkunDinonaktifkan, AkunGanda, IdentitasEsa, KlienEsaOffice,
    OPDTidakDikenal, TautanBelumDiizinkan, ringkas, tak_bisa_dikodekan, tantangan_pkce,
)
from .models import OPD, Pengguna, TiketMasuk, catat, utcnow

log = logging.getLogger("app.esa_akun")


# ------------------------- pemetaan perangkat daerah ------------------------

def norm(s: str | None) -> str:
    """Huruf kecil, tanda baca dan garis bawah jadi spasi, serta tanpa imbuhan
    "Kabupaten Rote Ndao" (wilayah SANDO ini tetap)."""
    t = re.sub(r"[\W_]+", " ", (s or "").casefold())
    return " ".join(re.sub(r"\b(?:kabupaten|kab) rote ndao\b", " ", t).split())


async def petakan_opd(db: AsyncSession, cfg: Settings, pd_id: str, pd_nama: str) -> OPD | None:
    """OPD SANDO untuk perangkat daerah Esa Office, atau None.

    Utama: ``OPD.esa_id`` sama dengan ID dari Esa Office. Bila belum ada OPD yang memegang ID itu
    (dan ESA_OFFICE_PETAKAN_OPD_OTOMATIS menyala), ID dipasangkan dengan tepat satu OPD aktif yang
    belum punya ``esa_id`` dan namanya (kode, singkatan, atau nama; tanpa membedakan huruf dan
    tanda baca) cocok. Nol atau lebih dari satu kecocokan = None: tidak ada tebakan "mirip".
    Pasangan yang sudah terpasang tidak pernah diubah oleh login; yang berubah (pemekaran,
    penggabungan) harus diperbaiki admin lewat CLI (``opd-esa-id``).

    Pemasangan baru hanya di-flush, bukan di-commit; bila proses lain baru saja memasang ID yang
    sama, ``IntegrityError`` naik ke ``sinkronkan_akun`` yang mengulang dari awal."""
    terikat = (await db.execute(
        select(OPD).where(OPD.esa_id == pd_id).execution_options(populate_existing=True))).scalars().first()
    if terikat is not None:
        return terikat if terikat.aktif else None
    if not cfg.esa_petakan_opd_otomatis:
        return None
    kunci = {norm(pd_nama), norm(pd_id)} - {""}
    if not kunci:
        return None
    kandidat = (await db.execute(
        select(OPD).where(OPD.aktif.is_(True), OPD.esa_id == "")
        .execution_options(populate_existing=True))).scalars().all()
    cocok = [o for o in kandidat if kunci & ({norm(o.kode), norm(o.singkatan), norm(o.nama)} - {""})]
    if len(cocok) != 1:
        return None
    opd = cocok[0]
    opd.esa_id = pd_id
    await db.flush()
    log.info("OPD %s dipasangkan dengan perangkat_daerah.id=%r dari Esa Office", opd.kode, ringkas(pd_id))
    catat(db, None, "petakan OPD Esa Office", opd.kode, f"esa_id={pd_id}")
    return opd


# ------------------------- sinkronisasi akun lokal --------------------------

def nip_diizinkan(cfg: Settings, nip: str) -> bool:
    return bool(nip) and nip in {"".join(x.split()) for x in cfg.esa_tautkan_nip}


def perlu_konfirmasi(cfg: Settings, pengguna: Pengguna, nip: str) -> bool:
    """Akun istimewa (verifikator/admin/staf/superuser) yang masih punya kata sandi lokal: bahwa
    pemilik NIP di Esa Office orang yang sama dengan pemegang akun itu belum pernah dipastikan
    siapa pun kecuali NIP-nya didaftarkan operator."""
    istimewa = pengguna.bisa_verifikasi or pengguna.is_staff or pengguna.is_superuser
    return istimewa and pengguna.punya_sandi_lokal and not nip_diizinkan(cfg, nip)


async def _cari_tertaut(db: AsyncSession, sub: str) -> Pengguna | None:
    return (await db.execute(
        select(Pengguna).options(joinedload(Pengguna.opd))
        .where(Pengguna.identity_provider == PENYEDIA, Pengguna.external_subject == sub)
        .execution_options(populate_existing=True))).scalars().first()


async def _calon_tautan(db: AsyncSession, identitas: IdentitasEsa) -> Pengguna | None:
    """Akun SANDO lama (belum punya identitas eksternal) yang NIP-nya sama, atau None."""
    sama = list((await db.execute(
        select(Pengguna).options(joinedload(Pengguna.opd))
        .where(Pengguna.nip == identitas.nip).order_by(Pengguna.id).limit(5)
        .execution_options(populate_existing=True))).scalars())
    if any(u.external_subject for u in sama):  # NIP ini sudah dipegang akun yang ditautkan ke subject lain
        raise AkunGanda(f"NIP sudah ditautkan ke subject Esa Office lain (sub={ringkas(identitas.sub, 40)!r})")
    if len(sama) > 1:
        raise AkunGanda(f"lebih dari satu akun SANDO ber-NIP sama (sub={ringkas(identitas.sub, 40)!r})")
    return sama[0] if sama else None


async def _username_baru(db: AsyncSession, identitas: IdentitasEsa) -> str:
    """NIP bila ada (mudah dikenali admin), selain itu turunan subject. Bentrok -> turunan subject."""
    kandidat = identitas.nip or "esa-" + hashlib.sha256(identitas.sub.encode("utf-8")).hexdigest()[:16]
    ada = (await db.execute(select(Pengguna.id).where(Pengguna.username == kandidat).limit(1))).first()
    if ada is not None:
        kandidat = "esa-" + hashlib.sha256((PENYEDIA + "|" + identitas.sub).encode("utf-8")).hexdigest()[:24]
    return kandidat


def _opd_tak_dikenal(identitas: IdentitasEsa) -> OPDTidakDikenal:
    return OPDTidakDikenal(f"perangkat_daerah.id={ringkas(identitas.pd_id, 40)!r} "
                           f"nama={ringkas(identitas.pd_nama, 60)!r} tidak cocok dengan OPD mana pun")


async def _buat_akun(db: AsyncSession, identitas: IdentitasEsa, opd: OPD) -> Pengguna:
    baru = Pengguna(username=await _username_baru(db, identitas), peran=k.OPERATOR, opd=opd,
                    nama=identitas.nama, nip=identitas.nip, password_hash=None,
                    identity_provider=PENYEDIA, external_subject=identitas.sub)
    db.add(baru)
    await db.flush()
    catat(db, baru, "buat akun via Esa Office", baru.username, f"OPD {opd.kode}")
    return baru


async def _sinkronkan(db: AsyncSession, cfg: Settings, identitas: IdentitasEsa) -> Pengguna:
    pengguna = await _cari_tertaut(db, identitas.sub)
    tautkan = False
    if pengguna is None and identitas.nip:
        pengguna = await _calon_tautan(db, identitas)
        tautkan = pengguna is not None
    if pengguna is not None:
        if not pengguna.is_active:
            raise AkunDinonaktifkan(f"akun {pengguna.username!r} dinonaktifkan di SANDO")
        if tautkan and perlu_konfirmasi(cfg, pengguna, identitas.nip):
            raise TautanBelumDiizinkan(
                f"akun lokal {pengguna.username!r} (peran={pengguna.peran}) punya kata sandi lokal dan "
                "NIP-nya belum didaftarkan di ESA_OFFICE_TAUTKAN_NIP; daftarkan hanya bila pemilik NIP itu "
                "di Esa Office memang orang yang sama dengan pemegang akun")
    # Pemetaan OPD bisa menulis OPD.esa_id, jadi baru dijalankan setelah akunnya dinyatakan boleh
    # masuk: login yang ditolak tidak meninggalkan jejak apa pun.
    opd = await petakan_opd(db, cfg, identitas.pd_id, identitas.pd_nama)
    if pengguna is None:
        if opd is None:
            raise _opd_tak_dikenal(identitas)
        return await _buat_akun(db, identitas, opd)
    # Verifikator/admin melihat semua OPD, jadi OPD yang tak dikenal tidak menghalangi mereka;
    # operator tanpa OPD yang jelas harus ditolak.
    if opd is None and not pengguna.bisa_verifikasi:
        raise _opd_tak_dikenal(identitas)

    catatan_opd: str | None = None
    if tautkan:
        pengguna.identity_provider, pengguna.external_subject = PENYEDIA, identitas.sub
    if pengguna.nama != identitas.nama:
        pengguna.nama = identitas.nama
    if identitas.nip and pengguna.nip != identitas.nip:
        dipakai = (await db.execute(
            select(Pengguna.id).where(Pengguna.nip == identitas.nip, Pengguna.id != pengguna.id).limit(1))).first()
        if dipakai is not None:
            log.warning("SSO Esa Office: NIP baru milik sub=%r sudah dipakai akun SANDO lain; NIP tidak diubah",
                        ringkas(identitas.sub, 40))
        else:
            pengguna.nip = identitas.nip
    if opd is not None and pengguna.opd_id != opd.id and (not pengguna.bisa_verifikasi or pengguna.opd_id is None):
        catatan_opd = f"{pengguna.opd.kode if pengguna.opd is not None else '-'} -> {opd.kode}"
        pengguna.opd = opd
    await db.flush()          # pelanggaran unik muncul di sini, di dalam penanganan IntegrityError pemanggil
    if tautkan:
        catat(db, pengguna, "tautkan akun Esa Office", pengguna.username, "ditautkan lewat NIP")
    if catatan_opd:
        catat(db, pengguna, "pindah OPD via Esa Office", pengguna.username, catatan_opd)
    return pengguna


async def sinkronkan_akun(db: AsyncSession, cfg: Settings, identitas: IdentitasEsa, *,
                          _ulang: bool = False) -> Pengguna:
    """Akun SANDO untuk identitas dari Esa Office; dibuat sebagai operator bila belum ada. Nama
    selalu, dan OPD bagi operator, mengikuti Esa Office.

    Dua login serentak untuk identitas yang sama bisa sama-sama menulis; yang kalah mendapat
    ``IntegrityError`` dari basis data. Transaksinya lalu dibatalkan seluruhnya dan diulang sekali
    dari awal supaya semua pemeriksaan berlaku juga atas hasil pemenangnya. Gagal dua kali berturut-
    turut berarti ada yang tidak beres: ``AkunGanda``."""
    try:
        return await _sinkronkan(db, cfg, identitas)
    except IntegrityError:
        await db.rollback()
        if _ulang:
            raise AkunGanda("bentrok saat menyinkronkan akun dua kali berturut-turut") from None
        return await sinkronkan_akun(db, cfg, identitas, _ulang=True)


# ------------------------------ tiket masuk --------------------------------

def sidik_tiket(tiket: str) -> str:
    return hashlib.sha256(tiket.encode("utf-8")).hexdigest()


async def terbitkan_tiket(db: AsyncSession, pengguna: Pengguna, tantangan: str) -> str:
    """Tiket sekali pakai (hanya SHA-256-nya yang disimpan) yang terikat ke ``tantangan`` browser
    pemulai login. Tiket yang sudah kedaluwarsa dibersihkan sambil lalu."""
    tiket = secrets.token_urlsafe(32)
    sekarang = utcnow()
    await db.execute(delete(TiketMasuk).where(TiketMasuk.kedaluwarsa < sekarang))
    db.add(TiketMasuk(sidik=sidik_tiket(tiket), pengguna_id=pengguna.id, tantangan=tantangan,
                      kedaluwarsa=sekarang + timedelta(seconds=MASA_TIKET)))
    await db.flush()
    return tiket


async def tukar_tiket(db: AsyncSession, tiket: object, verifier: object) -> Pengguna | None:
    """Pengguna pemilik tiket, atau None. Tiket hanya berlaku sekali dan semenit, dan hanya untuk
    pembawa ``verifier`` yang tantangannya (SHA-256) dikirim saat login dimulai.

    Pengikat itu menutup login CSRF di tahap terakhir: tanpanya, penyerang yang punya akun Esa
    Office sendiri bisa menyelesaikan login di browsernya, lalu menyuruh korban membuka
    ``https://sando/#esa_tiket=<tiket penyerang>`` dan korban masuk sebagai penyerang.
    ``verifier`` penyerang tidak ada di browser korban, jadi penukaran itu gagal."""
    if not isinstance(tiket, str) or not 20 <= len(tiket) <= 200 or tak_bisa_dikodekan(tiket):
        return None
    if not isinstance(verifier, str) or not POLA_VERIFIER.fullmatch(verifier):
        return None
    baris = (await db.execute(
        select(TiketMasuk).where(TiketMasuk.sidik == sidik_tiket(tiket), TiketMasuk.kedaluwarsa > utcnow())
    )).scalars().first()
    if baris is None:
        return None
    tantangan, pengguna_id = baris.tantangan, baris.pengguna_id
    hasil_hapus = cast("CursorResult[Any]", await db.execute(delete(TiketMasuk).where(TiketMasuk.id == baris.id)))
    dihapus = hasil_hapus.rowcount
    # Hapus dan simpan dulu, baru bandingkan: setiap percobaan, benar atau salah, menghanguskan tiket.
    await db.commit()
    if dihapus != 1:  # penukar lain yang serentak menang
        return None
    if not hmac.compare_digest(tantangan_pkce(verifier).encode("ascii"), tantangan.encode("utf-8")):
        return None
    pengguna = (await db.execute(
        select(Pengguna).options(joinedload(Pengguna.opd)).where(Pengguna.id == pengguna_id)
        .execution_options(populate_existing=True))).scalars().first()
    return pengguna if pengguna is not None and pengguna.is_active else None


# --------------------------------- alur login -------------------------------

async def selesai_login(db: AsyncSession, klien: KlienEsaOffice, *, code: str, state: str, galat: str,
                        cookie: str | None) -> str:
    """Selesaikan login setelah Esa Office mengalihkan browser kembali. Mengembalikan tiket sekali
    pakai untuk frontend; melempar EsaOfficeError (``kode``) bila gagal. Tak ada query basis data
    sebelum jaringan selesai, jadi koneksi tidak ditahan selama menunggu Esa Office."""
    identitas, tantangan = await klien.identitas_dari_callback(
        code=code, state=state, galat=galat, cookie=cookie)
    pengguna = await sinkronkan_akun(db, klien.cfg, identitas)
    tiket = await terbitkan_tiket(db, pengguna, tantangan)
    await db.commit()
    return tiket
