import React from 'react';
import { RingkasanStatistik } from '../types';
import { DAFTAR_KATEGORI_IIPD, angka, metaKategori } from '../api';
import { AlertTriangle, Trophy } from 'lucide-react';
import { PilihSudut, SkalaIndeks, SudutPandang } from './dashboardBersama';

interface DashboardIIPDProps {
  stats: RingkasanStatistik;
  sudut: SudutPandang;
  onUbahSudut: (s: SudutPandang) => void;
  // Admin/verifikator, atau operator Admin OPD: boleh membuka halaman Satuan Perangkat Daerah.
  bisaBukaSpd: boolean;
  onNavigateTab: (tab: 'inovasi' | 'spd_pd') => void;
}

const SEGMEN_IIPD = DAFTAR_KATEGORI_IIPD.map((k, i) => ({
  dari: i * 20,
  sampai: (i + 1) * 20,
  bar: k.bar,
  label: `${k.label} (${k.rentang})`,
}));

// IIPD satu Perangkat Daerah: IIPD = 25,2% x Skor SPD + 74,8% x Skor SIPD (juknis IIPD Bab XI). Dihitung dari
// inovasi tahap Penerapan saja, dengan pembagi MAKS(2, n).
export const DashboardIIPD: React.FC<DashboardIIPDProps> = ({
  stats,
  sudut,
  onUbahSudut,
  bisaBukaSpd,
  onNavigateTab,
}) => {
  const pVerif = stats.iipd_terverifikasi;
  const pKlaim = stats.iipd_klaim;
  if (!pVerif || !pKlaim) return null;
  const p = sudut === 'terverifikasi' ? pVerif : pKlaim;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <div className="lg:col-span-2 bg-white rounded-2xl p-6 shadow-sm border border-slate-200 flex flex-col justify-between">
        <div>
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <h2 className="text-lg font-bold text-slate-900 flex items-center space-x-2">
              <Trophy className="w-5 h-5 text-amber-500" />
              <span>Indeks Inovasi Perangkat Daerah (IIPD)</span>
            </h2>
            <PilihSudut sudut={sudut} onUbah={onUbahSudut} />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6 items-center my-2">
            {/* Big Score Meter */}
            <div className="bg-slate-50 rounded-xl p-5 border border-slate-100 text-center">
              <div className="text-xs text-slate-500 font-bold uppercase tracking-wider mb-1">
                {sudut === 'terverifikasi' ? 'IIPD Terverifikasi' : 'IIPD Klaim Mandiri'}
              </div>
              <div className="text-5xl font-black text-slate-900 tracking-tight">{angka(p.indeks)}</div>
              <div className="text-xs text-slate-400 mt-1">dari skala 0 &ndash; 100</div>
              <div className="mt-3 inline-block">
                <span
                  className={`px-3 py-1 rounded-full text-xs font-bold tracking-wide border ${metaKategori(p.kategori).badge}`}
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
                <div className="text-xs font-semibold text-slate-600">IIPD terverifikasi Bapperida</div>
                <div className="flex items-baseline space-x-2 mt-0.5">
                  <span className="text-2xl font-extrabold text-slate-800">{angka(pVerif.indeks)}</span>
                  <span className="text-xs text-slate-500">({pVerif.kategori})</span>
                </div>
                <p className="text-[11px] text-slate-400 mt-1">
                  Hanya inovasi terverifikasi yang layak dan indikator yang diterima verifikator.
                </p>
              </div>
              <div
                className={`p-3.5 rounded-xl border ${
                  sudut === 'klaim' ? 'bg-emerald-50/60 border-emerald-100' : 'bg-slate-50 border-slate-100'
                }`}
              >
                <div className="text-xs font-semibold text-slate-600">IIPD klaim mandiri OPD</div>
                <div className="flex items-baseline space-x-2 mt-0.5">
                  <span className="text-2xl font-extrabold text-slate-800">{angka(pKlaim.indeks)}</span>
                  <span className="text-xs text-slate-500">({pKlaim.kategori})</span>
                </div>
                <p className="text-[11px] text-slate-400 mt-1">
                  Sebelum verifikasi: semua inovasi tahap Penerapan dengan nilai yang sudah diisi.
                </p>
              </div>
            </div>
          </div>

          <SkalaIndeks indeks={p.indeks} nama="IIPD" segmen={SEGMEN_IIPD} tanda={[0, 20, 40, 60, 80, 100]} />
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
                  <th className="py-1.5 px-3 text-right">Nilai</th>
                  <th className="py-1.5 px-3 text-right">Skor (0&ndash;100)</th>
                  <th className="py-1.5 px-3 text-right">Bobot</th>
                  <th className="py-1.5 pl-3 text-right">Kontribusi</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-slate-700">
                <tr>
                  <td className="py-2 pr-3">
                    <div className="font-semibold text-slate-900">Satuan Perangkat Daerah (SPD)</div>
                    <div className="text-[11px] text-slate-400">6 indikator ekosistem, nilai 0&ndash;4</div>
                  </td>
                  <td className="py-2 px-3 text-right">
                    {p.nilai_spd} / {p.nilai_spd_maks}
                  </td>
                  <td className="py-2 px-3 text-right font-semibold">{angka(p.skor_spd)}</td>
                  <td className="py-2 px-3 text-right">{angka(p.bobot_spd, 1)}%</td>
                  <td className="py-2 pl-3 text-right font-bold text-slate-900">{angka(p.kontribusi_spd)}</td>
                </tr>
                <tr>
                  <td className="py-2 pr-3">
                    <div className="font-semibold text-slate-900">Satuan Inovasi Perangkat Daerah (SIPD)</div>
                    <div className="text-[11px] text-slate-400">
                      rata-rata skor 20 indikator ({angka(p.rata_skor_sipd)} / 111, dibagi {p.pembagi}) + jumlah
                      inovasi ({angka(p.skor_jumlah_inovasi)} / {p.skor_jumlah_inovasi_maks})
                    </div>
                  </td>
                  <td className="py-2 px-3 text-right">
                    {angka(p.skor_sipd_mentah)} / {p.skor_sipd_maks}
                  </td>
                  <td className="py-2 px-3 text-right font-semibold">{angka(p.skor_sipd)}</td>
                  <td className="py-2 px-3 text-right">{angka(p.bobot_sipd, 1)}%</td>
                  <td className="py-2 pl-3 text-right font-bold text-slate-900">{angka(p.kontribusi_sipd)}</td>
                </tr>
                <tr className="bg-slate-50">
                  <td className="py-2 pr-3 font-bold text-slate-900" colSpan={4}>
                    IIPD
                  </td>
                  <td className="py-2 pl-3 text-right font-black text-slate-900">{angka(p.indeks)}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-slate-400 mt-2">
            Setiap komponen dihitung dengan presisi penuh dan hanya hasil akhirnya yang dibulatkan dua desimal,
            sehingga jumlah kontribusi yang tampil bisa berbeda 0,01 dari IIPD.
          </p>
        </div>
      </div>

      {/* Catatan perhitungan */}
      <div className="bg-slate-900 text-white rounded-2xl p-6 shadow-sm border border-slate-800 flex flex-col justify-between">
        <div>
          <h3 className="text-base font-bold text-white flex items-center space-x-2 mb-3">
            <AlertTriangle className="w-5 h-5 text-amber-400" />
            <span>Cara Membaca Skor</span>
          </h3>
          <ul className="space-y-2.5 text-xs text-slate-300 list-disc pl-4">
            <li>
              Hanya inovasi tahap <b className="text-white">Penerapan</b> yang dihitung:{' '}
              <b className="text-white">{p.jumlah_inovasi}</b> inovasi
              {p.bukan_penerapan > 0 && (
                <>
                  {' '}
                  &mdash; {p.bukan_penerapan} inovasi lain (Inisiatif atau Uji Coba) belum masuk hitungan
                </>
              )}
              .
            </li>
            <li>
              Rata-rata skor 20 indikator dibagi <b className="text-white">MAKS(2, n) = {p.pembagi}</b>: perangkat
              daerah dengan kurang dari 2 inovasi Penerapan tetap dibagi 2
              {p.kursi_kosong > 0 && <> ({p.kursi_kosong} slot masih kosong)</>}.
            </li>
            <li>
              Tiap inovasi Penerapan menambah <b className="text-white">7,6 poin</b> Jumlah Inovasi, paling banyak 10
              inovasi (76 poin). Kuota tersisa: <b className="text-white">{p.sisa_batas_inovasi}</b> inovasi.
            </li>
            <li>
              Skor SIPD = (rata-rata skor 20 indikator + skor Jumlah Inovasi) &divide; {p.skor_sipd_maks} &times; 100.
              Tidak ada syarat minimal pelayanan dasar maupun batas umur inovasi pada IIPD.
            </li>
            <li>
              Indikator tanpa berkas atau tautan bukti bernilai <b className="text-white">0</b>, baik pada Satuan
              Perangkat Daerah maupun SIPD.
            </li>
            <li>
              Pada tampilan terverifikasi, hanya indikator yang <b className="text-white">diterima</b> verifikator yang
              dihitung, dan hanya dari inovasi berstatus terverifikasi yang layak.
            </li>
          </ul>
        </div>

        <div className="pt-4 border-t border-slate-800 mt-4 space-y-2 text-xs">
          <div className="flex items-center justify-between text-slate-400">
            <span>Skor SPD</span>
            {bisaBukaSpd ? (
              <button onClick={() => onNavigateTab('spd_pd')} className="font-bold text-emerald-400 hover:underline">
                {angka(p.skor_spd)} &rarr; Satuan Perangkat Daerah
              </button>
            ) : (
              <span className="font-bold text-slate-200" title="Hanya Admin OPD yang dapat mengisi Satuan Perangkat Daerah">
                {angka(p.skor_spd)}
              </span>
            )}
          </div>
          <div className="flex items-center justify-between text-slate-400">
            <span>Skor SIPD</span>
            <button onClick={() => onNavigateTab('inovasi')} className="font-bold text-emerald-400 hover:underline">
              {angka(p.skor_sipd)} &rarr; lihat inovasi
            </button>
          </div>
          {!bisaBukaSpd && (
            <p className="text-[11px] text-slate-500">
              Satuan Perangkat Daerah diisi oleh Admin OPD. Hubungi Bapperida bila akun Anda perlu dijadikan Admin OPD.
            </p>
          )}
        </div>
      </div>
    </div>
  );
};
