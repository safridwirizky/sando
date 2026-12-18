import React from 'react';

// Dashboard memakai dua sudut pandang atas indeks yang sama: yang sudah diterima verifikator
// ("terverifikasi") dan klaim mandiri OPD sebelum diperiksa ("klaim").
export type SudutPandang = 'terverifikasi' | 'klaim';

export const PilihSudut: React.FC<{ sudut: SudutPandang; onUbah: (s: SudutPandang) => void }> = ({
  sudut,
  onUbah,
}) => (
  <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs font-semibold">
    {(['terverifikasi', 'klaim'] as const).map((s) => (
      <button
        key={s}
        onClick={() => onUbah(s)}
        className={`px-3 py-1.5 rounded-md transition ${
          sudut === s ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
        }`}
      >
        {s === 'terverifikasi' ? 'Terverifikasi' : 'Klaim OPD'}
      </button>
    ))}
  </div>
);

export interface SegmenSkala {
  dari: number; // batas bawah segmen pada skala 0-100
  sampai: number; // batas atas segmen
  bar: string; // kelas warna latar
  label: string;
}

// Skala 0-100 berwarna dengan penanda posisi indeks. Lebar tiap segmen mengikuti rentang kategorinya,
// sehingga skala IIPD (lima segmen sama lebar) dan IID (tiga segmen tak sama lebar) memakai komponen yang sama.
export const SkalaIndeks: React.FC<{
  indeks: number;
  nama: string;
  segmen: SegmenSkala[];
  tanda: number[];
}> = ({ indeks, nama, segmen, tanda }) => {
  const posisi = Math.min(100, Math.max(0, indeks));
  return (
    <div className="mt-4">
      <div className="relative">
        <div className="flex h-2.5 rounded-full overflow-hidden">
          {segmen.map((s) => (
            <div
              key={s.label}
              title={s.label}
              className={`${s.bar} opacity-80 border-r border-white last:border-r-0`}
              style={{ width: `${s.sampai - s.dari}%` }}
            />
          ))}
        </div>
        <div
          className="absolute -top-1.5 w-0.5 h-5 bg-slate-900 rounded"
          style={{ left: `calc(${posisi}% - 1px)` }}
          title={`${nama} ${indeks.toLocaleString('id-ID', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}
        />
      </div>
      <div className="relative h-4 mt-1.5 text-[10px] text-slate-400 font-medium">
        {tanda.map((t) => (
          <span
            key={t}
            className={`absolute ${t === 0 ? '' : t === 100 ? '-translate-x-full' : '-translate-x-1/2'}`}
            style={{ left: `${t}%` }}
          >
            {t.toLocaleString('id-ID')}
          </span>
        ))}
      </div>
    </div>
  );
};
