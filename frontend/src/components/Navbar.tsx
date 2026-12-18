import React, { useEffect, useRef } from 'react';
import { UserProfile } from '../types';
import {
  LayoutDashboard,
  Lightbulb,
  Landmark,
  Building,
  BarChart3,
  LogIn,
  LogOut,
  ShieldCheck,
  User,
  UserCog,
  Gauge,
} from 'lucide-react';

export type TabAktif = 'dashboard' | 'inovasi' | 'spd' | 'spd_pd' | 'rekap' | 'akun' | 'monitoring';

interface NavbarProps {
  user: UserProfile | null;
  tahun: number | null;
  activeTab: TabAktif;
  setActiveTab: (tab: TabAktif) => void;
  onOpenLogin: () => void;
  onLogout: () => void;
}

interface ItemTab {
  id: TabAktif;
  label: string; // nama lengkap (layar lebar dan tooltip)
  pendek: string; // nama ringkas (layar sedang dan bilah bawah ponsel)
  ikon: React.ComponentType<{ className?: string }>;
}

const DAFTAR_TAB: ItemTab[] = [
  { id: 'dashboard', label: 'Dashboard', pendek: 'Dashboard', ikon: LayoutDashboard },
  { id: 'inovasi', label: 'Inovasi Daerah', pendek: 'Inovasi', ikon: Lightbulb },
  { id: 'spd', label: 'Satuan Pemerintah Daerah', pendek: 'SPD Pemda', ikon: Landmark },
  { id: 'spd_pd', label: 'Satuan Perangkat Daerah', pendek: 'SPD OPD', ikon: Building },
  { id: 'rekap', label: 'Rekap OPD', pendek: 'Rekap', ikon: BarChart3 },
  { id: 'monitoring', label: 'Monitoring', pendek: 'Monitor', ikon: Gauge },
  { id: 'akun', label: 'Kelola Akun', pendek: 'Akun', ikon: UserCog },
];

// Halaman yang boleh dibuka tiap jenis akun. Satuan Pemerintah Daerah (IID kabupaten) hanya untuk
// admin/verifikator. Satuan Perangkat Daerah (per OPD, IIPD) untuk admin/verifikator dan untuk operator
// yang akunnya ditandai Admin OPD -- operator lain tidak melihatnya sama sekali.
export function tabDiizinkan(user: UserProfile | null, tab: TabAktif): boolean {
  if (!user) return false;
  switch (tab) {
    case 'dashboard':
    case 'inovasi':
      return true;
    case 'spd_pd':
      return user.bisa_verifikasi || user.is_admin_opd;
    default: // spd, rekap, monitoring, akun
      return user.bisa_verifikasi;
  }
}

export const Navbar: React.FC<NavbarProps> = ({
  user,
  tahun,
  activeTab,
  setActiveTab,
  onOpenLogin,
  onLogout,
}) => {
  const tabTampil = DAFTAR_TAB.filter((t) => tabDiizinkan(user, t.id));

  // Bilah tab ponsel/tablet bisa digeser (tujuh tab admin tidak muat di layar ponsel dengan label yang
  // terbaca). Tab yang sedang aktif selalu dibawa ke tengah supaya tidak tersembunyi di luar layar.
  const bilahRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const bilah = bilahRef.current;
    const aktifEl = bilah?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!bilah || !aktifEl) return;
    const tengah = aktifEl.offsetLeft - (bilah.clientWidth - aktifEl.offsetWidth) / 2;
    bilah.scrollTo?.({ left: Math.max(0, tengah), behavior: 'smooth' });
  }, [activeTab, tabTampil.length]);

  return (
    <header className="sticky top-0 z-30 bg-slate-900 text-white shadow-md border-b border-slate-800">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16 gap-3">

          {/* Brand Logo & Title */}
          <div className="flex items-center space-x-3 cursor-pointer min-w-0" onClick={() => setActiveTab('dashboard')}>
            <img
              src="/maskot.ico"
              alt="Maskot SANDO"
              className="w-10 h-10 rounded-lg object-cover shadow-lg shadow-emerald-500/20 shrink-0"
            />
            <div className="min-w-0">
              <div className="flex items-center space-x-2">
                <span className="font-extrabold text-lg tracking-tight text-white">SANDO</span>
                {tahun && (
                  <span className="text-xs bg-emerald-500/20 text-emerald-400 font-semibold px-2 py-0.5 rounded border border-emerald-500/30">
                    IGA {tahun}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-400 font-medium hidden sm:block truncate">
                Kabupaten Rote Ndao &bull; Nusa Tenggara Timur
              </p>
            </div>
          </div>

          {/* User Profile & Auth Controls */}
          <div className="flex items-center space-x-3 shrink-0">
            {user ? (
              <div className="flex items-center space-x-3">
                <div className="text-right hidden sm:block">
                  <div className="flex items-center justify-end space-x-1.5 text-xs font-semibold text-white">
                    {user.bisa_verifikasi ? (
                      <ShieldCheck className="w-3.5 h-3.5 text-amber-400" />
                    ) : (
                      <User className="w-3.5 h-3.5 text-emerald-400" />
                    )}
                    <span>{user.nama}</span>
                  </div>
                  <p className="text-[11px] text-slate-400">
                    {user.opd ? user.opd.singkatan || user.opd.kode : 'Verifikator Pemkab'}
                    {user.is_admin_opd && <span className="text-emerald-400 font-semibold"> &bull; Admin OPD</span>}
                  </p>
                </div>
                <button
                  onClick={onLogout}
                  title="Keluar Sesi"
                  className="flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white border border-slate-700 transition"
                >
                  <LogOut className="w-3.5 h-3.5 text-rose-400" />
                  <span className="hidden sm:inline">Keluar</span>
                </button>
              </div>
            ) : (
              <button
                onClick={onOpenLogin}
                className="flex items-center space-x-2 px-4 py-2 rounded-lg text-sm font-semibold bg-emerald-500 hover:bg-emerald-400 text-slate-950 transition shadow-sm"
              >
                <LogIn className="w-4 h-4" />
                <span>Masuk Akun</span>
              </button>
            )}
          </div>

        </div>

        {/* Navigation Links (layar lebar, >= 1024 px): baris tersendiri agar tujuh halaman tidak berdesakan
            dengan merek dan akun. Nama lengkap tampil mulai 1280 px; di bawah itu memakai nama ringkas.
            Layar yang lebih sempit memakai bilah tab di bawahnya. */}
        {user && (
          <nav
            aria-label="Halaman utama"
            className="hidden lg:flex items-center gap-1 overflow-x-auto pb-2 -mx-1 px-1"
          >
            {tabTampil.map((t) => {
              const Ikon = t.ikon;
              const aktif = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  onClick={() => setActiveTab(t.id)}
                  title={t.label}
                  aria-current={aktif ? 'page' : undefined}
                  className={`flex items-center space-x-2 px-3 py-2 rounded-lg text-sm font-semibold whitespace-nowrap transition-all ${
                    aktif
                      ? 'bg-emerald-500 text-slate-950 shadow-sm'
                      : 'text-slate-300 hover:text-white hover:bg-slate-800'
                  }`}
                >
                  <Ikon className="w-4 h-4 shrink-0" />
                  <span className="hidden xl:inline">{t.label}</span>
                  <span className="xl:hidden">{t.pendek}</span>
                </button>
              );
            })}
          </nav>
        )}
      </div>

      {/* Bilah tab ponsel dan tablet (< 1024 px): digeser ke samping bila tab tidak muat; tab terakhir yang
          terpotong di tepi layar menjadi petunjuk bahwa masih ada tab lain. */}
      {user && (
        <div
          ref={bilahRef}
          aria-label="Halaman utama"
          className="lg:hidden relative flex items-center gap-1 bg-slate-950 border-t border-slate-800 px-2 py-1.5 text-[11px] md:text-xs overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {tabTampil.map((t) => {
            const Ikon = t.ikon;
            const aktif = activeTab === t.id;
            return (
              <button
                key={t.id}
                onClick={() => setActiveTab(t.id)}
                title={t.label}
                aria-current={aktif ? 'page' : undefined}
                className={`flex flex-col items-center flex-1 min-w-[64px] py-1 px-1.5 whitespace-nowrap ${
                  aktif ? 'text-emerald-400 font-bold' : 'text-slate-400'
                }`}
              >
                <Ikon className="w-4 h-4 mb-0.5" />
                <span>{t.pendek}</span>
              </button>
            );
          })}
        </div>
      )}
    </header>
  );
};
