import React from 'react';
import { NavShell } from './components/NavShell';
import { AdminConsoleView } from './features/admin/AdminConsoleView';
import { EditorRemixView } from './features/editor/EditorRemixView';
import { HomeView } from './features/home/HomeView';
import { OnboardingRampView } from './features/onboarding/OnboardingRampView';
import { AtrilPlayerView } from './features/player/AtrilPlayerView';
import { PostSessionView } from './features/postsession/PostSessionView';
import { ProgressTheoryView } from './features/progress/ProgressTheoryView';
import { TeacherPanelView } from './features/teacher/TeacherPanelView';
import { AppProvider, useApp } from './state/AppContext';

const ActiveScreen: React.FC = () => {
  const { view } = useApp();

  return (
    <div className="app-shell">
      <NavShell />
      <main
        id="main-content"
        className={`main-content ${view === 'player' ? 'player-fullscreen' : ''}`}
      >
        {view === 'home' && <HomeView />}
        {view === 'onboarding' && <OnboardingRampView />}
        {view === 'player' && <AtrilPlayerView />}
        {view === 'postsession' && <PostSessionView />}
        {view === 'editor' && <EditorRemixView />}
        {view === 'progress' && <ProgressTheoryView />}
        {view === 'teacher' && <TeacherPanelView />}
        {view === 'admin' && <AdminConsoleView />}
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
