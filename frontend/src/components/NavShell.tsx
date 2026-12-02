import React from 'react';
import {
  Activity,
  Compass,
  GraduationCap,
  Home,
  Moon,
  PlayCircle,
  RefreshCw,
  Shield,
  Sliders,
  Sun,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { formatRoleLabel } from '../i18n/esAR';
import { useApp, type AppView, type TextScale } from '../state/AppContext';

export const NavShell: React.FC = () => {
  const {
    view,
    setView,
    personas,
    user,
    readyz,
    backendConnected,
    isOnline,
    pendingOutboxCount,
    loadingAuth,
    noteNaming,
    setNoteNaming,
    stageMode,
    setStageMode,
    textScale,
    setTextScale,
    switchPersona,
    syncOutboxNow,
  } = useApp();

  // During active Atril Player we minimize distractions (UX Principle 5: hands-free, zero modals/upsells)
  const isPlayerView = view === 'player';

  const navItems: Array<{ id: AppView; label: string; icon: React.ReactNode; visible: boolean }> = [
    { id: 'home', label: 'Inicio', icon: <Home size={16} aria-hidden="true" />, visible: true },
    { id: 'player', label: 'Atril', icon: <PlayCircle size={16} aria-hidden="true" />, visible: true },
    { id: 'editor', label: 'Editor e IA', icon: <Sliders size={16} aria-hidden="true" />, visible: true },
    { id: 'progress', label: 'Progreso y F7', icon: <Activity size={16} aria-hidden="true" />, visible: true },
    { id: 'onboarding', label: 'Calibrar', icon: <Compass size={16} aria-hidden="true" />, visible: true },
    {
      id: 'teacher',
      label: 'Docente',
      icon: <GraduationCap size={16} aria-hidden="true" />,
      visible: user.role === 'teacher' || user.role === 'school_admin' || user.role === 'platform_admin',
    },
    {
      id: 'admin',
      label: 'Consola IA',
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

      {/* Demo Persona Switch Bar (hidden in distraction-free Atril Player) */}
      {!isPlayerView && (
        <div className="persona-bar" role="region" aria-label="Selector rápido de persona demo">
          <div className="persona-bar-inner">
            <div className="persona-group">
              <span style={{ fontWeight: 700, opacity: 0.85, marginRight: '0.25rem' }}>
                Demo multi-tenant:
              </span>
              {personas.map((p) => {
                const isActive = p.email === user.email;
                return (
                  <button
                    key={p.user_id}
                    type="button"
                    className={`persona-chip ${isActive ? 'active' : ''}`}
                    onClick={() => void switchPersona(p.email)}
                    disabled={loadingAuth}
                    aria-pressed={isActive}
                  >
                    <span>{p.display_name}</span>
                    <span style={{ opacity: 0.78 }}>({formatRoleLabel(p.role)})</span>
                  </button>
                );
              })}
            </div>

            <div className="persona-group">
              <span style={{ opacity: 0.85 }}>
                Tenant: <strong>{user.tenant_name}</strong>
              </span>
              {readyz && (
                <span className="badge badge-petrol" style={{ background: '#16384d', color: '#bfe6f5' }}>
                  Modo IA: {readyz.ai_execution_mode === 'full_local' ? 'Full Local (Ollama)' : 'Híbrido (Gemini→Ollama)'} · {readyz.effective_level}
                </span>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Primary Top Navigation */}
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
              <span className="brand-sub">Motor MEI 5.1 Determinístico</span>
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
            {/* Offline / Online PWA Status Pill */}
            <span
              className={`badge ${isOnline && backendConnected ? 'badge-det' : 'badge-petrol'}`}
              title={
                isOnline && backendConnected
                  ? 'Conectado al servidor y listo para modo sin red'
                  : 'Modo sin conexión (L3): rutinas, metrónomo y progreso guardados localmente'
              }
            >
              {isOnline && backendConnected ? (
                <>
                  <Wifi size={13} aria-hidden="true" />
                  <span>[sin red OK]</span>
                </>
              ) : (
                <>
                  <WifiOff size={13} aria-hidden="true" />
                  <span>[sin red OK · L3]</span>
                </>
              )}
            </span>

            {pendingOutboxCount > 0 && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => void syncOutboxNow()}
                title="Sincronizar sesiones pendientes con el servidor"
              >
                <RefreshCw size={14} aria-hidden="true" />
                <span>{pendingOutboxCount} pend.</span>
              </button>
            )}

            {/* Do-Re-Mi vs C-D-E Toggle */}
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setNoteNaming(noteNaming === 'cde' ? 'doremi' : 'cde')}
              aria-label="Cambiar cifrado de notas entre C-D-E y Do-Re-Mi"
              title="Alternar cifrado americano (C-D-E) / latino (Do-Re-Mi)"
            >
              <span className="mono">{noteNaming === 'cde' ? 'C-D-E' : 'Do-Re-Mi'}</span>
            </button>

            {/* Text Scale S/M/L/XL */}
            <button
              type="button"
              className="btn btn-sm"
              onClick={cycleTextScale}
              aria-label={`Tamaño de texto actual ${textScale}. Tocar para cambiar`}
              title="Escala tipográfica (S / M / L / XL)"
            >
              <span className="mono">Aa {textScale}</span>
            </button>

            {/* Stage Mode Toggle (#000000 high-contrast dark) */}
            <button
              type="button"
              className={`btn btn-sm ${stageMode ? 'btn-primary' : ''}`}
              onClick={() => setStageMode(!stageMode)}
              aria-pressed={stageMode}
              title="Modo Escenario: fondo #000000 alto contraste sin destellos blancos"
            >
              {stageMode ? <Sun size={14} aria-hidden="true" /> : <Moon size={14} aria-hidden="true" />}
              <span>{stageMode ? 'Día' : 'Escenario'}</span>
            </button>
          </div>
        </div>
      </div>
    </header>
  );
};
