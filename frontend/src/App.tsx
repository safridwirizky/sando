import React, { useState, useEffect, useRef } from 'react';
import {
  UserProfile,
  RingkasanStatistik,
  InovasiRingkas,
  InovasiDetail,
  OPD,
  NilaiSPD,
  SPDPDData,
  RekapOPD,
  AkunOPD,
} from './types';
import {
  fetchProfile,
  login,
  logout,
  hasilEsaAwal,
  selesaikanLoginEsa,
  pesanGalatEsa,
  fetchRingkasan,
  fetchInovasiList,
  fetchInovasiDetail,
  createInovasi,
  updateInovasi,
  deleteInovasi,
  submitInovasi,
  verifyInovasi,
  updateNilaiBukti,
  uploadBerkasBukti,
  deleteBerkasBukti,
  verifyNilaiBukti,
  fetchSpdPemda,
  updateSpdPemda,
  uploadBerkasSpdPemda,
  deleteBerkasSpdPemda,
  fetchSpdPd,
  updateSpdPd,
  uploadBerkasSpdPd,
  deleteBerkasSpdPd,
  verifySpdPd,
  fetchRekapOpd,
  fetchOpdList,
  exportIgaCsv,
  fetchAkunOpdList,
  createAkunOpd,
  nonaktifkanAkun,
  aktifkanAkun,
  resetSandiAkun,
  ubahAdminOpd,
} from './api';

import { Navbar, TabAktif, tabDiizinkan } from './components/Navbar';
import { DashboardView } from './components/DashboardView';
import { InovasiListView } from './components/InovasiListView';
import { InovasiDetailView } from './components/InovasiDetailView';
import { SPDView } from './components/SPDView';
import { SPDPDView } from './components/SPDPDView';
import { RekapOPDView } from './components/RekapOPDView';
import { KelolaAkunView } from './components/KelolaAkunView';
import { MonitoringView } from './components/MonitoringView';
import { InovasiFormModal } from './components/InovasiFormModal';
import { LoginModal } from './components/LoginModal';

export default function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [activeTab, setActiveTab] = useState<TabAktif>('dashboard');

  // Main state collections
  const [stats, setStats] = useState<RingkasanStatistik | null>(null);
  const [inovasiList, setInovasiList] = useState<InovasiRingkas[]>([]);
  const [opdList, setOpdList] = useState<OPD[]>([]);
  // Satuan Pemerintah Daerah (IID kabupaten) dan Satuan Perangkat Daerah (IIPD, satu PD) dimuat terpisah.
  const [spdPemda, setSpdPemda] = useState<NilaiSPD[] | null>(null);
  const [spdPd, setSpdPd] = useState<SPDPDData | null>(null);
  const [rekapList, setRekapList] = useState<RekapOPD[]>([]);
  const [akunList, setAkunList] = useState<AkunOPD[]>([]);

  // Perangkat Daerah yang dipilih verifikator/admin: satu untuk dashboard (kosong = IID seluruh
  // kabupaten) dan satu untuk tab Satuan Perangkat Daerah (wajib dipilih). Operator selalu PD-nya sendiri.
  const [dashOpdId, setDashOpdId] = useState<number | null>(null);
  const [spdOpdId, setSpdOpdId] = useState<number | null>(null);

  // Selected item detail state
  const [selectedInovasiId, setSelectedInovasiId] = useState<number | null>(null);
  const [selectedInovasiDetail, setSelectedInovasiDetail] = useState<InovasiDetail | null>(null);

  // Modals visibility
  const [showFormModal, setShowFormModal] = useState(false);
  const [editingInovasi, setEditingInovasi] = useState<InovasiDetail | null>(null);
  const [showLoginModal, setShowLoginModal] = useState(false);
  // Pesan yang sudah ada saat modal masuk dibuka (mis. galat dari alur Esa Office).
  const [pesanLogin, setPesanLogin] = useState('');

  const [loading, setLoading] = useState(true);

  // Load initial global application data
  const loadInitialData = async () => {
    setLoading(true);
    try {
      const uProfile = await fetchProfile();
      setUser(uProfile);

      if (!uProfile) {
        // Backend mewajibkan Bearer token di hampir semua endpoint.
        // Tanpa sesi masuk, tidak ada data yang bisa diambil.
        setStats(null);
        setInovasiList([]);
        setOpdList([]);
        setSpdPemda(null);
        setSpdPd(null);
        setRekapList([]);
        setAkunList([]);
        return;
      }

      const [st, list, opds] = await Promise.all([
        fetchRingkasan(uProfile.bisa_verifikasi ? dashOpdId : null),
        fetchInovasiList(),
        fetchOpdList(),
      ]);

      setStats(st);
      setInovasiList(list);
      setOpdList(opds);

      if (uProfile.bisa_verifikasi) {
        const [rkp, akun] = await Promise.all([fetchRekapOpd(), fetchAkunOpdList()]);
        setRekapList(rkp);
        setAkunList(akun);
      } else {
        setRekapList([]);
        setAkunList([]);
      }
    } catch (e) {
      console.error('Failed loading initial data', e);
    } finally {
      setLoading(false);
    }
  };

  // Setelah masuk lewat Esa Office, browser kembali ke sini dengan tiket sekali pakai (atau
  // kode galat) di fragmen alamat; api.ts membacanya sekali saat dimuat. Tiket hanya boleh
  // ditukar sekali, sedangkan React StrictMode menjalankan efek dua kali saat pengembangan,
  // jadi bagian ini dijaga dengan ref supaya tidak ada penukaran kedua yang pasti gagal.
  const awalDijalankan = useRef(false);

  useEffect(() => {
    if (awalDijalankan.current) return;
    awalDijalankan.current = true;

    if (!hasilEsaAwal) {
      loadInitialData();
      return;
    }

    if ('galat' in hasilEsaAwal) {
      setPesanLogin(pesanGalatEsa(hasilEsaAwal.galat));
      setShowLoginModal(true);
      loadInitialData();
      return;
    }

    selesaikanLoginEsa(hasilEsaAwal.tiket)
      .catch((e: any) => {
        setPesanLogin(e?.message || pesanGalatEsa('tiket'));
        setShowLoginModal(true);
      })
      .finally(() => {
        loadInitialData();
      });
  }, []);

  // Halaman yang tidak boleh dibuka akun ini (mis. Satuan Perangkat Daerah bagi operator yang bukan Admin OPD,
  // atau status Admin OPD dicabut saat halamannya terbuka) dialihkan ke dashboard.
  useEffect(() => {
    if (user && !tabDiizinkan(user, activeTab)) setActiveTab('dashboard');
  }, [user?.id, user?.bisa_verifikasi, user?.is_admin_opd, activeTab]);

  // Satuan Pemerintah Daerah (IID kabupaten): satu isian untuk seluruh kabupaten, hanya verifikator/admin.
  useEffect(() => {
    if (!user?.bisa_verifikasi || activeTab !== 'spd') return;
    let dibatalkan = false;
    fetchSpdPemda()
      .then((data) => {
        if (!dibatalkan) setSpdPemda(data);
      })
      .catch((err) => {
        if (dibatalkan) return;
        setSpdPemda(null);
        alert('Gagal memuat data Satuan Pemerintah Daerah: ' + err.message);
      });
    return () => {
      dibatalkan = true;
    };
  }, [activeTab, user?.id, user?.bisa_verifikasi]);

  // Satuan Perangkat Daerah (IIPD) dimuat per Perangkat Daerah ketika halamannya dibuka atau PD yang dipilih
  // berganti. Operator Admin OPD membuka PD-nya sendiri; verifikator/admin harus memilih PD lebih dulu.
  useEffect(() => {
    if (!user || activeTab !== 'spd_pd' || !tabDiizinkan(user, 'spd_pd')) return;
    if (user.bisa_verifikasi && !spdOpdId) {
      setSpdPd(null);
      return;
    }
    let dibatalkan = false;
    fetchSpdPd(user.bisa_verifikasi ? spdOpdId : null)
      .then((data) => {
        if (!dibatalkan) setSpdPd(data);
      })
      .catch((err) => {
        if (dibatalkan) return;
        setSpdPd(null);
        alert('Gagal memuat data Satuan Perangkat Daerah: ' + err.message);
      });
    return () => {
      dibatalkan = true;
    };
  }, [activeTab, user?.id, user?.bisa_verifikasi, user?.is_admin_opd, spdOpdId]);

  // Fetch Innovation Detail whenever an ID is selected
  useEffect(() => {
    if (selectedInovasiId) {
      fetchInovasiDetail(selectedInovasiId)
        .then((detail) => setSelectedInovasiDetail(detail))
        .catch((err) => {
          alert('Gagal memuat rincian inovasi: ' + err.message);
          setSelectedInovasiId(null);
        });
    } else {
      setSelectedInovasiDetail(null);
    }
  }, [selectedInovasiId]);

  // Auth Handlers
  const handleLogin = async (username: string, pass: string) => {
    await login(username, pass);
    setSelectedInovasiId(null);
    setActiveTab('dashboard');
    setDashOpdId(null);
    setSpdOpdId(null);
    setSpdPemda(null);
    setSpdPd(null);
    await loadInitialData();
  };

  const handleLogout = async () => {
    await logout();
    setUser(null);
    setActiveTab('dashboard');
    setDashOpdId(null);
    setSpdOpdId(null);
    setSpdPemda(null);
    setSpdPd(null);
    await loadInitialData();
  };

  // Innovation Actions
  const handleSaveInovasiForm = async (formData: any) => {
    if (editingInovasi) {
      await updateInovasi(editingInovasi.id, formData);
      if (selectedInovasiId === editingInovasi.id) {
        const updated = await fetchInovasiDetail(editingInovasi.id);
        setSelectedInovasiDetail(updated);
      }
    } else {
      const newInv = await createInovasi(formData);
      setSelectedInovasiId(newInv.id);
      setActiveTab('inovasi');
    }
    await loadInitialData();
  };

  const handleDeleteInovasi = async () => {
    if (!selectedInovasiDetail) return;
    if (!confirm(`Apakah Anda yakin ingin menghapus inovasi "${selectedInovasiDetail.nama}"?`)) {
      return;
    }
    try {
      await deleteInovasi(selectedInovasiDetail.id);
      setSelectedInovasiId(null);
      setSelectedInovasiDetail(null);
      await loadInitialData();
    } catch (e: any) {
      alert(e.message || 'Gagal menghapus inovasi.');
    }
  };

  const handleSubmitInovasi = async () => {
    if (!selectedInovasiDetail) return;
    try {
      await submitInovasi(selectedInovasiDetail.id);
      const updated = await fetchInovasiDetail(selectedInovasiDetail.id);
      setSelectedInovasiDetail(updated);
      await loadInitialData();
      alert('Inovasi berhasil diajukan ke Bapperida!');
    } catch (e: any) {
      alert(e.message || 'Gagal mengajukan inovasi.');
    }
  };

  const handleVerifyInovasi = async (keputusan: 'terima' | 'revisi', catatan: string) => {
    if (!selectedInovasiDetail) return;
    try {
      await verifyInovasi(selectedInovasiDetail.id, keputusan, catatan);
      const updated = await fetchInovasiDetail(selectedInovasiDetail.id);
      setSelectedInovasiDetail(updated);
      await loadInitialData();
      alert(`Status inovasi berhasil diperbarui: ${keputusan.toUpperCase()}`);
    } catch (e: any) {
      alert(e.message || 'Gagal memverifikasi inovasi.');
    }
  };

  const handleUpdateNilai = async (
    indikatorId: number,
    data: {
      pilihan: number;
      basis_ukur?: string;
      catatan?: string;
      tautan?: string;
      nomor_dokumen?: string;
      tanggal_dokumen?: string | null;
    }
  ) => {
    if (!selectedInovasiDetail) return;
    await updateNilaiBukti(selectedInovasiDetail.id, indikatorId, data);
    const updated = await fetchInovasiDetail(selectedInovasiDetail.id);
    setSelectedInovasiDetail(updated);
    await loadInitialData();
  };

  const handleUploadBerkas = async (indikatorId: number, file: File) => {
    if (!selectedInovasiDetail) return;
    await uploadBerkasBukti(selectedInovasiDetail.id, indikatorId, file);
    const updated = await fetchInovasiDetail(selectedInovasiDetail.id);
    setSelectedInovasiDetail(updated);
  };

  const handleDeleteBerkas = async (indikatorId: number, berkasId: number) => {
    if (!selectedInovasiDetail) return;
    await deleteBerkasBukti(selectedInovasiDetail.id, indikatorId, berkasId);
    const updated = await fetchInovasiDetail(selectedInovasiDetail.id);
    setSelectedInovasiDetail(updated);
  };

  const handleVerifyNilai = async (
    indikatorId: number,
    data: { keputusan: 'menunggu' | 'diterima' | 'ditolak'; catatan: string }
  ) => {
    if (!selectedInovasiDetail) return;
    await verifyNilaiBukti(selectedInovasiDetail.id, indikatorId, data);
    const updated = await fetchInovasiDetail(selectedInovasiDetail.id);
    setSelectedInovasiDetail(updated);
    await loadInitialData();
  };

  // Dashboard: verifikator/admin memilih satu Perangkat Daerah (IIPD-nya dirinci) atau seluruh kabupaten (IID).
  const handlePilihOpdDashboard = async (id: number | null) => {
    setDashOpdId(id);
    try {
      setStats(await fetchRingkasan(id));
    } catch (e: any) {
      alert(e.message || 'Gagal mengambil statistik ringkasan.');
    }
  };

  // Handler Satuan Pemerintah Daerah (IID kabupaten). Perubahan mengubah skor SPD kabupaten, sehingga
  // ringkasan dashboard (IID) ikut disegarkan.
  const segarkanSetelahSpdPemda = async () => {
    await Promise.all([
      fetchSpdPemda().then(setSpdPemda),
      fetchRingkasan(user?.bisa_verifikasi ? dashOpdId : null).then(setStats),
    ]);
  };

  const handleUpdateSpdPemda = async (
    indikatorId: number,
    data: { pilihan: number; keterangan?: string; tautan?: string }
  ) => {
    await updateSpdPemda(indikatorId, data);
    await segarkanSetelahSpdPemda();
  };

  const handleUploadBerkasSpdPemda = async (indikatorId: number, file: File) => {
    await uploadBerkasSpdPemda(indikatorId, file);
    await segarkanSetelahSpdPemda();
  };

  const handleDeleteBerkasSpdPemda = async (indikatorId: number, berkasId: number) => {
    await deleteBerkasSpdPemda(indikatorId, berkasId);
    await segarkanSetelahSpdPemda();
  };

  // Handler Satuan Perangkat Daerah (IIPD). Diisi per Perangkat Daerah oleh operator Admin OPD (PD-nya
  // sendiri) atau verifikator/admin (PD yang dipilih), lalu tiap indikatornya diperiksa verifikator. Setiap
  // perubahan mengubah skor SPD, sehingga ringkasan dashboard dan rekap OPD ikut disegarkan.
  const opdSpdPd = (): number | null => (user?.bisa_verifikasi ? spdOpdId : null);

  const segarkanSetelahSpdPd = async () => {
    const tugas: Promise<unknown>[] = [
      fetchSpdPd(opdSpdPd()).then(setSpdPd),
      fetchRingkasan(user?.bisa_verifikasi ? dashOpdId : null).then(setStats),
    ];
    if (user?.bisa_verifikasi) tugas.push(fetchRekapOpd().then(setRekapList));
    await Promise.all(tugas);
  };

  const handleUpdateSpdPd = async (
    indikatorId: number,
    data: { pilihan: number; keterangan?: string; tautan?: string }
  ) => {
    await updateSpdPd(indikatorId, data, opdSpdPd());
    await segarkanSetelahSpdPd();
  };

  const handleUploadBerkasSpdPd = async (indikatorId: number, file: File) => {
    await uploadBerkasSpdPd(indikatorId, file, opdSpdPd());
    await segarkanSetelahSpdPd();
  };

  const handleDeleteBerkasSpdPd = async (indikatorId: number, berkasId: number) => {
    await deleteBerkasSpdPd(indikatorId, berkasId, opdSpdPd());
    await segarkanSetelahSpdPd();
  };

  const handleVerifySpdPd = async (
    indikatorId: number,
    data: { keputusan: 'menunggu' | 'diterima' | 'ditolak'; catatan: string }
  ) => {
    if (!spdOpdId) return;
    await verifySpdPd(indikatorId, data, spdOpdId);
    await segarkanSetelahSpdPd();
  };

  // Ekspor resmi format IGA lewat backend (hanya inovasi terverifikasi & layak).
  const handleExportCsv = async () => {
    try {
      await exportIgaCsv();
    } catch (e: any) {
      alert(e.message || 'Gagal mengekspor data ke CSV.');
    }
  };

  // Kelola Akun OPD (khusus verifikator/admin)
  const handleCreateAkun = async (data: {
    username: string;
    password: string;
    nama_depan?: string;
    opd_id: number;
    nip?: string;
    telepon?: string;
    is_admin_opd?: boolean;
  }) => {
    await createAkunOpd(data);
    await loadInitialData();
  };

  const handleNonaktifkanAkun = async (id: number) => {
    await nonaktifkanAkun(id);
    await loadInitialData();
  };

  const handleAktifkanAkun = async (id: number) => {
    await aktifkanAkun(id);
    await loadInitialData();
  };

  const handleResetSandi = async (id: number, password: string) => {
    await resetSandiAkun(id, password);
    await loadInitialData();
  };

  // Admin OPD: operator yang ditandai boleh membuka dan mengisi Satuan Perangkat Daerah OPD-nya.
  const handleUbahAdminOpd = async (id: number, isAdminOpd: boolean) => {
    const akun = await ubahAdminOpd(id, isAdminOpd);
    setAkunList((daftar) => daftar.map((a) => (a.id === akun.id ? akun : a)));
  };

  if (loading && !stats) {
    return (
      <div className="min-h-screen bg-slate-900 text-white flex flex-col items-center justify-center p-4">
        <img
          src="/maskot.ico"
          alt="Maskot SANDO"
          className="w-12 h-12 rounded-2xl object-cover animate-bounce mb-3 shadow-lg shadow-emerald-500/30"
        />
        <h2 className="text-lg font-bold">Memuat System SANDO...</h2>
        <p className="text-xs text-slate-400 mt-1">Indeks Inovasi Perangkat Daerah &bull; Kab. Rote Ndao</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-100/70 text-slate-900 flex flex-col font-sans">

      {/* Top Navbar */}
      <Navbar
        user={user}
        tahun={stats?.tahun ?? null}
        activeTab={activeTab}
        setActiveTab={(t) => {
          setSelectedInovasiId(null);
          // Satuan Perangkat Daerah bagi verifikator/admin yang belum memilih PD mengikuti PD yang sedang
          // dirinci di dashboard.
          if (t === 'spd_pd' && user?.bisa_verifikasi && !spdOpdId && dashOpdId) {
            setSpdPd(null);
            setSpdOpdId(dashOpdId);
          }
          setActiveTab(t);
        }}
        onOpenLogin={() => setShowLoginModal(true)}
        onLogout={handleLogout}
      />

      {/* Main Body View */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8">

        {!user ? (
          <div className="max-w-md mx-auto text-center py-20 space-y-4">
            <img
              src="/maskot.ico"
              alt="Maskot SANDO"
              className="w-14 h-14 rounded-2xl object-cover mx-auto shadow-lg shadow-emerald-500/20"
            />
            <h1 className="text-xl font-extrabold text-slate-900">Masuk untuk melihat data SANDO</h1>
            <p className="text-sm text-slate-500">
              Data inovasi daerah bersifat internal Pemkab Rote Ndao. Masuk dengan akun operator OPD
              atau verifikator Bapperida untuk melanjutkan.
            </p>
            <button
              onClick={() => setShowLoginModal(true)}
              className="px-5 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm shadow"
            >
              Masuk Akun
            </button>
          </div>
        ) : selectedInovasiDetail ? (
          <InovasiDetailView
            inovasi={selectedInovasiDetail}
            user={user}
            onBack={() => setSelectedInovasiId(null)}
            onEdit={() => {
              setEditingInovasi(selectedInovasiDetail);
              setShowFormModal(true);
            }}
            onDelete={handleDeleteInovasi}
            onSubmit={handleSubmitInovasi}
            onVerifyInovasi={handleVerifyInovasi}
            onUpdateNilai={handleUpdateNilai}
            onUploadBerkas={handleUploadBerkas}
            onDeleteBerkas={handleDeleteBerkas}
            onVerifyNilai={handleVerifyNilai}
          />
        ) : activeTab === 'dashboard' ? (
          <DashboardView
            stats={stats}
            user={user}
            opdList={opdList}
            opdId={dashOpdId}
            onPilihOpd={handlePilihOpdDashboard}
            onOpenNewInovasi={() => {
              setEditingInovasi(null);
              setShowFormModal(true);
            }}
            onNavigateTab={(tab) => {
              // Dari dashboard yang sedang merinci satu PD, Satuan Perangkat Daerah langsung membuka PD yang sama.
              if (tab === 'spd_pd' && user.bisa_verifikasi && dashOpdId) {
                setSpdPd(null);
                setSpdOpdId(dashOpdId);
              }
              setActiveTab(tab);
            }}
            onExportCsv={handleExportCsv}
          />
        ) : activeTab === 'inovasi' ? (
          <InovasiListView
            inovasiList={inovasiList}
            opdList={opdList}
            user={user}
            onSelectInovasi={(id) => setSelectedInovasiId(id)}
            onOpenNewInovasi={() => {
              setEditingInovasi(null);
              setShowFormModal(true);
            }}
          />
        ) : activeTab === 'spd' ? (
          <SPDView
            spdData={spdPemda}
            onUpdateSpd={handleUpdateSpdPemda}
            onUploadBerkas={handleUploadBerkasSpdPemda}
            onDeleteBerkas={handleDeleteBerkasSpdPemda}
          />
        ) : activeTab === 'spd_pd' ? (
          <SPDPDView
            user={user}
            opdList={opdList}
            opdId={spdOpdId}
            onPilihOpd={(id) => {
              setSpdPd(null);
              setSpdOpdId(id);
            }}
            spdData={spdPd}
            onUpdateSpd={handleUpdateSpdPd}
            onUploadBerkas={handleUploadBerkasSpdPd}
            onDeleteBerkas={handleDeleteBerkasSpdPd}
            onVerifySpd={handleVerifySpdPd}
          />
        ) : activeTab === 'rekap' ? (
          <RekapOPDView
            rekapList={rekapList}
            inovasiList={inovasiList}
            onSelectInovasi={(id) => {
              setSelectedInovasiId(id);
              setActiveTab('inovasi');
            }}
            onBukaSpd={(opdId) => {
              setSpdPd(null);
              setSpdOpdId(opdId);
              setActiveTab('spd_pd');
            }}
          />
        ) : activeTab === 'monitoring' ? (
          <MonitoringView
            inovasiList={inovasiList}
            opdList={opdList}
            onSelectInovasi={(id) => {
              setSelectedInovasiId(id);
              setActiveTab('inovasi');
            }}
          />
        ) : activeTab === 'akun' ? (
          <KelolaAkunView
            akunList={akunList}
            opdList={opdList}
            onCreate={handleCreateAkun}
            onNonaktifkan={handleNonaktifkanAkun}
            onAktifkan={handleAktifkanAkun}
            onResetSandi={handleResetSandi}
            onUbahAdminOpd={handleUbahAdminOpd}
          />
        ) : null}

      </main>

      {/* Footer */}
      <footer className="bg-slate-900 text-slate-400 text-xs py-6 border-t border-slate-800">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-3">
          <div className="flex items-center space-x-2">
            <span className="font-bold text-white">SANDO Rote Ndao</span>
            <span>&bull; Sistem Analisis dan Monitoring Data Inovasi</span>
          </div>
          <div>&copy; {new Date().getFullYear()} Bapperida Kabupaten Rote Ndao &bull; IGA Kemendagri</div>
        </div>
      </footer>

      {/* Form Modal for Creating/Editing Innovation */}
      {showFormModal && (
        <InovasiFormModal
          initialData={editingInovasi}
          opdList={opdList}
          user={user}
          onClose={() => {
            setShowFormModal(false);
            setEditingInovasi(null);
          }}
          onSave={handleSaveInovasiForm}
        />
      )}

      {/* Login Modal */}
      {showLoginModal && (
        <LoginModal
          onClose={() => {
            setShowLoginModal(false);
            setPesanLogin('');
          }}
          onLogin={handleLogin}
          pesanAwal={pesanLogin}
        />
      )}

    </div>
  );
}
