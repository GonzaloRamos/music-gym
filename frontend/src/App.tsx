import React from 'react';
import { NavShell } from './components/NavShell';
import { AdminConsoleView } from './features/admin/AdminConsoleView';
import { LoginView } from './features/auth/LoginView';
import { EditorRemixView } from './features/editor/EditorRemixView';
import { HomeView } from './features/home/HomeView';
import { OnboardingRampView } from './features/onboarding/OnboardingRampView';
import { AtrilPlayerView } from './features/player/AtrilPlayerView';
import { PostSessionView } from './features/postsession/PostSessionView';
import { ProgressTheoryView } from './features/progress/ProgressTheoryView';
import { TeacherPanelView } from './features/teacher/TeacherPanelView';
import { AppProvider, useApp } from './state/AppContext';

const ActiveScreen: React.FC = () => {
  const { view, user, loadingAuth } = useApp();

  if (loadingAuth) {
    return (
      <div className="auth-shell">
        <div className="card" style={{ padding: '1.5rem 2rem', textAlign: 'center' }}>
          <strong style={{ color: 'var(--petrol)' }}>Cargando Music Gym…</strong>
        </div>
      </div>
    );
  }

  if (!user) {
    return <LoginView />;
  }

  const canViewTeacher =
    user.role === 'teacher' || user.role === 'school_admin' || user.role === 'platform_admin';
  const canViewAdmin = user.role === 'platform_admin' || user.role === 'school_admin';

  const isPlayer = view === 'player';

  return (
    <div className={`app-shell ${isPlayer ? 'app-shell-player' : ''}`}>
      {!isPlayer && <NavShell />}
      <main
        id="main-content"
        className={`main-content ${isPlayer ? 'player-fullscreen' : ''}`}
      >
        {view === 'home' && <HomeView />}
        {view === 'onboarding' && <OnboardingRampView />}
        {view === 'player' && <AtrilPlayerView />}
        {view === 'postsession' && <PostSessionView />}
        {view === 'editor' && <EditorRemixView />}
        {view === 'progress' && <ProgressTheoryView />}
        {view === 'teacher' && (canViewTeacher ? <TeacherPanelView /> : <HomeView />)}
        {view === 'admin' && (canViewAdmin ? <AdminConsoleView /> : <HomeView />)}
      </main>
    </div>
  );
};

export const App: React.FC = () => (
  <AppProvider>
    <ActiveScreen />
  </AppProvider>
);

export default App;
