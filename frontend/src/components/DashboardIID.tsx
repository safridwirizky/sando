import React from 'react';
import { RingkasanStatistik } from '../types';
import { DAFTAR_KATEGORI_IID, DAFTAR_KATEGORI_IIPD, angka, metaKategoriIID } from '../api';
import { AlertTriangle, Check, CheckCircle2, Trophy, XCircle } from 'lucide-react';
import { PilihSudut, SkalaIndeks, SudutPandang } from './dashboardBersama';

interface DashboardIIDProps {
  stats: RingkasanStatistik;
  sudut: SudutPandang;
  onUbahSudut: (s: SudutPandang) => void;
  onNavigateTab: (tab: 'inovasi' | 'spd' | 'rekap') => void;
}

// Segmen skala IID: Kurang Inovatif 0,01-40, Inovatif 40,01-65, Sangat Inovatif 65,01-100.
const SEGMEN_IID = [
  { dari: 0, sampai: 40, bar: 'bg-amber-500', label: 'Kurang Inovatif (≥ 0,01)' },
  { dari: 40, sampai: 65, bar: 'bg-sky-500', label: 'Inovatif (≥ 40,01)' },
  { dari: 65, sampai: 100, bar: 'bg-emerald-500', label: 'Sangat Inovatif (≥ 65,01)' },
];

// IID Kabupaten Rote Ndao menurut juknis IID Kemendagri (Surat BSKDN Bab XI.B), ditampilkan kepada
// admin/verifikator: IID = (Skor SPD + rata-rata skor SID + skor Jumlah Inovasi) / 250 x 100.
export const DashboardIID: React.FC<DashboardIIDProps> = ({ stats, sudut, onUbahSudut, onNavigateTab }) => {
  const pVerif = stats.iid_terverifikasi;
  const pKlaim = stats.iid_klaim;
  if (!pVerif || !pKlaim) return null;
  const p = sudut === 'terverifikasi' ? pVerif : pKlaim;
  const totalYandas = p.yandas_terisi.length + p.yandas_kosong.length;
  const totalPd = stats.sebaran_kategori.reduce((jumlah, s) => jumlah + s.jumlah, 0);

  return (
    <>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white rounded-2xl p-6 shadow-sm border border-slate-200 flex flex-col justify-between">
          <div>
            <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
              <h2 className="text-lg font-bold text-slate-900 flex items-center space-x-2">
                <Trophy className="w-5 h-5 text-amber-500" />
                <span>Indeks Inovasi Daerah (IID) Kabupaten</span>
              </h2>
              <PilihSudut sudut={sudut} onUbah={onUbahSudut} />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-6 items-center my-2">
              {/* Big Score Meter */}
              <div className="bg-slate-50 rounded-xl p-5 border border-slate-100 text-center">
                <div className="text-xs text-slate-500 font-bold uppercase tracking-wider mb-1">
                  {sudut === 'terverifikasi' ? 'IID Terverifikasi' : 'IID Klaim Mandiri'}
                </div>
                <div className="text-5xl font-black text-slate-900 tracking-tight">{angka(p.indeks)}</div>
                <div className="text-xs text-slate-400 mt-1">
                  Skor total {angka(p.skor_total)} / {p.skor_total_maks}
                </div>
                <div className="mt-3 inline-block">
                  <span
                    className={`px-3 py-1 rounded-full text-xs font-bold tracking-wide border ${metaKategoriIID(p.kategori).badge}`}
                  >
                    Kategori: {p.kategori}
                  </span>
                </div>
              </div>

              {/* Perbandingan klaim vs terverifikasi */}
              <div className="space-y-3">
                <div
                  className={`p-3.5 rounded-xl border ${
                    sudut === 'terverifikasi' ? 'bg-emerald-50/60 border-emerald-100' : 'bg-slate-50 border-slate-100'
                  }`}
                >
                  <div className="text-xs font-semibold text-slate-600">IID terverifikasi Bapperida</div>
                  <div className="flex items-baseline space-x-2 mt-0.5">
                    <span className="text-2xl font-extrabold text-slate-800">{angka(pVerif.indeks)}</span>
                    <span className="text-xs text-slate-500">({pVerif.kategori})</span>
                  </div>
                  <p className="text-[11px] text-slate-400 mt-1">
                    Hanya inovasi terverifikasi yang layak dan memenuhi syarat umur, dengan indikator yang diterima
                    verifikator.
                  </p>
                </div>
                <div
                  className={`p-3.5 rounded-xl border ${
                    sudut === 'klaim' ? 'bg-emerald-50/60 border-emerald-100' : 'bg-slate-50 border-slate-100'
                  }`}
                >
                  <div className="text-xs font-semibold text-slate-600">IID klaim mandiri OPD</div>
                  <div className="flex items-baseline space-x-2 mt-0.5">
                    <span className="text-2xl font-extrabold text-slate-800">{angka(pKlaim.indeks)}</span>
                    <span className="text-xs text-slate-500">({pKlaim.kategori})</span>
                  </div>
                  <p className="text-[11px] text-slate-400 mt-1">
                    Sebelum verifikasi dan eliminasi inovasi yang belum layak.
                  </p>
                </div>
              </div>
            </div>

            <SkalaIndeks indeks={p.indeks} nama="IID" segmen={SEGMEN_IID} tanda={[0, 40, 65, 100]} />
          </div>

          {/* Rincian perhitungan */}
          <div className="pt-5 mt-5 border-t border-slate-100">
            <h3 className="text-xs font-bold text-slate-700 uppercase tracking-wider mb-2">
              Rincian Perhitungan ({sudut === 'terverifikasi' ? 'terverifikasi' : 'klaim'})
            </h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="text-slate-400 font-semibold">
                  <tr>
                    <th className="py-1.5 pr-3">Komponen</th>
                    <th className="py-1.5 pl-3 text-right">Skor</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  <tr>
                    <td className="py-2 pr-3">
                      <div className="font-semibold text-slate-900">Satuan Pemerintah Daerah (SPD)</div>
                      <div className="text-[11px] text-slate-400">15 indikator tingkat kabupaten (20 baris), nilai 0&ndash;3</div>
                    </td>
                    <td className="py-2 pl-3 text-right font-semibold">
                      {angka(p.skor_spd)} / {p.skor_spd_maks}
                    </td>
                  </tr>
                  <tr>
                    <td className="py-2 pr-3">
                      <div className="font-semibold text-slate-900">Rata-rata skor SID</div>
                      <div className="text-[11px] text-slate-400">
                        jumlah skor 20 indikator tiap inovasi &divide; MAKS({p.pembagi_minimal}, {p.jumlah_inovasi}) = {p.pembagi}
                      </div>
                    </td>
                    <td className="py-2 pl-3 text-right font-semibold">{angka(p.rata_kematangan)} / 111</td>
                  </tr>
                  <tr>
                    <td className="py-2 pr-3">
                      <div className="font-semibold text-slate-900">Skor Jumlah Inovasi</div>
                      <div className="text-[11px] text-slate-400">
                        MIN({p.jumlah_inovasi}, 200) &times; 0,38 &mdash; hanya bila urusan pelayanan dasar terpenuhi
                      </div>
                    </td>
                    <td className="py-2 pl-3 text-right font-semibold">
                      {angka(p.skor_jumlah_inovasi)} / {p.skor_jumlah_inovasi_maks}
                    </td>
                  </tr>
                  <tr className="bg-slate-50">
                    <td className="py-2 pr-3 font-bold text-slate-900">
                      Skor total &rarr; IID = skor total &divide; {p.skor_total_maks} &times; 100
                    </td>
                    <td className="py-2 pl-3 text-right font-black text-slate-900">
                      {angka(p.skor_total)} &rarr; {angka(p.indeks)}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* Syarat IID */}
        <div className="bg-slate-900 text-white rounded-2xl p-6 shadow-sm border border-slate-800 flex flex-col justify-between">
          <div>
            <h3 className="text-base font-bold text-white flex items-center space-x-2 mb-3">
              <AlertTriangle className="w-5 h-5 text-amber-400" />
              <span>Syarat Mutlak IID Kemendagri</span>
            </h3>

            {/* Urusan Yandas Status */}
            <div className="mb-4 space-y-2">
              <div className="flex items-start justify-between gap-3 text-xs">
                <span className="text-slate-300 font-medium">Urusan Wajib Pelayanan Dasar</span>
                <span className={`font-bold text-right ${p.yandas_kurang === 0 ? 'text-emerald-400' : 'text-amber-400'}`}>
                  {p.yandas_terpenuhi} dari {totalYandas} tercakup (min. {p.yandas_minimal})
                </span>
              </div>

              {p.yandas_kurang > 0 ? (
                <div className="p-3 bg-amber-500/10 border border-amber-500/20 rounded-xl text-xs text-amber-200">
                  <p className="font-semibold text-amber-300 mb-1">
                    &bull; Kurang {p.yandas_kurang} urusan pelayanan dasar!
                  </p>
                  <p className="text-[11px] text-slate-300">
                    Bila kurang dari {p.yandas_minimal} urusan wajib, seluruh{' '}
                    <b>{p.skor_jumlah_inovasi_maks} poin</b> skor Jumlah Inovasi menjadi NOL.
                  </p>
                </div>
              ) : (
                <div className="p-2.5 bg-emerald-500/10 border border-emerald-500/20 rounded-xl text-xs text-emerald-300 flex items-center space-x-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                  <span>Sebaran urusan wajib pelayanan dasar sudah memenuhi minimal {p.yandas_minimal} urusan.</span>
                </div>
              )}
            </div>

            {/* Urusan Yandas Checklist */}
            <div className="space-y-1.5 text-xs">
              <span className="text-slate-400 font-semibold block text-[11px] uppercase tracking-wider">
                Checklist {totalYandas} urusan pelayanan dasar:
              </span>
              {/* Satu kolom dan tanpa pemotongan: nama urusan panjang ("Ketenteraman, Ketertiban Umum, dan
                  Perlindungan Masyarakat") harus terbaca utuh, bukan terpotong di kartu yang sempit. */}
              <div className="grid grid-cols-1 gap-1.5 text-[11px]">
                {p.yandas_terisi.map((u) => (
                  <div key={u} className="flex items-start space-x-1.5 text-emerald-300">
                    <Check className="w-3.5 h-3.5 mt-px shrink-0 text-emerald-400" />
                    <span className="leading-snug">{u}</span>
                  </div>
                ))}
                {p.yandas_kosong.map((u) => (
                  <div key={u} className="flex items-start space-x-1.5 text-slate-500 line-through">
                    <XCircle className="w-3.5 h-3.5 mt-px shrink-0 text-slate-600" />
                    <span className="leading-snug">{u}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="mt-4 p-2.5 bg-slate-800/60 border border-slate-700 rounded-xl text-[11px] space-y-1">
              <div className="flex items-center justify-between">
                <span>Inovasi Penerapan yang dihitung</span>
                <span className="font-bold text-white">{p.jumlah_inovasi}</span>
              </div>
              <div className="flex items-center justify-between">
                <span>Pembagi minimal tahun ini</span>
                <span className="font-bold text-white">{p.pembagi_minimal} inovasi</span>
              </div>
              {p.jendela_umur && (
                <div className="flex items-start justify-between gap-3">
                  <span>Syarat umur (mulai diterapkan)</span>
                  <span className="font-bold text-white text-right">{p.jendela_umur}</span>
                </div>
              )}
              {p.di_luar_jendela > 0 && (
                <div className="flex items-center justify-between text-amber-300">
                  <span>Di luar jendela umur (tidak dihitung)</span>
                  <span className="font-bold">{p.di_luar_jendela}</span>
                </div>
              )}
              {p.bukan_penerapan > 0 && (
                <div className="flex items-center justify-between">
                  <span>Inisiatif / Uji Coba (tidak dihitung)</span>
                  <span className="font-bold text-white">{p.bukan_penerapan}</span>
                </div>
              )}
            </div>
          </div>

          <div className="pt-4 border-t border-slate-800 mt-4 space-y-2 text-xs text-slate-400">
            <div className="flex items-center justify-between">
              <span>Slot pembagi kosong:</span>
              <span className="font-bold text-white">{p.kursi_kosong} inovasi</span>
            </div>
            <div className="flex items-center justify-between">
              <span>Skor SPD kabupaten</span>
              <button onClick={() => onNavigateTab('spd')} className="font-bold text-emerald-400 hover:underline">
                {angka(p.skor_spd)} &rarr; Satuan Pemerintah Daerah
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Kategori IID */}
      <div className="bg-white rounded-2xl px-5 py-4 border border-slate-200 shadow-sm">
        <div className="text-xs font-bold text-slate-700 mb-2">Kategori IID Kemendagri (Bab XI.B)</div>
        <div className="flex flex-wrap gap-2">
          {DAFTAR_KATEGORI_IID.map((kat) => (
            <span
              key={kat.label}
              className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${kat.badge} ${
                pVerif.kategori === kat.label ? 'ring-2 ring-offset-1 ring-slate-400' : ''
              }`}
            >
              {kat.label} &middot; {kat.rentang}
            </span>
          ))}
        </div>
      </div>

      {/* Sebaran kategori IIPD tiap Perangkat Daerah */}
      <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-200 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-slate-900 flex items-center space-x-2">
              <Trophy className="w-5 h-5 text-amber-500" />
              <span>Sebaran Kategori IIPD Perangkat Daerah</span>
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Berdasarkan IIPD terverifikasi {totalPd} Perangkat Daerah aktif
              {stats.opd_belum_lapor > 0 && <>, termasuk {stats.opd_belum_lapor} yang belum melapor inovasi (skor 0)</>}
              . Pilih satu Perangkat Daerah di atas untuk melihat rincian IIPD-nya.
            </p>
          </div>
          <button onClick={() => onNavigateTab('rekap')} className="text-xs text-emerald-600 font-semibold hover:underline">
            Lihat Rekap OPD &rarr;
          </button>
        </div>

        <div className="space-y-3">
          {DAFTAR_KATEGORI_IIPD.map((kat) => {
            const jumlah = stats.sebaran_kategori.find((s) => s.label === kat.label)?.jumlah ?? 0;
            const pct = totalPd ? Math.round((jumlah / totalPd) * 100) : 0;
            return (
              <div key={kat.label} className="space-y-1">
                <div className="flex justify-between text-xs font-semibold">
                  <span className="text-slate-700">
                    {kat.label} <span className="text-slate-400 font-medium">({kat.rentang})</span>
                  </span>
                  <span className="text-slate-900">
                    {jumlah} PD ({pct}%)
                  </span>
                </div>
                <div className="w-full bg-slate-100 rounded-full h-2">
                  <div className={`${kat.bar} h-2 rounded-full transition-all duration-500`} style={{ width: `${pct}%` }}></div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </>
  );
};
