// frontend/src/hooks/use-notifications-sse.ts
/**
 * SSE hook — connects to /notifications/stream and keeps the notification
 * store in sync with the server in real-time.
 *
 * - Opens an EventSource on mount.
 * - Handles `notification`, `unread`, and `ping` events.
 * - Tears down the connection on unmount or when the user logs out.
 * - Back-fills with a full list fetch on first connect so the store
 *   starts populated even before the stream fires anything.
 */
'use client';

import { useEffect, useRef } from 'react';
import { useNotificationStore } from '@/components/layout/app-shell';
import { useAuthStore } from '@/lib/auth-store';
import { listNotifications, getStreamTicket, type BackendNotification } from '@/lib/api/notifications';

// Same-origin in production/preview (see vercel.json's /api/* rewrite);
// local `next dev` without `vercel dev` still needs the direct backend URL.
const BASE_URL = process.env.NEXT_PUBLIC_API_URL || '/api';

export function useNotificationsSSE() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const { setNotifications, addNotification, setUnreadCount } = useNotificationStore();
  const esRef = useRef<EventSource | null>(null);
  const retryTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryCountRef = useRef(0);

  useEffect(() => {
    if (!isAuthenticated) {
      // Clean up any open connection when logged out
      esRef.current?.close();
      esRef.current = null;
      return;
    }

    // Initial populate — fetch the most recent notifications right away
    listNotifications({ limit: 50 })
      .then((notifications) => setNotifications(mapAll(notifications)))
      .catch(() => {/* non-fatal */});

    function scheduleReconnect() {
      // Exponential backoff: 2s, 4s, 8s … capped at 60s
      const delay = Math.min(2000 * 2 ** retryCountRef.current, 60_000);
      retryCountRef.current += 1;
      retryTimeoutRef.current = setTimeout(() => {
        if (isAuthenticated) connect();
      }, delay);
    }

    async function connect() {
      // Tickets are single-use and short-lived (30s) — mint a fresh one for
      // every connection attempt, including reconnects. EventSource can't
      // send an Authorization header, so this replaces passing the real
      // access token in the URL (which would land in access/proxy logs).
      let ticket: string;
      try {
        ticket = (await getStreamTicket()).ticket;
      } catch {
        scheduleReconnect(); // not authenticated (yet) or backend unreachable
        return;
      }

      const url = `${BASE_URL}/notifications/stream?ticket=${encodeURIComponent(ticket)}`;
      const es = new EventSource(url);
      esRef.current = es;

      es.addEventListener('notification', (e: MessageEvent) => {
        try {
          const raw: BackendNotification = JSON.parse(e.data as string);
          addNotification(mapOne(raw));
        } catch {
          // Malformed event — ignore
        }
      });

      es.addEventListener('unread', (e: MessageEvent) => {
        try {
          const { count } = JSON.parse(e.data as string) as { count: number };
          setUnreadCount(count);
        } catch {/* ignore */}
      });

      es.addEventListener('ping', () => {
        // Heartbeat received — connection is alive, reset retry counter
        retryCountRef.current = 0;
      });

      es.onerror = () => {
        es.close();
        esRef.current = null;
        scheduleReconnect();
      };
    }

    connect();

    return () => {
      esRef.current?.close();
      esRef.current = null;
      if (retryTimeoutRef.current) clearTimeout(retryTimeoutRef.current);
    };
  }, [isAuthenticated]);  // eslint-disable-line react-hooks/exhaustive-deps
}

// ── Mapping helpers ───────────────────────────────────────────────────────────

function mapOne(n: BackendNotification) {
  return {
    id: n.id,
    type: n.type,
    title: n.title,
    message: n.message,
    link: n.link ?? undefined,
    is_read: n.is_read,
    created_at: n.created_at,
  };
}

function mapAll(notifications: BackendNotification[]) {
  return notifications.map(mapOne);
}
