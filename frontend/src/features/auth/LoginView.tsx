import React, { useState } from 'react';
import { Eye, EyeOff, LogIn, UserPlus } from 'lucide-react';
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
    <div className="auth-shell">
      <main className="auth-card card" aria-label="Acceso a Music Gym">
        <div className="auth-header">
          <img src="/icons/icon.svg" alt="" width={44} height={44} />
          <div>
            <h1 className="brand-title" style={{ fontSize: '1.55rem' }}>
              Music Gym
            </h1>
            <p className="brand-sub" style={{ margin: '0.15rem 0 0' }}>
              Entrenamiento Musical
            </p>
          </div>
        </div>

        <p style={{ margin: '0 0 1rem', color: 'var(--ink-secondary)', fontSize: '0.92rem' }}>
          Rutinas guiadas, partitura y tablatura sincronizada en tu atril, y seguimiento real de tu velocidad limpia.
        </p>

        <div className="auth-tabs" role="tablist" aria-label="Tipo de acceso">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'login'}
            className={`btn ${tab === 'login' ? 'btn-primary' : ''}`}
            style={{ flex: 1 }}
            onClick={() => {
              setTab('login');
              setError(null);
            }}
          >
            <LogIn size={16} aria-hidden="true" />
            Iniciar sesión
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'register'}
            className={`btn ${tab === 'register' ? 'btn-primary' : ''}`}
            style={{ flex: 1 }}
            onClick={() => {
              setTab('register');
              setError(null);
            }}
          >
            <UserPlus size={16} aria-hidden="true" />
            Crear cuenta
          </button>
        </div>

        {error && (
          <div className="callout danger" role="alert" style={{ marginTop: '0.85rem' }}>
            {error}
          </div>
        )}

        {tab === 'login' ? (
          <form onSubmit={(e) => void handleLoginSubmit(e)} className="stack" style={{ marginTop: '1rem' }}>
            <div className="field">
              <label htmlFor="login-identifier">Usuario o correo electrónico</label>
              <input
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
                  {showPassword ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              className="btn btn-primary btn-hero"
              disabled={submitting}
              data-testid="login-submit-btn"
            >
              <LogIn size={18} aria-hidden="true" />
              {submitting ? 'Ingresando…' : 'Ingresar'}
            </button>
          </form>
        ) : (
          <form onSubmit={(e) => void handleRegisterSubmit(e)} className="stack" style={{ marginTop: '1rem' }}>
            <div className="field">
              <label htmlFor="reg-name">Nombre y apellido</label>
              <input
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
                  {showPassword ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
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
            >
              <UserPlus size={18} aria-hidden="true" />
              {submitting ? 'Creando cuenta…' : 'Crear cuenta y empezar'}
            </button>
          </form>
        )}
      </main>
    </div>
  );
};
