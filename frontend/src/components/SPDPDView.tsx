import React, { useEffect, useState } from 'react';
import { NilaiSPDPD, OPD, SPDPDData, UserProfile } from '../types';
import { FileSpreadsheet, Check, Clock, ExternalLink, ShieldCheck, Trash2, XCircle } from 'lucide-react';
import { acceptBerkas, angka, EKSTENSI_SPD_PD } from '../api';

interface SPDPDViewProps {
  user: UserProfile | null;
  opdList: OPD[];
  // Perangkat Daerah yang dibuka. Operator selalu PD-nya sendiri (opdId diabaikan);
  // verifikator/admin harus memilih satu PD dulu.
  opdId: number | null;
  onPilihOpd: (id: number | null) => void;
  spdData: SPDPDData | null;
  onUpdateSpd: (
    indikatorId: number,
    data: { pilihan: number; keterangan?: string; tautan?: string }
  ) => Promise<void>;
  onUploadBerkas: (indikatorId: number, file: File) => Promise<void>;
  onDeleteBerkas: (indikatorId: number, berkasId: number) => Promise<void>;
  onVerifySpd: (
    indikatorId: number,
    data: { keputusan: 'menunggu' | 'diterima' | 'ditolak'; catatan: string }
  ) => Promise<void>;
}

const Pemuat = () => (
  <div className="flex items-center justify-center min-h-[300px]">
    <div className="animate-spin rounded-full h-10 w-10 border-b-2 border-emerald-600"></div>
  </div>
);

// Teks uraian nilai 0-4 satu indikator SPD (parameter_0 .. parameter_4).
function uraianNilai(item: NilaiSPDPD, nilai: number): string {
  return [item.parameter_0, item.parameter_1, item.parameter_2, item.parameter_3, item.parameter_4][nilai] ?? '';
}

export const SPDPDView: React.FC<SPDPDViewProps> = ({
  user,
  opdList,
  opdId,
  onPilihOpd,
  spdData,
  onUpdateSpd,
  onUploadBerkas,
  onDeleteBerkas,
  onVerifySpd,
}) => {
  const [selectedSpd, setSelectedSpd] = useState<NilaiSPDPD | null>(null);
  const [editPilihan, setEditPilihan] = useState<number>(0);
  const [editKeterangan, setEditKeterangan] = useState<string>('');
  const [editTautan, setEditTautan] = useState<string>('');
  const [uploadingFiles, setUploadingFiles] = useState<File[]>([]);
  const [verifDecision, setVerifDecision] = useState<'diterima' | 'ditolak'>('diterima');
  const [verifCatatan, setVerifCatatan] = useState<string>('');
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);

  const bisaVerifikasi = !!user?.bisa_verifikasi;

  // Berkas/tautan/nilai yang berubah di server bisa melepas keputusan verifikator (lihat
  // penilaian.verifikasi_efektif di backend). Salinan lokal yang sedang dibuka disinkronkan
  // ulang begitu data segar tiba, supaya status dan catatan yang tampil tidak basi.
  useEffect(() => {
    if (!selectedSpd || !spdData) return;
    const segar = spdData.indikator.find((i) => i.indikator_id === selectedSpd.indikator_id);
    if (!segar) return;
    setSelectedSpd(segar);
    setVerifDecision(segar.verifikasi === 'ditolak' ? 'ditolak' : 'diterima');
    setVerifCatatan(segar.catatan_verifikator || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spdData]);

  const pemilihOpd = bisaVerifikasi && (
    <div className="bg-white rounded-2xl px-5 py-4 border border-slate-200 shadow-sm flex flex-col sm:flex-row sm:items-center gap-3">
      <label htmlFor="pilih-opd-spd" className="text-xs font-bold text-slate-700 shrink-0">
        Perangkat Daerah / Unit Pelaksana:
      </label>
      <select
        id="pilih-opd-spd"
        value={opdId ?? ''}
        onChange={(e) => {
          setSelectedSpd(null);
          onPilihOpd(e.target.value ? Number(e.target.value) : null);
        }}
        className="flex-1 min-w-0 w-full text-xs p-2.5 border border-slate-200 rounded-xl bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
      >
        <option value="">-- Pilih Perangkat Daerah --</option>
        {opdList.map((o) => (
          <option key={o.id} value={o.id}>
            {o.nama}
          </option>
        ))}
      </select>
    </div>
  );

  // Verifikator/admin belum memilih Perangkat Daerah.
  if (bisaVerifikasi && !opdId) {
    return (
      <div className="space-y-6">
        {pemilihOpd}
        <div className="bg-white rounded-2xl p-10 border border-dashed border-slate-300 text-center text-sm text-slate-500">
          Pilih Perangkat Daerah untuk melihat, mengisi, dan memverifikasi 6 indikator SPD-nya.
        </div>
      </div>
    );
  }

  if (!spdData) {
    return (
      <div className="space-y-6">
        {pemilihOpd}
        <Pemuat />
      </div>
    );
  }

  const openModal = (item: NilaiSPDPD) => {
    setSelectedSpd(item);
    setEditPilihan(item.pilihan);
    setEditKeterangan(item.keterangan || '');
    setEditTautan(item.tautan || '');
    setUploadingFiles([]);
    setVerifDecision(item.verifikasi === 'ditolak' ? 'ditolak' : 'diterima');
    setVerifCatatan(item.catatan_verifikator || '');
  };

  const handleSaveSpd = async () => {
    if (!selectedSpd) return;
    setSaving(true);
    try {
      await onUpdateSpd(selectedSpd.indikator_id, {
        pilihan: editPilihan,
        keterangan: editKeterangan,
        tautan: editTautan,
      });
      for (const file of uploadingFiles) {
        await onUploadBerkas(selectedSpd.indikator_id, file);
      }
      setSelectedSpd(null);
    } catch (e: any) {
      alert(e.message || 'Gagal menyimpan indikator SPD.');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveVerifikasi = async () => {
    if (!selectedSpd) return;
    setSaving(true);
    try {
      await onVerifySpd(selectedSpd.indikator_id, { keputusan: verifDecision, catatan: verifCatatan });
      setSelectedSpd(null);
    } catch (e: any) {
      alert(e.message || 'Gagal menyimpan keputusan verifikasi.');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteBerkas = async (berkasId: number) => {
    if (!selectedSpd) return;
    if (!confirm('Hapus berkas ini? Berkas akan dihapus permanen dari penyimpanan.')) return;
    setDeletingId(berkasId);
    try {
      await onDeleteBerkas(selectedSpd.indikator_id, berkasId);
      setSelectedSpd({
        ...selectedSpd,
        berkas: selectedSpd.berkas.filter((b) => b.id !== berkasId),
      });
    } catch (e: any) {
      alert(e.message || 'Gagal menghapus berkas.');
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="space-y-6">

      {pemilihOpd}

      {/* Header Banner */}
      <div className="bg-white rounded-2xl p-6 border border-slate-200 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2 text-xs font-bold text-emerald-600 mb-1 uppercase tracking-wider">
            <FileSpreadsheet className="w-4 h-4" />
            <span>Satuan Perangkat Daerah (SPD) &bull; Tahun {spdData.tahun}</span>
          </div>
          <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">
            6 Indikator Ekosistem Inovasi &mdash; {spdData.opd.nama}
          </h1>
          <p className="text-xs text-slate-500 mt-1 max-w-2xl">
            Setiap indikator bernilai 0&ndash;4 menurut uraian pada juknis IIPD Bab VIII. Skor SPD = jumlah nilai 6
            indikator &divide; 24 &times; 100. Nilai tanpa berkas atau tautan bukti dukung dihitung 0, dan skor
            terverifikasi hanya menghitung indikator yang diterima verifikator.
          </p>
          {!bisaVerifikasi && (
            <p className="text-[11px] text-slate-400 mt-1.5 max-w-2xl">
              Halaman ini hanya muncul untuk akun Admin OPD. Operator lain di OPD yang sama tidak dapat membukanya.
            </p>
          )}
        </div>

        <div className="grid grid-cols-2 gap-3 shrink-0">
          <div className="bg-slate-900 text-white rounded-xl p-4 text-center">
            <div className="text-[11px] text-slate-400 font-semibold uppercase">Skor SPD Klaim</div>
            <div className="text-3xl font-black text-emerald-400">{angka(spdData.skor_spd_klaim)}</div>
            <div className="text-[11px] text-slate-400">
              nilai {spdData.jumlah_nilai_klaim} / {spdData.jumlah_nilai_maks}
            </div>
          </div>
          <div className="bg-slate-900 text-white rounded-xl p-4 text-center">
            <div className="text-[11px] text-slate-400 font-semibold uppercase">Terverifikasi</div>
            <div className="text-3xl font-black text-amber-300">{angka(spdData.skor_spd_terverifikasi)}</div>
            <div className="text-[11px] text-slate-400">
              nilai {spdData.jumlah_nilai_terverifikasi} / {spdData.jumlah_nilai_maks}
            </div>
          </div>
        </div>
      </div>

      {/* Indikator List */}
      <div className="space-y-3">
        {spdData.indikator.map((item) => {
          const hasBukti = item.berkas.length > 0 || !!item.tautan;
          const terisi = item.pilihan > 0;
          return (
            <div
              key={item.indikator_id}
              onClick={() => openModal(item)}
              className="bg-white p-5 rounded-2xl border border-slate-200 hover:border-emerald-500/50 hover:shadow-sm transition cursor-pointer flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="space-y-1.5 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-2.5 py-0.5 bg-slate-900 text-white font-black text-xs rounded">
                    SPD {item.kode}
                  </span>
                  <span className="text-sm font-bold text-slate-900">{item.nama}</span>
                  {item.wajib && (
                    <span className="text-[10px] bg-rose-100 text-rose-800 font-bold px-2 py-0.5 rounded">
                      Mandatori
                    </span>
                  )}
                </div>

                <div className="text-xs text-slate-500">
                  Variabel: <span className="font-semibold text-slate-700">{item.variabel}</span>
                </div>

                {terisi ? (
                  <p className={`text-xs font-medium ${hasBukti ? 'text-emerald-700' : 'text-amber-600'}`}>
                    Nilai terpilih ({item.pilihan}): {uraianNilai(item, item.pilihan)}
                    {!hasBukti && ' — skor belum terhitung, menunggu berkas atau tautan'}
                  </p>
                ) : (
                  <p className="text-xs text-rose-500 font-medium italic">Belum diisi</p>
                )}

                {item.verifikasi === 'ditolak' && item.catatan_verifikator && (
                  <p className="text-xs text-rose-700 bg-rose-50 border border-rose-100 rounded-lg px-2.5 py-1.5">
                    Catatan verifikator: {item.catatan_verifikator}
                  </p>
                )}
              </div>

              <div className="flex items-center space-x-4 shrink-0 self-end sm:self-center">
                <div className="text-right">
                  <div className="text-[11px] text-slate-400 font-medium">Nilai Klaim</div>
                  <div className="text-sm font-extrabold text-slate-900">
                    {item.skor} <span className="text-xs text-slate-400 font-normal">/ {item.skor_maks}</span>
                  </div>
                </div>

                {item.verifikasi === 'diterima' ? (
                  <span className="inline-flex items-center space-x-1 px-2.5 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800">
                    <Check className="w-3.5 h-3.5" />
                    <span>Diterima</span>
                  </span>
                ) : item.verifikasi === 'ditolak' ? (
                  <span className="inline-flex items-center space-x-1 px-2.5 py-1 rounded-full text-xs font-bold bg-rose-100 text-rose-800">
                    <XCircle className="w-3.5 h-3.5" />
                    <span>Ditolak</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center space-x-1 px-2.5 py-1 rounded-full text-xs font-bold bg-amber-100 text-amber-800">
                    <Clock className="w-3.5 h-3.5" />
                    <span>Menunggu</span>
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Modal for SPD Indicator Selection */}
      {selectedSpd && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full max-h-[90vh] overflow-y-auto p-6 shadow-2xl border border-slate-200 space-y-4">

            <div className="flex items-center justify-between border-b pb-3">
              <div>
                <span className="px-2 py-0.5 bg-slate-900 text-white font-bold text-xs rounded mr-2">
                  SPD {selectedSpd.kode}
                </span>
                <h3 className="text-base font-bold text-slate-900 inline">
                  {selectedSpd.nama}
                </h3>
              </div>
              <button onClick={() => setSelectedSpd(null)} className="text-slate-400 font-bold text-lg">
                &times;
              </button>
            </div>

            {selectedSpd.panduan && (
              <div className="p-3 rounded-xl bg-sky-50 border border-sky-100 text-xs text-sky-900">
                <span className="font-bold">Bukti dukung yang diminta: </span>
                {selectedSpd.panduan}
              </div>
            )}

            {/* Parameter selection options */}
            <div className="space-y-2 text-xs">
              <label className="block font-bold text-slate-700">Pilih Nilai (0 &ndash; 4):</label>
              {[0, 1, 2, 3, 4].map((val) => (
                <div
                  key={val}
                  onClick={() => setEditPilihan(val)}
                  className={`p-3 rounded-xl border cursor-pointer transition ${
                    editPilihan === val
                      ? 'border-emerald-500 bg-emerald-50 font-bold text-emerald-950'
                      : 'border-slate-200 bg-slate-50 text-slate-700'
                  }`}
                >
                  {val} - {uraianNilai(selectedSpd, val)}
                </div>
              ))}
            </div>

            <div className="space-y-3 pt-2 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Link Tautan / Dokumen Pendukung
                </label>
                <p className="text-[11px] text-slate-500 mb-1">
                  Berkas di atas 1MB tidak bisa diunggah langsung — isi tautan Google Drive
                  atau sejenisnya di sini sebagai gantinya, skor tetap terhitung.
                </p>
                <input
                  type="url"
                  placeholder="https://..."
                  value={editTautan}
                  onChange={(e) => setEditTautan(e.target.value)}
                  className="w-full p-2.5 border border-slate-200 rounded-xl"
                />
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Keterangan</label>
                <input
                  type="text"
                  placeholder="Nomor SK / SOP / Laporan..."
                  value={editKeterangan}
                  onChange={(e) => setEditKeterangan(e.target.value)}
                  className="w-full p-2.5 border border-slate-200 rounded-xl"
                />
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Berkas Bukti Dukung Terunggah
                </label>
                {selectedSpd.berkas.length > 0 ? (
                  <ul className="space-y-1 mb-2">
                    {selectedSpd.berkas.map((b) => (
                      <li
                        key={b.id}
                        className="flex items-center justify-between gap-2 bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-1.5"
                      >
                        <a
                          href={b.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center space-x-1 text-emerald-600 font-semibold hover:underline min-w-0"
                        >
                          <ExternalLink className="w-3.5 h-3.5 shrink-0" />
                          <span className="truncate">{b.nama_asli}</span>
                        </a>
                        <button
                          type="button"
                          disabled={deletingId === b.id}
                          onClick={() => handleDeleteBerkas(b.id)}
                          className="text-rose-500 hover:text-rose-700 shrink-0 disabled:opacity-50"
                          title="Hapus berkas ini"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-slate-400 italic mb-2">Belum ada berkas diunggah.</p>
                )}
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Tambah Berkas Baru (boleh lebih dari satu, maks 1MB per berkas, format{' '}
                  {EKSTENSI_SPD_PD.map((e) => e.toUpperCase()).join('/')})
                </label>
                {editPilihan > 0 && selectedSpd.berkas.length === 0 && uploadingFiles.length === 0 && !editTautan && (
                  <p className="text-[11px] text-amber-600 font-semibold mb-1">
                    Nilai baris ini tetap 0 sampai ada berkas atau tautan — nilai saja tidak cukup.
                  </p>
                )}
                <input
                  type="file"
                  multiple
                  accept={acceptBerkas(EKSTENSI_SPD_PD)}
                  onChange={(e) => setUploadingFiles(Array.from(e.target.files || []))}
                  className="w-full text-xs text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-slate-100 file:text-slate-700 hover:file:bg-slate-200"
                />
                {uploadingFiles.length > 0 && (
                  <p className="text-[11px] text-slate-500 mt-1">
                    {uploadingFiles.length} berkas dipilih, akan diunggah saat disimpan.
                  </p>
                )}
              </div>
            </div>

            {selectedSpd.verifikasi !== 'menunggu' && (
              <p className="text-[11px] text-slate-500">
                Mengubah nilai, tautan, atau berkas membuat keputusan verifikator kembali ke &quot;Menunggu&quot;.
              </p>
            )}

            <div className="flex justify-end space-x-2 pt-3 border-t">
              <button onClick={() => setSelectedSpd(null)} className="px-4 py-2 text-xs font-semibold text-slate-600">
                Batal
              </button>
              <button
                disabled={saving}
                onClick={handleSaveSpd}
                className="px-5 py-2 bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs rounded-xl shadow"
              >
                {saving ? 'Menyimpan...' : 'Simpan SPD'}
              </button>
            </div>

            {/* Verifier Section if user is Verifier */}
            {bisaVerifikasi && (
              <div className="p-4 bg-slate-900 text-white rounded-xl space-y-3">
                <div className="text-xs font-bold text-amber-400 flex items-center space-x-1.5">
                  <ShieldCheck className="w-4 h-4" />
                  <span>Panel Verifikasi Indikator oleh Bapperida</span>
                </div>

                <div className="flex items-center space-x-4 text-xs">
                  <label className="flex items-center space-x-1.5 cursor-pointer">
                    <input
                      type="radio"
                      name="verifSpd"
                      checked={verifDecision === 'diterima'}
                      onChange={() => setVerifDecision('diterima')}
                    />
                    <span>Setujui (Diterima)</span>
                  </label>
                  <label className="flex items-center space-x-1.5 cursor-pointer">
                    <input
                      type="radio"
                      name="verifSpd"
                      checked={verifDecision === 'ditolak'}
                      onChange={() => setVerifDecision('ditolak')}
                    />
                    <span>Tolak (Minta Perbaikan)</span>
                  </label>
                </div>

                <input
                  type="text"
                  placeholder="Catatan verifikator untuk OPD (wajib bila ditolak)..."
                  value={verifCatatan}
                  onChange={(e) => setVerifCatatan(e.target.value)}
                  className="w-full text-xs p-2 bg-slate-800 text-white border border-slate-700 rounded-lg focus:outline-none"
                />

                <button
                  disabled={saving}
                  onClick={handleSaveVerifikasi}
                  className="w-full py-2 bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs rounded-lg shadow"
                >
                  Simpan Keputusan Verifikasi
                </button>
              </div>
            )}

          </div>
        </div>
      )}

    </div>
  );
};
