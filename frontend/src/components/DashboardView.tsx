import React, { useState } from 'react';
import { OPD, RingkasanStatistik, UserProfile } from '../types';
import { DAFTAR_KATEGORI_IIPD, metaKategori } from '../api';
import {
  Building2,
  CheckCircle2,
  Download,
  FileCheck,
  Info,
  PlusCircle,
  Zap,
} from 'lucide-react';
import { SudutPandang } from './dashboardBersama';
import { DashboardIID } from './DashboardIID';
import { DashboardIIPD } from './DashboardIIPD';

interface DashboardViewProps {
  stats: RingkasanStatistik | null;
  user: UserProfile | null;
  opdList: OPD[];
  // Perangkat Daerah yang dipilih admin/verifikator; null = Kabupaten (IID). Operator selalu PD-nya sendiri.
  opdId: number | null;
  onPilihOpd: (id: number | null) => void;
  onOpenNewInovasi: () => void;
  onNavigateTab: (tab: 'inovasi' | 'spd' | 'spd_pd' | 'rekap') => void;
  onExportCsv: () => void;
}

export const DashboardView: React.FC<DashboardViewProps> = ({
  stats,
  user,
  opdList,
  opdId,
  onPilihOpd,
  onOpenNewInovasi,
  onNavigateTab,
  onExportCsv,
}) => {
  const [sudut, setSudut] = useState<SudutPandang>('terverifikasi');

  if (!stats) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="animate-spin rounded-full h-10 w-10 border-b-2 border-emerald-600"></div>
      </div>
    );
  }

  const bisaVerifikasi = !!user?.bisa_verifikasi;
  const modeIid = stats.mode === 'iid';
  // Operator hanya boleh membuka Satuan Perangkat Daerah bila akunnya Admin OPD.
  const bisaBukaSpd = bisaVerifikasi || !!user?.is_admin_opd;
  const metaVerif = stats.iipd_terverifikasi ? metaKategori(stats.iipd_terverifikasi.kategori) : null;

  return (
    <div className="space-y-6">

      {/* Top Welcome Banner & Actions */}
      <div className="bg-gradient-to-r from-slate-900 via-slate-800 to-slate-900 rounded-2xl p-6 text-white shadow-xl border border-slate-800 relative overflow-hidden">
        <div className="absolute top-0 right-0 -mt-10 -mr-10 w-64 h-64 rounded-full bg-emerald-500/10 blur-3xl pointer-events-none"></div>
        <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div>
            <div className="flex items-center space-x-2 text-emerald-400 text-xs font-bold uppercase tracking-wider mb-2">
              <Zap className="w-4 h-4" />
              <span>
                {modeIid ? 'Monitoring IID Kemendagri' : 'Monitoring IIPD'} &bull; Tahun {stats.tahun}
              </span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold text-white tracking-tight">
              {modeIid
                ? 'Indeks Inovasi Daerah Kabupaten Rote Ndao'
                : stats.opd
                ? stats.opd.nama
                : 'Indeks Inovasi Perangkat Daerah Rote Ndao'}
            </h1>
            <p className="text-slate-300 text-sm mt-1 max-w-2xl">
              {modeIid ? (
                <>
                  Perhitungan otomatis menurut juknis IID Kemendagri: IID = (Skor SPD + rata-rata skor SID + Skor
                  Jumlah Inovasi) &divide; 250 &times; 100.
                </>
              ) : (
                <>
                  Perhitungan otomatis menurut Juknis Indeks Inovasi Perangkat Daerah (IIPD): IIPD = 25,2% &times;
                  Skor SPD + 74,8% &times; Skor SIPD, skala 0&ndash;100.
                </>
              )}
            </p>
          </div>

          {/* Quick Action Buttons */}
          <div className="flex flex-wrap items-center gap-3">
            <button
              onClick={onOpenNewInovasi}
              className="flex items-center space-x-2 px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm shadow-lg shadow-emerald-500/20 transition transform active:scale-95"
            >
              <PlusCircle className="w-4 h-4" />
              <span>Buat Inovasi Baru</span>
            </button>

            {bisaVerifikasi && (
              <button
                onClick={onExportCsv}
                className="flex items-center space-x-2 px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-sm font-semibold transition"
              >
                <Download className="w-4 h-4 text-emerald-400" />
                <span>Ekspor CSV IGA</span>
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Pemilih tampilan (admin/verifikator): IID Kabupaten atau IIPD satu Perangkat Daerah */}
      {bisaVerifikasi && (
        <div className="bg-white rounded-2xl px-5 py-4 border border-slate-200 shadow-sm flex flex-col sm:flex-row sm:items-center gap-3">
          <label htmlFor="pilih-opd-dashboard" className="text-xs font-bold text-slate-700 shrink-0">
            Tampilkan indeks:
          </label>
          <select
            id="pilih-opd-dashboard"
            value={opdId ?? ''}
            onChange={(e) => onPilihOpd(e.target.value ? Number(e.target.value) : null)}
            className="flex-1 min-w-0 w-full text-xs p-2.5 border border-slate-200 rounded-xl bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
          >
            <option value="">IID Kabupaten Rote Ndao (seluruh daerah)</option>
            {opdList.map((o) => (
              <option key={o.id} value={o.id}>
                IIPD &mdash; {o.nama}
              </option>
            ))}
          </select>
        </div>
      )}

      {/* Indeks: IID Kabupaten (admin/verifikator) atau IIPD satu Perangkat Daerah */}
      {modeIid ? (
        <DashboardIID stats={stats} sudut={sudut} onUbahSudut={setSudut} onNavigateTab={onNavigateTab} />
      ) : stats.iipd_terverifikasi && stats.iipd_klaim ? (
        <>
          <DashboardIIPD
            stats={stats}
            sudut={sudut}
            onUbahSudut={setSudut}
            bisaBukaSpd={bisaBukaSpd}
            onNavigateTab={onNavigateTab}
          />

          {/* Kategori IIPD (juknis Bab XI) */}
          <div className="bg-white rounded-2xl px-5 py-4 border border-slate-200 shadow-sm">
            <div className="text-xs font-bold text-slate-700 mb-2">Kategori IIPD (juknis Bab XI)</div>
            <div className="flex flex-wrap gap-2">
              {DAFTAR_KATEGORI_IIPD.map((kat) => (
                <span
                  key={kat.label}
                  className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${kat.badge} ${
                    metaVerif?.label === kat.label ? 'ring-2 ring-offset-1 ring-slate-400' : ''
                  }`}
                >
                  {kat.label} &middot; {kat.rentang}
                </span>
              ))}
            </div>
          </div>
        </>
      ) : (
        <div className="bg-amber-50 border border-amber-200 rounded-2xl p-5 text-xs text-amber-900 flex items-start space-x-3">
          <Info className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" />
          <span>
            Akun ini belum dikaitkan dengan Perangkat Daerah, sehingga IIPD tidak dapat dihitung. Hubungi
            administrator untuk mengaitkan akun Anda dengan Perangkat Daerah.
          </span>
        </div>
      )}

      {/* Metrics Row */}
      <div className="grid grid-cols-2 sm:grid-cols-2 lg:grid-cols-4 gap-4">

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex items-center space-x-3">
          <div className="p-3 bg-blue-50 text-blue-600 rounded-lg">
            <FileCheck className="w-5 h-5" />
          </div>
          <div>
            <div className="text-xs text-slate-500 font-semibold">Total Inovasi</div>
            <div className="text-2xl font-extrabold text-slate-900">{stats.total_inovasi}</div>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex items-center space-x-3">
          <div className="p-3 bg-emerald-50 text-emerald-600 rounded-lg">
            <CheckCircle2 className="w-5 h-5" />
          </div>
          <div>
            <div className="text-xs text-slate-500 font-semibold">Terverifikasi</div>
            <div className="text-2xl font-extrabold text-emerald-600">{stats.terverifikasi}</div>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex items-center space-x-3">
          <div className="p-3 bg-purple-50 text-purple-600 rounded-lg">
            <Zap className="w-5 h-5" />
          </div>
          <div>
            <div
              className="text-xs text-slate-500 font-semibold"
              title={
                modeIid
                  ? 'Inovasi layak yang juga memenuhi syarat umur IID (mulai diterapkan dalam jendela dua tahun penilaian).'
                  : 'Inovasi dengan rancang bangun minimal 300 kata dan indikator mandatori SIPD terisi.'
              }
            >
              {modeIid ? 'Memenuhi Syarat IID' : 'Memenuhi Syarat'}
            </div>
            <div className="text-2xl font-extrabold text-purple-600">{stats.layak}</div>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex items-center space-x-3">
          <div className="p-3 bg-amber-50 text-amber-600 rounded-lg">
            <Building2 className="w-5 h-5" />
          </div>
          <div>
            <div className="text-xs text-slate-500 font-semibold">OPD Lapor</div>
            <div className="text-2xl font-extrabold text-slate-900">{stats.opd_terlibat}</div>
          </div>
        </div>

      </div>

      {/* Breakdown Lists Row */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">

        {/* Tahapan Inovasi */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200 shadow-sm">
          <h3 className="text-sm font-bold text-slate-900 mb-4 flex items-center justify-between">
            <span>Inovasi Menurut Tahapan</span>
            <button
              onClick={() => onNavigateTab('inovasi')}
              className="text-xs text-emerald-600 font-semibold hover:underline"
            >
              Lihat Semua &rarr;
            </button>
          </h3>
          <div className="space-y-3">
            {stats.per_tahapan.map((t) => {
              const pct = stats.total_inovasi ? Math.round((t.jumlah / stats.total_inovasi) * 100) : 0;
              return (
                <div key={t.label} className="space-y-1">
                  <div className="flex justify-between text-xs font-semibold">
                    <span className="text-slate-700">{t.label}</span>
                    <span className="text-slate-900">{t.jumlah} ({pct}%)</span>
                  </div>
                  <div className="w-full bg-slate-100 rounded-full h-2">
                    <div
                      className="bg-emerald-500 h-2 rounded-full transition-all duration-500"
                      style={{ width: `${pct}%` }}
                    ></div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Bentuk Inovasi */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200 shadow-sm">
          <h3 className="text-sm font-bold text-slate-900 mb-4 flex items-center justify-between">
            <span>Inovasi Menurut Bentuk</span>
            <button
              onClick={() => onNavigateTab('inovasi')}
              className="text-xs text-emerald-600 font-semibold hover:underline"
            >
              Lihat Semua &rarr;
            </button>
          </h3>
          <div className="space-y-3">
            {stats.per_bentuk.map((b) => {
              const pct = stats.total_inovasi ? Math.round((b.jumlah / stats.total_inovasi) * 100) : 0;
              return (
                <div key={b.label} className="space-y-1">
                  <div className="flex justify-between text-xs font-semibold">
                    <span className="text-slate-700 truncate max-w-[220px]">{b.label}</span>
                    <span className="text-slate-900">{b.jumlah} ({pct}%)</span>
                  </div>
                  <div className="w-full bg-slate-100 rounded-full h-2">
                    <div
                      className="bg-blue-500 h-2 rounded-full transition-all duration-500"
                      style={{ width: `${pct}%` }}
                    ></div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

      </div>

    </div>
  );
};
