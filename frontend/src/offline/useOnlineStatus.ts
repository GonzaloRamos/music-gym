import { useCallback, useEffect, useState } from 'react';
import { offlineDb } from './db';

export function useOnlineStatus() {
  const [isOnline, setIsOnline] = useState<boolean>(
    typeof navigator !== 'undefined' ? navigator.onLine : true
  );
  const [pendingOutboxCount, setPendingOutboxCount] = useState<number>(0);

  const refreshOutboxCount = useCallback(async () => {
    const items = await offlineDb.listOutbox();
    setPendingOutboxCount(items.length);
  }, []);

  useEffect(() => {
    const onOnline = () => setIsOnline(true);
    const onOffline = () => setIsOnline(false);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    void refreshOutboxCount();
    const timer = window.setInterval(() => {
      void refreshOutboxCount();
    }, 5000);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
      window.clearInterval(timer);
    };
  }, [refreshOutboxCount]);

  return { isOnline, pendingOutboxCount, refreshOutboxCount };
}
