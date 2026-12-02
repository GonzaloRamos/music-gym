import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { apiClient, flushOfflineOutbox, getAccessToken, setAccessToken } from '../api/client';
import {
  DEFAULT_OFFLINE_PROFILE,
  DEFAULT_OFFLINE_USER,
  GOLDEN_OFFLINE_MEI,
  GOLDEN_OFFLINE_ROUTINE,
  OFFLINE_ROUTINE_SUMMARIES,
  SEEDED_DEMO_PERSONAS,
} from '../api/demoFallback';
import { offlineDb } from '../offline/db';
import { useOnlineStatus } from '../offline/useOnlineStatus';
import type {
  AuthUser,
  DemoPersona,
  NoteNaming,
  ReadyzResponse,
  RoutineDetail,
  RoutineSummary,
  TechnicalProfile,
} from '../types/api';

export type AppView =
  | 'home'
  | 'onboarding'
  | 'player'
  | 'postsession'
  | 'editor'
  | 'progress'
  | 'teacher'
  | 'admin';

export type TextScale = 'S' | 'M' | 'L' | 'XL';

export interface CompletedSessionContext {
  sessionId: string;
  routine: RoutineDetail;
  completedRoundSlots: number[];
  earlyExitReason: 'completed' | 'discomfort' | 'stopped';
  startedAt: string;
}

interface AppContextValue {
  view: AppView;
  setView: (v: AppView) => void;
  personas: DemoPersona[];
  user: AuthUser;
  profile: TechnicalProfile;
  routines: RoutineSummary[];
  activeRoutine: RoutineDetail;
  activeMeiXml: string | null;
  readyz: ReadyzResponse | null;
  backendConnected: boolean;
  isOnline: boolean;
  pendingOutboxCount: number;
  loadingAuth: boolean;
  noteNaming: NoteNaming;
  setNoteNaming: (n: NoteNaming) => void;
  stageMode: boolean;
  setStageMode: (v: boolean) => void;
  textScale: TextScale;
  setTextScale: (s: TextScale) => void;
  completedSession: CompletedSessionContext | null;
  setCompletedSession: (ctx: CompletedSessionContext | null) => void;
  switchPersona: (email: string) => Promise<void>;
  selectRoutine: (routineId: string) => Promise<RoutineDetail | null>;
  refreshRoutines: () => Promise<void>;
  refreshProfile: () => Promise<void>;
  setActiveRoutineDirect: (routine: RoutineDetail) => void;
  syncOutboxNow: () => Promise<number>;
}

const AppContext = createContext<AppContextValue | null>(null);

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isOnline, pendingOutboxCount, refreshOutboxCount } = useOnlineStatus();

  const [view, setView] = useState<AppView>('home');
  const [personas, setPersonas] = useState<DemoPersona[]>(SEEDED_DEMO_PERSONAS);
  const [user, setUser] = useState<AuthUser>(DEFAULT_OFFLINE_USER);
  const [profile, setProfile] = useState<TechnicalProfile>(DEFAULT_OFFLINE_PROFILE);
  const [routines, setRoutines] = useState<RoutineSummary[]>(OFFLINE_ROUTINE_SUMMARIES);
  const [activeRoutine, setActiveRoutine] = useState<RoutineDetail>(GOLDEN_OFFLINE_ROUTINE);
  const [activeMeiXml, setActiveMeiXml] = useState<string | null>(GOLDEN_OFFLINE_MEI);
  const [readyz, setReadyz] = useState<ReadyzResponse | null>(null);
  const [backendConnected, setBackendConnected] = useState<boolean>(false);
  const [loadingAuth, setLoadingAuth] = useState<boolean>(true);

  const [noteNaming, setNoteNamingState] = useState<NoteNaming>('cde');
  const [stageMode, setStageMode] = useState<boolean>(false);
  const [textScale, setTextScale] = useState<TextScale>('M');
  const [completedSession, setCompletedSession] = useState<CompletedSessionContext | null>(null);
  const bootStartedRef = useRef<boolean>(false);

  // Reflect Stage Mode & Text Scale on documentElement
  useEffect(() => {
    document.documentElement.setAttribute('data-stage-mode', String(stageMode));
  }, [stageMode]);

  useEffect(() => {
    document.documentElement.setAttribute('data-text-scale', textScale);
  }, [textScale]);

  const loadRoutineMei = useCallback(async (routine: RoutineDetail) => {
    const cacheKey = `${routine.id}:${routine.content_hash}`;
    const cached = await offlineDb.getPiece(cacheKey);
    if (cached?.mei_xml) {
      setActiveMeiXml(cached.mei_xml);
      return;
    }
    try {
      const xml = await apiClient.getRoutineScoreMei(routine.id);
      setActiveMeiXml(xml);
      await offlineDb.putPiece({
        key: cacheKey,
        routine_id: routine.id,
        content_hash: routine.content_hash,
        mei_xml: xml,
        updated_at: new Date().toISOString(),
      });
    } catch {
      setActiveMeiXml(GOLDEN_OFFLINE_MEI);
    }
  }, []);

  const selectRoutine = useCallback(
    async (routineId: string): Promise<RoutineDetail | null> => {
      try {
        const detail = await apiClient.getRoutine(routineId);
        setActiveRoutine(detail);
        void loadRoutineMei(detail);
        return detail;
      } catch {
        return null;
      }
    },
    [loadRoutineMei]
  );

  const refreshProfile = useCallback(async () => {
    try {
      const prof = await apiClient.getProfile();
      setProfile(prof);
    } catch {
      // keep current/offline profile
    }
  }, []);

  const refreshRoutines = useCallback(async () => {
    try {
      const res = await apiClient.listRoutines();
      setRoutines(res.items);
      if (res.items.length > 0) {
        const firstDetail = await apiClient.getRoutine(res.items[0].id);
        setActiveRoutine(firstDetail);
        void loadRoutineMei(firstDetail);
      }
    } catch {
      // offline fallback preserved
    }
  }, [loadRoutineMei]);

  const hydrateAfterAuth = useCallback(
    async (authUser: AuthUser) => {
      setUser(authUser);
      setNoteNamingState(authUser.note_naming || 'cde');
      setBackendConnected(true);
      await Promise.all([refreshProfile(), refreshRoutines()]);
      const flushed = await flushOfflineOutbox();
      if (flushed > 0) await refreshOutboxCount();
    },
    [refreshProfile, refreshRoutines, refreshOutboxCount]
  );

  const switchPersona = useCallback(
    async (email: string) => {
      setLoadingAuth(true);
      try {
        const loginRes = await apiClient.login(email);
        setAccessToken(loginRes.access_token);
        // Switch view synchronously BEFORE awaiting hydration so role-restricted views unmount first
        if (loginRes.user.role === 'platform_admin') {
          setView('admin');
        } else if (loginRes.user.role === 'teacher') {
          setView('teacher');
        } else {
          setView('home');
        }
        await hydrateAfterAuth(loginRes.user);
      } catch {
        // Offline demo persona switch
        const found = personas.find((p) => p.email === email) ?? SEEDED_DEMO_PERSONAS[0];
        setUser({
          ...found,
          locale: 'es-AR',
          note_naming: noteNaming,
          ai_quota_used: 3,
          ai_quota_limit: 13,
        });
        setBackendConnected(false);
        if (found.role === 'platform_admin') setView('admin');
        else if (found.role === 'teacher') setView('teacher');
        else setView('home');
      } finally {
        setLoadingAuth(false);
      }
    },
    [hydrateAfterAuth, noteNaming, personas]
  );

  // Initial bootstrap: check readyz, fetch personas, restore session or auto-login Lucía (runs strictly once)
  useEffect(() => {
    if (bootStartedRef.current) return;
    bootStartedRef.current = true;
    let active = true;
    const boot = async () => {
      try {
        const [rz, personaResp] = await Promise.all([
          apiClient.readyz().catch(() => null),
          apiClient.listPersonas().catch(() => null),
        ]);
        if (!active) return;
        if (rz) setReadyz(rz);
        if (personaResp?.personas?.length) {
          setPersonas(personaResp.personas);
        }

        const existingToken = getAccessToken();
        if (existingToken) {
          try {
            const me = await apiClient.me();
            if (!active) return;
            await hydrateAfterAuth(me);
            setLoadingAuth(false);
            return;
          } catch {
            setAccessToken(null);
          }
        }

        // Auto-authenticate first demo persona (Lucía Fernández) for immediate 1-tap «Abrí y tocá»
        const defaultEmail = personaResp?.personas?.[0]?.email ?? 'lucia@musicgym.demo';
        const loginRes = await apiClient.login(defaultEmail);
        if (!active) return;
        setAccessToken(loginRes.access_token);
        await hydrateAfterAuth(loginRes.user);
      } catch {
        if (!active) return;
        setBackendConnected(false);
      } finally {
        if (active) setLoadingAuth(false);
      }
    };
    void boot();
    return () => {
      active = false;
      bootStartedRef.current = false;
    };
  }, [hydrateAfterAuth]);

  // Auto-flush outbox when connectivity returns
  useEffect(() => {
    if (isOnline && backendConnected && pendingOutboxCount > 0) {
      void flushOfflineOutbox().then(() => refreshOutboxCount());
    }
  }, [isOnline, backendConnected, pendingOutboxCount, refreshOutboxCount]);

  const setNoteNaming = useCallback(
    (naming: NoteNaming) => {
      setNoteNamingState(naming);
      setUser((prev) => ({ ...prev, note_naming: naming }));
      if (backendConnected) {
        void apiClient.updateProfile({ note_naming: naming }).catch(() => undefined);
      }
    },
    [backendConnected]
  );

  const setActiveRoutineDirect = useCallback(
    (routine: RoutineDetail) => {
      setActiveRoutine(routine);
      void loadRoutineMei(routine);
    },
    [loadRoutineMei]
  );

  const syncOutboxNow = useCallback(async () => {
    const flushed = await flushOfflineOutbox();
    await refreshOutboxCount();
    return flushed;
  }, [refreshOutboxCount]);

  return (
    <AppContext.Provider
      value={{
        view,
        setView,
        personas,
        user,
        profile,
        routines,
        activeRoutine,
        activeMeiXml,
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
        completedSession,
        setCompletedSession,
        switchPersona,
        selectRoutine,
        refreshRoutines,
        refreshProfile,
        setActiveRoutineDirect,
        syncOutboxNow,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp debe usarse dentro de AppProvider');
  return ctx;
}
