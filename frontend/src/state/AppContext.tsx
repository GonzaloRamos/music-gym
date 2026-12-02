import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { apiClient, flushOfflineOutbox, getAccessToken, setAccessToken } from '../api/client';
import {
  DEFAULT_OFFLINE_PROFILE,
  GOLDEN_OFFLINE_MEI,
  GOLDEN_OFFLINE_ROUTINE,
  OFFLINE_ROUTINE_SUMMARIES,
} from '../api/demoFallback';
import { offlineDb } from '../offline/db';
import { useOnlineStatus } from '../offline/useOnlineStatus';
import type {
  AuthUser,
  NoteNaming,
  ReadyzResponse,
  RegisterRequest,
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
  user: AuthUser | null;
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
  login: (identifier: string, password: string) => Promise<void>;
  register: (payload: RegisterRequest) => Promise<void>;
  logout: () => void;
  selectRoutine: (routineId: string) => Promise<RoutineDetail | null>;
  refreshRoutines: () => Promise<void>;
  refreshProfile: () => Promise<void>;
  setActiveRoutineDirect: (routine: RoutineDetail) => void;
  syncOutboxNow: () => Promise<number>;
}

const AppContext = createContext<AppContextValue | null>(null);

function defaultViewForRole(role: AuthUser['role']): AppView {
  if (role === 'platform_admin') return 'admin';
  if (role === 'teacher') return 'teacher';
  return 'home';
}

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isOnline, pendingOutboxCount, refreshOutboxCount } = useOnlineStatus();

  const [view, setView] = useState<AppView>('home');
  const [user, setUser] = useState<AuthUser | null>(null);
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
      // keep current profile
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
      // keep current routines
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

  const login = useCallback(
    async (identifier: string, password: string) => {
      const loginRes = await apiClient.login(identifier, password);
      setAccessToken(loginRes.access_token);
      setView(defaultViewForRole(loginRes.user.role));
      await hydrateAfterAuth(loginRes.user);
    },
    [hydrateAfterAuth]
  );

  const register = useCallback(
    async (payload: RegisterRequest) => {
      const regRes = await apiClient.register(payload);
      setAccessToken(regRes.access_token);
      setView(defaultViewForRole(regRes.user.role));
      await hydrateAfterAuth(regRes.user);
    },
    [hydrateAfterAuth]
  );

  const logout = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    setView('home');
    setProfile(DEFAULT_OFFLINE_PROFILE);
    setRoutines(OFFLINE_ROUTINE_SUMMARIES);
    setActiveRoutine(GOLDEN_OFFLINE_ROUTINE);
    setActiveMeiXml(GOLDEN_OFFLINE_MEI);
    setCompletedSession(null);
    setStageMode(false);
  }, []);

  // Restore existing authenticated session ONLY (never auto-login)
  useEffect(() => {
    if (bootStartedRef.current) return;
    bootStartedRef.current = true;
    let active = true;

    const boot = async () => {
      try {
        const rz = await apiClient.readyz().catch(() => null);
        if (!active) return;
        if (rz) {
          setReadyz(rz);
          setBackendConnected(true);
        }

        const existingToken = getAccessToken();
        if (existingToken) {
          try {
            const me = await apiClient.me();
            if (!active) return;
            setView(defaultViewForRole(me.role));
            await hydrateAfterAuth(me);
          } catch {
            setAccessToken(null);
            if (active) setUser(null);
          }
        }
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

  // Auto-flush outbox when connectivity returns and user is logged in
  useEffect(() => {
    if (user && isOnline && backendConnected && pendingOutboxCount > 0) {
      void flushOfflineOutbox().then(() => refreshOutboxCount());
    }
  }, [user, isOnline, backendConnected, pendingOutboxCount, refreshOutboxCount]);

  const setNoteNaming = useCallback(
    (naming: NoteNaming) => {
      setNoteNamingState(naming);
      setUser((prev) => (prev ? { ...prev, note_naming: naming } : prev));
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
        login,
        register,
        logout,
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
