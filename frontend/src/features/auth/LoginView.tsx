import React, { useRef, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  Eye,
  EyeOff,
  GraduationCap,
  LogIn,
  Music2,
  PlayCircle,
  ShieldCheck,
  Sliders,
  UserPlus,
  WifiOff,
} from 'lucide-react';
import { INSTRUMENT_LABELS, LEVEL_LABELS } from '../../i18n/esAR';
import { useApp } from '../../state/AppContext';
import type { InstrumentType, SkillLevel } from '../../types/api';

export const LoginView: React.FC = () => {
  const { login, register } = useApp();

  const [tab, setTab] = useState<'login' | 'register'>('login');
  const [identifier, setIdentifier] = useState<string>('');
  const [password, setPassword] = useState<string>('');
  const [showPassword, setShowPassword] = useState<boolean>(false);

  // Register fields
  const [displayName, setDisplayName] = useState<string>('');
  const [email, setEmail] = useState<string>('');
  const [regPassword, setRegPassword] = useState<string>('');
  const [instrument, setInstrument] = useState<InstrumentType>('guitar_6');
  const [level, setLevel] = useState<SkillLevel>('intermediate');

  const [submitting, setSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const loginInputRef = useRef<HTMLInputElement | null>(null);
  const regNameInputRef = useRef<HTMLInputElement | null>(null);
  const loginCardRef = useRef<HTMLDivElement | null>(null);

  const focusAuthCard = (targetTab: 'login' | 'register') => {
    setTab(targetTab);
    setError(null);
    loginCardRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    window.setTimeout(() => {
      if (targetTab === 'login') {
        loginInputRef.current?.focus();
      } else {
        regNameInputRef.current?.focus();
      }
    }, 120);
  };

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!identifier.trim() || !password) {
      setError('Ingresá tu usuario o correo electrónico y tu contraseña.');
      return;
    }
    setSubmitting(true);
    try {
      await login(identifier.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Usuario o contraseña incorrectos.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRegisterSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!displayName.trim() || !email.trim() || regPassword.length < 8) {
      setError('Completá tu nombre, correo electrónico y una contraseña de al menos 8 caracteres.');
      return;
    }
    setSubmitting(true);
    try {
      await register({
        display_name: displayName.trim(),
        email: email.trim(),
        password: regPassword,
        instrument,
        level,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo crear la cuenta.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="landing-page" data-testid="landing-page">
      <a href="#login-card" className="skip-link">
        Saltar al acceso
      </a>

      {/* Top Executive Landing Header */}
      <header className="landing-header">
        <div className="landing-header-inner">
          <div className="brand-lockup" style={{ cursor: 'default' }}>
            <img src="/icons/icon.svg" alt="" width={36} height={36} />
            <div>
              <span className="brand-title">Music Gym</span>
              <span className="brand-sub">Entrenamiento Musical</span>
            </div>
          </div>

          <nav className="landing-nav" aria-label="Secciones de la página">
            <a href="#como-funciona" className="landing-nav-link">
              Cómo funciona
            </a>
            <a href="#para-musicos" className="landing-nav-link">
              Para músicos
            </a>
            <a href="#para-docentes" className="landing-nav-link">
              Para docentes
            </a>
          </nav>

          <div className="row" style={{ gap: '0.5rem' }}>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => focusAuthCard('login')}
            >
              Ingresar
            </button>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              onClick={() => focusAuthCard('register')}
            >
              Crear cuenta
            </button>
          </div>
        </div>
      </header>

      {/* Hero Split Above the Fold: Pitch + Editorial Preview on Left, Always-Visible Login on Right */}
      <main className="landing-main">
        <section className="landing-hero" aria-label="Presentación y acceso">
          <div className="landing-hero-copy">
            <div className="row" style={{ gap: '0.45rem' }}>
              <span className="badge badge-petrol">Guitarra y bajo eléctrico</span>
              <span className="badge badge-det">Atril manos libres</span>
            </div>

            <h1 className="landing-headline">
              Entrenamiento musical técnico con precisión de estudio
            </h1>

            <p className="landing-subtitle">
              Rutinas cronometradas en tres fases (<strong>Calor, Núcleo y Calma</strong>), partitura y
              tablatura sincronizadas en vivo, metrónomo de alta precisión y progresión segura diseñada para
              cuidar tu técnica y tus tendones.
            </p>

            <ul className="landing-highlights">
              <li>
                <PlayCircle size={17} color="var(--petrol)" aria-hidden="true" />
                <span>Atril manos libres compatible con pedal Bluetooth, teclado y Modo Escenario oscuro</span>
              </li>
              <li>
                <Activity size={17} color="var(--det-green)" aria-hidden="true" />
                <span>Seguimiento honesto en notas/s limpias por técnica, sin rachas punitivas</span>
              </li>
              <li>
                <WifiOff size={17} color="var(--petrol-2)" aria-hidden="true" />
                <span>Practicá incluso sin conexión: tus rutinas, audio guía y progreso quedan listos en tu equipo</span>
              </li>
            </ul>

            {/* Editorial Studio Preview Card */}
            <div className="landing-preview-card" aria-label="Vista previa de una sesión en el atril">
              <div className="row-between" style={{ marginBottom: '0.5rem' }}>
                <span className="section-label">SESIÓN TIPO · 30 MIN</span>
                <span className="mono" style={{ fontSize: '0.78rem', color: 'var(--petrol)', fontWeight: 700 }}>
                  Escala La menor 3NPS · 4/4
                </span>
              </div>

              <div className="atril-phase-bar" style={{ height: 18, marginBottom: '0.6rem' }} aria-hidden="true">
                <div className="atril-phase-seg warmup" style={{ width: '22%' }}>
                  CALOR 22%
                </div>
                <div className="atril-phase-seg core" style={{ width: '68%' }}>
                  NÚCLEO 68%
                </div>
                <div className="atril-phase-seg cooldown" style={{ width: '10%' }}>
                  CALMA
                </div>
              </div>

              <div className="row-between" style={{ gap: '0.5rem', marginBottom: '0.55rem' }}>
                <div className="tempo-ladder" style={{ gap: '0.35rem' }}>
                  <span className="tempo-ladder-step" style={{ padding: '0.2rem 0.5rem', fontSize: '0.78rem' }}>
                    Lento 70
                  </span>
                  <span aria-hidden="true">›</span>
                  <span className="tempo-ladder-step active" style={{ padding: '0.2rem 0.55rem', fontSize: '0.78rem' }}>
                    A TEMPO 84
                  </span>
                  <span aria-hidden="true">›</span>
                  <span className="tempo-ladder-step" style={{ padding: '0.2rem 0.5rem', fontSize: '0.78rem' }}>
                    Rápido 100 BPM
                  </span>
                </div>
                <span className="mono" style={{ fontSize: '0.8rem', color: 'var(--muted)' }}>
                  5,6 notas/s
                </span>
              </div>

              {/* Clean Editorial Mini TAB Graphic */}
              <svg
                viewBox="0 0 460 66"
                width="100%"
                height="62"
                role="img"
                aria-label="Ejemplo de tablatura sincronizada con cursor"
                style={{ display: 'block', background: 'var(--surface-card)', borderRadius: 6, border: '1px solid var(--line)' }}
              >
                {[14, 24, 34, 44, 54].map((y, idx) => (
                  <line key={idx} x1="36" y1={y} x2="444" y2={y} stroke="var(--line-strong)" strokeWidth="1" />
                ))}
                <text x="12" y="38" fontFamily="Lato, sans-serif" fontSize="10" fontWeight="900" fill="var(--petrol)">
                  TAB
                </text>
                {/* Playhead line */}
                <line x1="205" y1="6" x2="205" y2="60" stroke="var(--ai-orange)" strokeWidth="2.5" />
                {[
                  { x: 65, y: 54, fret: '5', active: false },
                  { x: 112, y: 54, fret: '7', active: false },
                  { x: 158, y: 54, fret: '8', active: false },
                  { x: 205, y: 44, fret: '5', active: true },
                  { x: 252, y: 44, fret: '7', active: false },
                  { x: 299, y: 44, fret: '8', active: false },
                  { x: 346, y: 34, fret: '5', active: false },
                  { x: 393, y: 34, fret: '7', active: false },
                ].map((n, i) => (
                  <g key={i}>
                    <rect
                      x={n.x - 9}
                      y={n.y - 7}
                      width="18"
                      height="14"
                      rx="3"
                      fill={n.active ? 'var(--ai-orange)' : 'var(--surface-card)'}
                    />
                    <text
                      x={n.x}
                      y={n.y + 4}
                      textAnchor="middle"
                      fontFamily="Ubuntu Sans Mono, monospace"
                      fontSize="11"
                      fontWeight="700"
                      fill={n.active ? '#ffffff' : 'var(--ink)'}
                    >
                      {n.fret}
                    </text>
                  </g>
                ))}
              </svg>
            </div>
          </div>

          {/* Right Column: Always-Visible Above-the-Fold Login / Register Card */}
          <div
            id="login-card"
            ref={loginCardRef}
            className="auth-card card landing-auth-card"
            aria-label="Acceso a Music Gym"
          >
            <div className="row-between" style={{ marginBottom: '0.65rem' }}>
              <h2 style={{ fontSize: '1.15rem', color: 'var(--petrol)' }}>
                {tab === 'login' ? 'Ingresá a tu espacio' : 'Creá tu cuenta'}
              </h2>
              <span className="badge badge-petrol">Acceso directo</span>
            </div>

            <div className="auth-tabs" role="tablist" aria-label="Tipo de acceso">
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'login'}
                className={`btn btn-sm ${tab === 'login' ? 'btn-primary' : ''}`}
                style={{ flex: 1, minHeight: 42 }}
                onClick={() => {
                  setTab('login');
                  setError(null);
                }}
              >
                <LogIn size={15} aria-hidden="true" />
                Iniciar sesión
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'register'}
                className={`btn btn-sm ${tab === 'register' ? 'btn-primary' : ''}`}
                style={{ flex: 1, minHeight: 42 }}
                onClick={() => {
                  setTab('register');
                  setError(null);
                }}
              >
                <UserPlus size={15} aria-hidden="true" />
                Crear cuenta
              </button>
            </div>

            {error && (
              <div className="callout danger" role="alert" style={{ marginTop: '0.75rem' }}>
                {error}
              </div>
            )}

            {tab === 'login' ? (
              <form
                onSubmit={(e) => void handleLoginSubmit(e)}
                className="stack"
                style={{ marginTop: '0.9rem', gap: '0.8rem' }}
              >
                <div className="field">
                  <label htmlFor="login-identifier">Usuario o correo electrónico</label>
                  <input
                    ref={loginInputRef}
                    id="login-identifier"
                    type="text"
                    className="input"
                    autoComplete="username"
                    placeholder="ej. lucia o lucia@tuemail.com"
                    value={identifier}
                    onChange={(e) => setIdentifier(e.target.value)}
                    required
                  />
                </div>

                <div className="field">
                  <label htmlFor="login-password">Contraseña</label>
                  <div className="password-input-wrap">
                    <input
                      id="login-password"
                      type={showPassword ? 'text' : 'password'}
                      className="input"
                      autoComplete="current-password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      required
                      style={{ width: '100%', paddingRight: '3rem' }}
                    />
                    <button
                      type="button"
                      className="password-toggle-btn"
                      aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
                      onClick={() => setShowPassword((v) => !v)}
                    >
                      {showPassword ? (
                        <EyeOff size={18} aria-hidden="true" />
                      ) : (
                        <Eye size={18} aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  className="btn btn-primary btn-hero"
                  disabled={submitting}
                  data-testid="login-submit-btn"
                  style={{ minHeight: 50, fontSize: '1.02rem' }}
                >
                  <LogIn size={18} aria-hidden="true" />
                  {submitting ? 'Ingresando…' : 'Ingresar'}
                </button>
              </form>
            ) : (
              <form
                onSubmit={(e) => void handleRegisterSubmit(e)}
                className="stack"
                style={{ marginTop: '0.9rem', gap: '0.75rem' }}
              >
                <div className="field">
                  <label htmlFor="reg-name">Nombre y apellido</label>
                  <input
                    ref={regNameInputRef}
                    id="reg-name"
                    type="text"
                    className="input"
                    autoComplete="name"
                    placeholder="Ej. Martín Gómez"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    required
                  />
                </div>

                <div className="field">
                  <label htmlFor="reg-email">Correo electrónico</label>
                  <input
                    id="reg-email"
                    type="email"
                    className="input"
                    autoComplete="email"
                    placeholder="martin@ejemplo.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                  />
                </div>

                <div className="field">
                  <label htmlFor="reg-password">Contraseña (mínimo 8 caracteres)</label>
                  <div className="password-input-wrap">
                    <input
                      id="reg-password"
                      type={showPassword ? 'text' : 'password'}
                      className="input"
                      autoComplete="new-password"
                      minLength={8}
                      value={regPassword}
                      onChange={(e) => setRegPassword(e.target.value)}
                      required
                      style={{ width: '100%', paddingRight: '3rem' }}
                    />
                    <button
                      type="button"
                      className="password-toggle-btn"
                      aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
                      onClick={() => setShowPassword((v) => !v)}
                    >
                      {showPassword ? (
                        <EyeOff size={18} aria-hidden="true" />
                      ) : (
                        <Eye size={18} aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </div>

                <div className="grid-2">
                  <div className="field">
                    <label htmlFor="reg-instrument">Instrumento</label>
                    <select
                      id="reg-instrument"
                      className="select"
                      value={instrument}
                      onChange={(e) => setInstrument(e.target.value as InstrumentType)}
                    >
                      <option value="guitar_6">{INSTRUMENT_LABELS.guitar_6}</option>
                      <option value="bass_4">{INSTRUMENT_LABELS.bass_4}</option>
                    </select>
                  </div>

                  <div className="field">
                    <label htmlFor="reg-level">Nivel</label>
                    <select
                      id="reg-level"
                      className="select"
                      value={level}
                      onChange={(e) => setLevel(e.target.value as SkillLevel)}
                    >
                      <option value="beginner">{LEVEL_LABELS.beginner}</option>
                      <option value="intermediate">{LEVEL_LABELS.intermediate}</option>
                      <option value="advanced">{LEVEL_LABELS.advanced}</option>
                    </select>
                  </div>
                </div>

                <button
                  type="submit"
                  className="btn btn-primary btn-hero"
                  disabled={submitting}
                  data-testid="register-submit-btn"
                  style={{ minHeight: 50, fontSize: '1.02rem' }}
                >
                  <UserPlus size={18} aria-hidden="true" />
                  {submitting ? 'Creando cuenta…' : 'Crear cuenta y empezar'}
                </button>
              </form>
            )}
          </div>
        </section>

        {/* Below-the-Fold Section 1: Cómo funciona */}
        <section id="como-funciona" className="landing-section" aria-label="Cómo funciona Music Gym">
          <div className="landing-section-head">
            <span className="section-label">METODOLOGÍA</span>
            <h2 style={{ fontSize: '1.45rem', color: 'var(--petrol)' }}>Cómo funciona</h2>
          </div>

          <div className="grid-3">
            <article className="card landing-step-card">
              <span className="landing-step-num mono">01</span>
              <h3 style={{ fontSize: '1.05rem', color: 'var(--ink)' }}>Calibrá tu velocidad real</h3>
              <p style={{ margin: 0, fontSize: '0.9rem', color: 'var(--ink-secondary)' }}>
                Con un test de rampa progresivo medís tus <strong>notas/s limpias</strong> por técnica.
                Cada rutina calcula sus escaleras de tempo sobre tu nivel real, sin adivinar BPM.
              </p>
            </article>

            <article className="card landing-step-card">
              <span className="landing-step-num mono">02</span>
              <h3 style={{ fontSize: '1.05rem', color: 'var(--ink)' }}>Tocá manos libres en el Atril</h3>
              <p style={{ margin: 0, fontSize: '0.9rem', color: 'var(--ink-secondary)' }}>
                Partitura y tablatura sincronizadas en vivo, metrónomo de precisión con audio guía, Modo
                Escenario oscuro, soporte para pedal Bluetooth o teclado y uso sin conexión.
              </p>
            </article>

            <article className="card landing-step-card">
              <span className="landing-step-num mono">03</span>
              <h3 style={{ fontSize: '1.05rem', color: 'var(--ink)' }}>Progresá cuidando tu técnica</h3>
              <p style={{ margin: 0, fontSize: '0.9rem', color: 'var(--ink-secondary)' }}>
                Las subidas de velocidad son graduales tras sesiones limpias, con tope semanal y pausas
                automáticas de alta intensidad si registrás cualquier molestia física.
              </p>
            </article>
          </div>
        </section>

        {/* Below-the-Fold Section 2: Para músicos y para docentes */}
        <section className="landing-section" aria-label="Para músicos y para docentes">
          <div className="grid-2">
            <article id="para-musicos" className="card stack">
              <div className="row" style={{ gap: '0.55rem' }}>
                <Music2 size={21} color="var(--petrol)" aria-hidden="true" />
                <h2 style={{ fontSize: '1.2rem', color: 'var(--petrol)' }}>Para músicos</h2>
              </div>
              <p style={{ margin: 0, fontSize: '0.92rem', color: 'var(--ink-secondary)' }}>
                Abrí la app, elegí tu práctica y empezá en segundos. Todo pensado para sostener el hábito sin
                fricción.
              </p>
              <ul className="landing-bullet-list">
                <li>
                  <CheckCircle2 size={16} color="var(--det-green)" aria-hidden="true" />
                  <span>Rutinas listas de 15 a 60 minutos para guitarra y bajo en varias afinaciones</span>
                </li>
                <li>
                  <Sliders size={16} color="var(--petrol)" aria-hidden="true" />
                  <span>Editor completo de rounds: agregá, editá, reordená, bloqueá o pedí ajustes al asistente</span>
                </li>
                <li>
                  <ShieldCheck size={16} color="var(--petrol-2)" aria-hidden="true" />
                  <span>Consultor de teoría musical con mapa interactivo de diapasón en C-D-E o Do-Re-Mi</span>
                </li>
              </ul>
            </article>

            <article id="para-docentes" className="card stack">
              <div className="row" style={{ gap: '0.55rem' }}>
                <GraduationCap size={21} color="var(--human-purple)" aria-hidden="true" />
                <h2 style={{ fontSize: '1.2rem', color: 'var(--human-purple)' }}>Para docentes y estudios</h2>
              </div>
              <p style={{ margin: 0, fontSize: '0.92rem', color: 'var(--ink-secondary)' }}>
                Acompañá la práctica semanal de tus alumnos con visibilidad clara de adherencia y cuidado
                físico.
              </p>
              <ul className="landing-bullet-list">
                <li>
                  <CheckCircle2 size={16} color="var(--det-green)" aria-hidden="true" />
                  <span>Asigná rutinas del catálogo: los tempos se adaptan automáticamente al perfil de cada alumno</span>
                </li>
                <li>
                  <Activity size={16} color="var(--petrol)" aria-hidden="true" />
                  <span>Tablero semanal de constancia, tendencias y alertas priorizadas exportable a CSV</span>
                </li>
                <li>
                  <ShieldCheck size={16} color="var(--human-purple)" aria-hidden="true" />
                  <span>Indicador de bienestar físico por semáforo que resguarda la privacidad de cada estudiante</span>
                </li>
              </ul>
            </article>
          </div>
        </section>
      </main>

      {/* Minimalist Footer */}
      <footer className="landing-footer">
        <div className="landing-footer-inner">
          <span style={{ color: 'var(--muted)', fontSize: '0.86rem' }}>
            <strong style={{ color: 'var(--petrol)' }}>Music Gym</strong> · Entrenamiento Musical Técnico
          </span>
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            onClick={() => focusAuthCard('login')}
          >
            Ir al acceso
          </button>
        </div>
      </footer>
    </div>
  );
};
