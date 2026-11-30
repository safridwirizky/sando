"""Middleware ASGI murni (app/middleware.py): batas ukuran badan dan header keamanan.

Diuji langsung pada antarmuka ASGI (tanpa Starlette/FastAPI), jadi murni:
``pytest tests/test_middleware.py``. Perilaku nyata lewat HTTP diuji di ``test_kontrak.py``.
"""
import json

import pytest

from app.middleware import PESAN_BADAN, PESAN_BERKAS, BatasUkuranBadan, HeaderKeamanan

MAKS_BERKAS, MAKS_LAINNYA, MARGIN = 1000, 5000, 100
MULTIPART = ("Content-Type", "multipart/form-data; boundary=xyz")
JSON = ("Content-Type", "application/json")


# --------------------------------------------------------------------- perkakas ASGI

def lingkup(metode="POST", header=(), jenis="http", skema="http"):
    return {"type": jenis, "method": metode, "scheme": skema, "path": "/",
            "headers": [(k.lower().encode(), v.encode()) for k, v in header]}


def penerima(*potongan: bytes):
    antrean = [{"type": "http.request", "body": b, "more_body": i < len(potongan) - 1}
               for i, b in enumerate(potongan)]

    async def receive():
        return antrean.pop(0) if antrean else {"type": "http.disconnect"}
    return receive


class Pengirim:
    def __init__(self):
        self.pesan = []

    async def __call__(self, msg):
        self.pesan.append(msg)

    @property
    def status(self):
        return next(m["status"] for m in self.pesan if m["type"] == "http.response.start")

    @property
    def header(self):
        mulai = next(m for m in self.pesan if m["type"] == "http.response.start")
        return {k.decode().lower(): v.decode() for k, v in mulai["headers"]}

    @property
    def badan(self):
        return b"".join(m.get("body", b"") for m in self.pesan if m["type"] == "http.response.body")

    @property
    def jumlah_balasan(self):
        return sum(m["type"] == "http.response.start" for m in self.pesan)


class AplikasiBaca:
    """Membaca seluruh badan lalu menjawab 200 -- seperti handler yang memproses unggahan."""

    def __init__(self):
        self.dipanggil, self.dibaca, self.putus = 0, b"", False

    async def __call__(self, scope, receive, send):
        self.dipanggil += 1
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                self.putus = True
                break
            self.dibaca += msg.get("body", b"")
            if not msg.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": [(b"x-app", b"ya")]})
        await send({"type": "http.response.body", "body": b"ok"})


def bungkus(app, **ubah):
    return BatasUkuranBadan(app, maks_berkas=MAKS_BERKAS, maks_lainnya=MAKS_LAINNYA, margin=MARGIN, **ubah)


async def jalankan(mw, *, metode="POST", header=(), potongan=(b"",), jenis="http"):
    kirim = Pengirim()
    await mw(lingkup(metode, header, jenis), penerima(*potongan), kirim)
    return kirim


def panjang(n):
    return ("Content-Length", str(n))


# --------------------------------------------------------------------- batas ukuran badan

async def test_permintaan_kecil_diteruskan_utuh():
    app = AplikasiBaca()
    kirim = await jalankan(bungkus(app), header=[JSON, panjang(5)], potongan=(b"halo!",))
    assert kirim.status == 200 and kirim.badan == b"ok" and kirim.header["x-app"] == "ya"
    assert app.dipanggil == 1 and app.dibaca == b"halo!" and not app.putus


@pytest.mark.parametrize("metode", ["GET", "HEAD", "OPTIONS", "DELETE"])
async def test_metode_tanpa_badan_tidak_diperiksa(metode):
    app = AplikasiBaca()
    kirim = await jalankan(bungkus(app), metode=metode, header=[panjang(10**9)])
    assert kirim.status == 200 and app.dipanggil == 1


async def test_lingkup_bukan_http_diteruskan_apa_adanya():
    diterima = []

    async def app(scope, receive, send):
        diterima.append(scope["type"])

    for jenis in ("lifespan", "websocket"):
        await bungkus(app)({"type": jenis}, penerima(), Pengirim())
    assert diterima == ["lifespan", "websocket"]


async def test_content_length_json_berlebih_ditolak_sebelum_dibaca():
    app = AplikasiBaca()
    kirim = await jalankan(bungkus(app), header=[JSON, panjang(MAKS_LAINNYA + 1)], potongan=(b"x" * 10,))
    assert kirim.status == 413 and json.loads(kirim.badan) == {"detail": PESAN_BADAN}
    assert kirim.header["content-type"] == "application/json" and kirim.header["connection"] == "close"
    assert kirim.header["content-length"] == str(len(kirim.badan))
    assert app.dipanggil == 0                                         # aplikasi tidak disentuh sama sekali


async def test_content_length_multipart_berlebih_memakai_pesan_berkas():
    app = AplikasiBaca()
    kirim = await jalankan(bungkus(app), header=[MULTIPART, panjang(MAKS_BERKAS + MARGIN + 1)])
    assert kirim.status == 413 and json.loads(kirim.badan) == {"detail": PESAN_BERKAS}
    assert "1 MB" in PESAN_BERKAS and app.dipanggil == 0


@pytest.mark.parametrize("tipe", ["multipart/form-data; boundary=xyz", "Multipart/Form-Data; boundary=xyz"])
async def test_batas_multipart_tepat_di_ambang(tipe):
    for ukuran, status in ((MAKS_BERKAS + MARGIN, 200), (MAKS_BERKAS + MARGIN + 1, 413)):
        app = AplikasiBaca()
        kirim = await jalankan(bungkus(app), header=[("Content-Type", tipe), panjang(ukuran)],
                               potongan=(b"x" * min(ukuran, 8),))
        assert kirim.status == status, (tipe, ukuran)


async def test_json_tepat_di_ambang_lolos_dan_di_atasnya_ditolak():
    assert (await jalankan(bungkus(AplikasiBaca()), header=[JSON, panjang(MAKS_LAINNYA)])).status == 200
    assert (await jalankan(bungkus(AplikasiBaca()), header=[JSON, panjang(MAKS_LAINNYA + 1)])).status == 413


async def test_multipart_memakai_batas_berkas_bukan_batas_json():
    # 2000 byte lolos sebagai JSON (batas 5000) tetapi tidak sebagai multipart (batas 1100)
    assert (await jalankan(bungkus(AplikasiBaca()), header=[JSON, panjang(2000)])).status == 200
    assert (await jalankan(bungkus(AplikasiBaca()), header=[MULTIPART, panjang(2000)])).status == 413


@pytest.mark.parametrize("nilai", ["abc", "", "-", "1e3"])
async def test_content_length_rusak_dibiarkan_untuk_server(nilai):
    app = AplikasiBaca()
    kirim = await jalankan(bungkus(app), header=[JSON, ("Content-Length", nilai)], potongan=(b"x",))
    assert kirim.status == 200 and app.dipanggil == 1


async def test_tanpa_content_length_badan_dalam_batas_lolos():
    app = AplikasiBaca()
    potongan = (b"a" * 2000, b"b" * 2000, b"c" * 1000)                 # persis 5000
    kirim = await jalankan(bungkus(app), header=[JSON], potongan=potongan)
    assert kirim.status == 200 and len(app.dibaca) == MAKS_LAINNYA


async def test_chunked_melewati_batas_diputus_dan_dibalas_413():
    app = AplikasiBaca()
    potongan = (b"a" * 3000, b"b" * 2001)                              # 5001 > 5000
    kirim = await jalankan(bungkus(app), header=[JSON], potongan=potongan)
    assert kirim.status == 413 and json.loads(kirim.badan) == {"detail": PESAN_BADAN}
    assert app.putus is True                                           # aplikasi melihat klien "putus"
    assert len(app.dibaca) == 3000                                     # potongan yang melampaui tidak diserahkan
    assert kirim.jumlah_balasan == 1                                   # 200 milik aplikasi diganti, bukan ditumpuk


async def test_chunked_multipart_memakai_batas_berkas():
    app = AplikasiBaca()
    kirim = await jalankan(bungkus(app), header=[MULTIPART], potongan=(b"a" * 600, b"b" * 501))
    assert kirim.status == 413 and json.loads(kirim.badan) == {"detail": PESAN_BERKAS}


async def test_aplikasi_yang_meledak_setelah_putus_tetap_dibalas_413():
    async def app(scope, receive, send):
        while (await receive())["type"] != "http.disconnect":
            pass
        raise RuntimeError("klien putus di tengah unggahan")

    kirim = await jalankan(bungkus(app), header=[JSON], potongan=(b"a" * 6000,))
    assert kirim.status == 413 and kirim.jumlah_balasan == 1


async def test_aplikasi_yang_pulang_tanpa_membalas_setelah_melewati_batas_dibalas_413():
    async def app(scope, receive, send):
        await receive()

    kirim = await jalankan(bungkus(app), header=[JSON], potongan=(b"a" * 6000,))
    assert kirim.status == 413 and kirim.jumlah_balasan == 1


async def test_galat_aplikasi_yang_tak_terkait_batas_tidak_ditelan():
    async def app(scope, receive, send):
        await receive()
        raise RuntimeError("bug sungguhan")

    with pytest.raises(RuntimeError, match="bug sungguhan"):
        await jalankan(bungkus(app), header=[JSON, panjang(3)], potongan=(b"abc",))


async def test_pesan_tanpa_kunci_body_tidak_membuat_galat():
    async def receive():
        return {"type": "http.request"}                               # tanpa "body" dan "more_body"

    app = AplikasiBaca()
    kirim = Pengirim()
    await bungkus(app)(lingkup(header=[JSON]), receive, kirim)
    assert kirim.status == 200


# --------------------------------------------------------------------- header keamanan

class AplikasiBalas:
    def __init__(self, header=()):
        self.header = list(header)

    async def __call__(self, scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": self.header})
        await send({"type": "http.response.body", "body": b"ok"})


async def balasan(app, *, skema="http", hsts=True):
    kirim = Pengirim()
    await HeaderKeamanan(app, hsts=hsts)(lingkup("GET", skema=skema), penerima(), kirim)
    return kirim


async def test_header_keamanan_standar_ditambahkan():
    kirim = await balasan(AplikasiBalas())
    assert kirim.status == 200 and kirim.badan == b"ok"
    assert kirim.header["x-content-type-options"] == "nosniff"
    assert kirim.header["x-frame-options"] == "DENY"
    assert kirim.header["referrer-policy"] == "same-origin"
    assert kirim.header["cross-origin-opener-policy"] == "same-origin"
    assert "strict-transport-security" not in kirim.header              # HTTP biasa: tidak ada HSTS


async def test_header_yang_sudah_diatur_rute_tidak_ditimpa():
    # Nama header mentah ASGI selalu huruf kecil (Starlette ``Response`` melakukannya sendiri).
    kirim = await balasan(AplikasiBalas([(b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"SAMEORIGIN")]))
    assert kirim.header["referrer-policy"] == "no-referrer"              # mis. pengalihan SSO
    assert kirim.header["x-frame-options"] == "SAMEORIGIN"
    assert kirim.header["x-content-type-options"] == "nosniff"


async def test_hsts_hanya_untuk_https_dan_bila_diaktifkan():
    assert (await balasan(AplikasiBalas(), skema="https", hsts=True)).header["strict-transport-security"] == \
        "max-age=31536000; includeSubDomains"
    assert "strict-transport-security" not in (await balasan(AplikasiBalas(), skema="https", hsts=False)).header
    assert "strict-transport-security" not in (await balasan(AplikasiBalas(), skema="http", hsts=True)).header


async def test_header_keamanan_tidak_menyentuh_lingkup_lain_dan_badan():
    diterima = []

    async def app(scope, receive, send):
        diterima.append(scope["type"])

    await HeaderKeamanan(app, hsts=True)({"type": "lifespan"}, penerima(), Pengirim())
    assert diterima == ["lifespan"]
    kirim = await balasan(AplikasiBalas())
    assert [m["type"] for m in kirim.pesan] == ["http.response.start", "http.response.body"]
