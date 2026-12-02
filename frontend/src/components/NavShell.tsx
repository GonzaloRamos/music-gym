import React from 'react';
import {
  Activity,
  Compass,
  GraduationCap,
  Home,
  LogOut,
  Moon,
  PlayCircle,
  RefreshCw,
  Shield,
  Sliders,
  Sun,
  User,
  WifiOff,
} from 'lucide-react';
import { formatRoleLabel } from '../i18n/esAR';
import { useApp, type AppView, type TextScale } from '../state/AppContext';

export const NavShell: React.FC = () => {
  const {
    view,
    setView,
    user,
    isOnline,
    pendingOutboxCount,
    noteNaming,
    setNoteNaming,
    stageMode,
    setStageMode,
    textScale,
    setTextScale,
    logout,
    syncOutboxNow,
  } = useApp();

  if (!user) return null;

  const navItems: Array<{ id: AppView; label: string; icon: React.ReactNode; visible: boolean }> = [
    { id: 'home', label: 'Inicio', icon: <Home size={16} aria-hidden="true" />, visible: true },
    { id: 'player', label: 'Atril', icon: <PlayCircle size={16} aria-hidden="true" />, visible: true },
    { id: 'editor', label: 'Editor', icon: <Sliders size={16} aria-hidden="true" />, visible: true },
    { id: 'progress', label: 'Progreso y Teoría', icon: <Activity size={16} aria-hidden="true" />, visible: true },
    { id: 'onboarding', label: 'Calibrar', icon: <Compass size={16} aria-hidden="true" />, visible: true },
    {
      id: 'teacher',
      label: 'Docente',
      icon: <GraduationCap size={16} aria-hidden="true" />,
      visible: user.role === 'teacher' || user.role === 'school_admin' || user.role === 'platform_admin',
    },
    {
      id: 'admin',
      label: 'Administración',
      icon: <Shield size={16} aria-hidden="true" />,
      visible: user.role === 'platform_admin' || user.role === 'school_admin',
    },
  ];

  const cycleTextScale = () => {
    const order: TextScale[] = ['S', 'M', 'L', 'XL'];
    const next = order[(order.indexOf(textScale) + 1) % order.length];
    setTextScale(next);
  };

  return (
    <header>
      <a href="#main-content" className="skip-link">
        Saltar al contenido principal
      </a>

      <div className="top-nav">
        <div className="top-nav-inner">
          <button
            type="button"
            className="brand-lockup"
            onClick={() => setView('home')}
            aria-label="Music Gym — Ir al inicio"
          >
            <img src="/icons/icon.svg" alt="" width={34} height={34} />
            <div>
              <span className="brand-title">Music Gym</span>
              <span className="brand-sub">Entrenamiento Musical</span>
            </div>
          </button>

          <nav className="nav-tabs" aria-label="Navegación principal">
            {navItems
              .filter((i) => i.visible)
              .map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`nav-tab ${view === item.id ? 'active' : ''}`}
                  aria-current={view === item.id ? 'page' : undefined}
                  onClick={() => setView(item.id)}
                >
                  {item.icon}
                  <span>{item.label}</span>
                </button>
              ))}
          </nav>

          <div className="nav-utilities">
            {/* Discreet offline indicator — shown only when offline */}
            {!isOnline && (
              <span
                className="badge badge-petrol"
                title="Sin conexión: tus rutinas, el metrónomo y tu progreso siguen funcionando"
              >
                <WifiOff size={13} aria-hidden="true" />
                <span>Sin conexión</span>
              </span>
            )}

            {pendingOutboxCount > 0 && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => void syncOutboxNow()}
                title="Sincronizar sesiones pendientes"
              >
                <RefreshCw size={14} aria-hidden="true" />
                <span>{pendingOutboxCount} pend.</span>
              </button>
            )}

            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setNoteNaming(noteNaming === 'cde' ? 'doremi' : 'cde')}
              aria-label="Cambiar cifrado de notas entre C-D-E y Do-Re-Mi"
              title="Alternar cifrado americano (C-D-E) / latino (Do-Re-Mi)"
            >
              <span className="mono">{noteNaming === 'cde' ? 'C-D-E' : 'Do-Re-Mi'}</span>
            </button>

            <button
              type="button"
              className="btn btn-sm"
              onClick={cycleTextScale}
              aria-label={`Tamaño de texto actual ${textScale}. Tocar para cambiar`}
              title="Escala tipográfica (S / M / L / XL)"
            >
              <span className="mono">Aa {textScale}</span>
            </button>

            <button
              type="button"
              className={`btn btn-sm ${stageMode ? 'btn-primary' : ''}`}
              onClick={() => setStageMode(!stageMode)}
              aria-pressed={stageMode}
              title="Modo Escenario: fondo oscuro de alto contraste"
            >
              {stageMode ? <Sun size={14} aria-hidden="true" /> : <Moon size={14} aria-hidden="true" />}
              <span>{stageMode ? 'Día' : 'Escenario'}</span>
            </button>

            <div className="account-pill" title={`${user.display_name} · ${user.email}`}>
              <User size={14} aria-hidden="true" />
              <span className="account-pill-name">{user.display_name}</span>
              <span className="account-pill-role">{formatRoleLabel(user.role)}</span>
            </div>

            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={logout}
              data-testid="logout-btn"
              title="Cerrar sesión"
            >
              <LogOut size={15} aria-hidden="true" />
              <span>Cerrar sesión</span>
            </button>
          </div>
        </div>
      </div>
    </header>
  );
};
