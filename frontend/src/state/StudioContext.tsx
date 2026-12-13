import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { api } from "@/api/client";
import type {
  ActivityEntry,
  ProjectSummary,
  QueueStatus,
  Usage,
  WsEvent,
} from "@/api/types";

export type ConnectionState = "connecting" | "connected" | "disconnected";

type ProjectRealtimeEvent = Extract<WsEvent, { type: "project" }>;

interface StudioContextValue {
  projects: ProjectSummary[];
  usage: Usage | null;
  queue: QueueStatus | null;
  connection: ConnectionState;
  activity: ActivityEntry[];
  projectEvents: Record<string, ProjectRealtimeEvent>;
  loading: boolean;
  error: string | null;
  refreshProjects: () => Promise<void>;
  refreshUsage: () => Promise<void>;
  refreshQueue: () => Promise<void>;
  refreshAll: () => Promise<void>;
}

const StudioContext = createContext<StudioContextValue | null>(null);

function websocketUrl(): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/api/ws/events`;
}

let activitySequence = 0;

export function StudioProvider({ children }: { children: ReactNode }): JSX.Element {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [queue, setQueue] = useState<QueueStatus | null>(null);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [activity, setActivity] = useState<ActivityEntry[]>([]);
  const [projectEvents, setProjectEvents] = useState<
    Record<string, ProjectRealtimeEvent>
  >({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const reconnectRef = useRef<number | null>(null);
  const closedRef = useRef(false);

  const refreshProjects = useCallback(async () => {
    try {
      setProjects(await api.listProjects());
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Error cargando proyectos");
    }
  }, []);

  const refreshUsage = useCallback(async () => {
    try {
      setUsage(await api.getUsage());
    } catch {
      // La cuota es informativa; el error global ya se muestra en otro lugar.
    }
  }, []);

  const refreshQueue = useCallback(async () => {
    try {
      setQueue(await api.getQueue());
    } catch {
      // El WebSocket también publica la cola.
    }
  }, []);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    await Promise.all([refreshProjects(), refreshUsage(), refreshQueue()]);
    setLoading(false);
  }, [refreshProjects, refreshQueue, refreshUsage]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    closedRef.current = false;

    const connect = (): void => {
      if (closedRef.current) return;
      setConnection("connecting");
      let socket: WebSocket;
      try {
        socket = new WebSocket(websocketUrl());
      } catch {
        setConnection("disconnected");
        scheduleReconnect();
        return;
      }
      socketRef.current = socket;

      socket.onopen = () => {
        setConnection("connected");
      };

      socket.onmessage = (message) => {
        let event: WsEvent;
        try {
          event = JSON.parse(String(message.data)) as WsEvent;
        } catch {
          return;
        }
        if (event.type === "snapshot") {
          setProjects(event.projects);
          setUsage(event.usage);
          if (event.queue) setQueue(event.queue);
          setLoading(false);
          return;
        }
        if (event.type === "project") {
          setProjects((current) =>
            current.map((project) =>
              project.id === event.project_id
                ? {
                    ...project,
                    status: event.status,
                    progress: event.progress,
                    current_stage: event.current_stage,
                    error_message: event.error_message,
                    duration_seconds: event.duration_seconds,
                    updated_at: new Date().toISOString(),
                  }
                : project,
            ),
          );
          setProjectEvents((current) => ({
            ...current,
            [event.project_id]: event,
          }));
          return;
        }
        if (event.type === "usage") {
          setUsage(event.usage);
          return;
        }
        if (event.type === "queue") {
          setQueue(event.status);
          return;
        }
        if (event.type === "log") {
          activitySequence += 1;
          const entry: ActivityEntry = {
            id: `activity-${activitySequence}`,
            type: "log",
            projectId: event.project_id,
            level: event.level,
            message: event.message,
            scene: event.scene,
            timestamp: event.timestamp,
          };
          setActivity((current) => [entry, ...current].slice(0, 150));
        }
      };

      socket.onclose = () => {
        socketRef.current = null;
        setConnection("disconnected");
        scheduleReconnect();
      };

      socket.onerror = () => {
        setConnection("disconnected");
        socket.close();
      };
    };

    const scheduleReconnect = (): void => {
      if (closedRef.current) return;
      if (reconnectRef.current !== null) return;
      reconnectRef.current = window.setTimeout(() => {
        reconnectRef.current = null;
        connect();
      }, 2500);
    };

    connect();

    return () => {
      closedRef.current = true;
      if (reconnectRef.current !== null) {
        window.clearTimeout(reconnectRef.current);
        reconnectRef.current = null;
      }
      socketRef.current?.close();
      socketRef.current = null;
    };
  }, []);

  const value = useMemo<StudioContextValue>(
    () => ({
      projects,
      usage,
      queue,
      connection,
      activity,
      projectEvents,
      loading,
      error,
      refreshProjects,
      refreshUsage,
      refreshQueue,
      refreshAll,
    }),
    [
      projects,
      usage,
      queue,
      connection,
      activity,
      projectEvents,
      loading,
      error,
      refreshProjects,
      refreshUsage,
      refreshQueue,
      refreshAll,
    ],
  );

  return <StudioContext.Provider value={value}>{children}</StudioContext.Provider>;
}

export function useStudio(): StudioContextValue {
  const value = useContext(StudioContext);
  if (!value) {
    throw new Error("useStudio debe usarse dentro de StudioProvider");
  }
  return value;
}
