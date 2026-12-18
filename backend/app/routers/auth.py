"""Login lokal (kata sandi, pwdlib) dan jembatan HTTP ke alur Esa Office (OIDC).

Seluruh alur OIDC ada di ``app/esa_office.py`` (jaringan + kripto) dan ``app/esa_akun.py``
(akun + tiket di basis data); endpoint di sini hanya jembatan HTTP. ``/auth/esa/mulai`` dan
``/auth/esa/callback`` adalah navigasi browser (bukan panggilan XHR), jadi balasannya
pengalihan, dan galat dikirim ke frontend sebagai kode tetap di fragmen URL
(``#esa_galat=...``), bukan sebagai teks bebas.
"""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from sqlalchemy import select

from .. import esa_akun
from ..deps import Cfg, Db, Esa, PenggunaLogin
from ..esa_office import NAMA_COOKIE, EsaOfficeError, KlienEsaOffice, TiketTidakValid
from ..layanan import opd_ringkas
from ..models import Pengguna, catat, utcnow
from ..schemas import MasukIn, OpsiMasukOut, ProfilOut, TiketIn, TokenOut
from ..security import buat_token, periksa_sandi, tiru_periksa_sandi

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/masuk", response_model=TokenOut)
async def masuk(data: MasukIn, db: Db, cfg: Cfg, esa: Esa) -> dict:
    pengguna = (await db.execute(
        select(Pengguna).where(Pengguna.username == data.username))).scalar_one_or_none()
    if pengguna is None:
        await tiru_periksa_sandi(data.password)      # waktu balasan sama dengan akun yang ada
        cocok, hash_baru = False, None
    else:
        cocok, hash_baru = await periksa_sandi(data.password, pengguna.password_hash)
    if pengguna is None or not cocok or not pengguna.is_active or not esa.boleh_login_lokal(pengguna):
        # Pesan sama persis untuk "sandi salah" dan "akun ini wajib lewat Esa Office", supaya
        # tebakan sandi tidak bisa dipastikan benar dari balasan ini.
        raise HTTPException(401, "Nama pengguna atau kata sandi salah." + (
            " Pegawai masuk lewat tombol “Masuk dengan Esa Office”." if esa.login_lokal_dibatasi else ""))
    if hash_baru:                       # mis. hash PBKDF2 Django lama -> Argon2
        pengguna.password_hash = hash_baru
    pengguna.terakhir_masuk = utcnow()
    catat(db, pengguna, "masuk")
    await db.commit()
    token, kedaluwarsa = buat_token(cfg, pengguna)
    return {"akses": token, "kedaluwarsa": kedaluwarsa}


@router.get("/opsi", response_model=OpsiMasukOut)
async def opsi_masuk(esa: Esa) -> dict:
    return {"esa_office": esa.aktif, "login_lokal": not esa.login_lokal_dibatasi}


# ------------------------------------------------------------ masuk lewat Esa Office

def _alihkan(url: str) -> Response:
    resp = RedirectResponse(url, status_code=302)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"   # alamat callback memuat kode otorisasi
    return resp


def _ke_frontend(esa: KlienEsaOffice, **fragmen: str) -> Response:
    try:
        return _alihkan(esa.url_frontend(**fragmen))
    except EsaOfficeError as e:
        esa.laporkan(e)
        return PlainTextResponse("Masuk lewat Esa Office belum dikonfigurasi. Hubungi administrator.",
                                 status_code=503)


@router.get("/esa/mulai", include_in_schema=False)
async def esa_mulai(esa: Esa, ulang: int = 0, tantangan: str = "") -> Response:
    if not esa.aktif:
        raise HTTPException(404, "Masuk lewat Esa Office tidak diaktifkan.")
    try:
        url, cookie = await esa.mulai_login(paksa_login=bool(ulang), tantangan=tantangan)
    except Exception as e:  # noqa: BLE001 -- navigasi browser: jangan tampilkan halaman galat server
        return _ke_frontend(esa, esa_galat=esa.laporkan(e))
    resp = _alihkan(url)
    esa.pasang_cookie(resp, cookie)
    return resp


@router.get("/esa/callback", include_in_schema=False)
async def esa_callback(request: Request, db: Db, esa: Esa,
                       code: str = "", state: str = "", error: str = "") -> Response:
    try:
        tiket = await esa_akun.selesai_login(
            db, esa, code=code, state=state, galat=error, cookie=request.cookies.get(NAMA_COOKIE))
        resp = _ke_frontend(esa, esa_tiket=tiket)
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        resp = _ke_frontend(esa, esa_galat=esa.laporkan(e))
    esa.hapus_cookie(resp)              # sekali pakai, berhasil atau tidak
    return resp


@router.post("/esa/tukar", response_model=TokenOut)
async def esa_tukar(data: TiketIn, db: Db, cfg: Cfg) -> dict:
    pengguna = await esa_akun.tukar_tiket(db, data.tiket, data.verifier)
    if pengguna is None:
        raise HTTPException(TiketTidakValid.status, TiketTidakValid.pesan)
    pengguna.terakhir_masuk = utcnow()
    catat(db, pengguna, "masuk", "-", "via Esa Office")
    await db.commit()
    token, kedaluwarsa = buat_token(cfg, pengguna)
    return {"akses": token, "kedaluwarsa": kedaluwarsa}


@router.get("/saya", response_model=ProfilOut)
async def saya(pengguna: PenggunaLogin) -> dict:
    return {
        "id": pengguna.id, "username": pengguna.username, "nama": pengguna.nama_tampil,
        "peran": pengguna.peran, "bisa_verifikasi": pengguna.bisa_verifikasi,
        "is_admin_opd": pengguna.is_admin_opd,
        "opd": opd_ringkas(pengguna.opd) if pengguna.opd else None,
    }
