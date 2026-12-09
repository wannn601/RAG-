import type {
  ChatSession,
  ChunkItem,
  DocumentItem,
  EvalCase,
  EvalConfig,
  EvalRun,
  EvalRunDetail,
  KnowledgeBase,
  User,
} from './types';

const BASE = '/api/v1';
const TOKEN_KEY = 'rag_token';

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? '';
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  code: number;
  status: number;

  constructor(message: string, code: number, status: number) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
  }
}

interface ApiEnvelope<T> {
  code: number;
  message: string;
  data: T;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers ?? {});
  const token = getToken();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetch(`${BASE}${path}`, { ...options, headers });

  if (response.status === 401 && !path.startsWith('/auth/login')) {
    clearToken();
    if (window.location.pathname !== '/login') {
      window.location.href = '/login';
    }
  }

  let payload: ApiEnvelope<T> | null = null;
  try {
    payload = (await response.json()) as ApiEnvelope<T>;
  } catch {
    payload = null;
  }

  if (!response.ok || !payload || payload.code !== 0) {
    throw new ApiError(
      payload?.message ?? `请求失败（${response.status}）`,
      payload?.code ?? response.status,
      response.status,
    );
  }
  return payload.data;
}

export const api = {
  register: (email: string, password: string) =>
    request<User>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),

  login: async (email: string, password: string) => {
    const data = await request<{ access_token: string; token_type: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
    setToken(data.access_token);
    return data;
  },

  me: () => request<User>('/auth/me'),

  listKb: () => request<KnowledgeBase[]>('/kb'),

  createKb: (payload: { name: string; description?: string; chunk_strategy?: string }) =>
    request<KnowledgeBase>('/kb', { method: 'POST', body: JSON.stringify(payload) }),

  getKb: (kbId: number) => request<KnowledgeBase>(`/kb/${kbId}`),

  deleteKb: (kbId: number) => request<{ deleted: number }>(`/kb/${kbId}`, { method: 'DELETE' }),

  listDocuments: (kbId: number) => request<DocumentItem[]>(`/kb/${kbId}/documents`),

  uploadDocument: (kbId: number, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<DocumentItem>(`/kb/${kbId}/documents`, { method: 'POST', body: form });
  },

  getDocument: (docId: number) => request<DocumentItem>(`/documents/${docId}`),

  deleteDocument: (docId: number) =>
    request<{ deleted: number }>(`/documents/${docId}`, { method: 'DELETE' }),

  listChunks: (docId: number) => request<ChunkItem[]>(`/documents/${docId}/chunks`),

  listSessions: (kbId: number) => request<ChatSession[]>(`/sessions?kb_id=${kbId}`),

  listMessages: (sessionId: number) =>
    request<Array<Record<string, unknown>>>(`/sessions/${sessionId}/messages`),

  deleteSession: (sessionId: number) =>
    request<{ deleted: number }>(`/sessions/${sessionId}`, { method: 'DELETE' }),

  listEvalCases: (kbId: number) => request<EvalCase[]>(`/eval/cases?kb_id=${kbId}`),

  importEvalCases: (kbId: number, file: File) => {
    const form = new FormData();
    form.append('kb_id', String(kbId));
    form.append('file', file);
    return request<{ imported: number; skipped: number; total: number }>('/eval/cases/import', {
      method: 'POST',
      body: form,
    });
  },

  startEval: (kbId: number, configs: EvalConfig[]) =>
    request<EvalRun>('/eval/run', {
      method: 'POST',
      body: JSON.stringify({ kb_id: kbId, configs }),
    }),

  listEvalRuns: (kbId: number) => request<EvalRun[]>(`/eval/runs?kb_id=${kbId}`),

  getEvalRun: (runId: number) => request<EvalRunDetail>(`/eval/runs/${runId}`),

  exportEvalRun: async (runId: number) => {
    const response = await fetch(`${BASE}/eval/runs/${runId}/export`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    });
    if (!response.ok) {
      throw new ApiError('导出失败', response.status, response.status);
    }
    return response.text();
  },
};

export interface StreamHandlers {
  onCitations: (citations: import('./types').Citation[]) => void;
  onDelta: (text: string) => void;
  onDone: (payload: { message_id: number; usage: { prompt_tokens: number; completion_tokens: number }; latency_ms: number }) => void;
  onError: (message: string) => void;
}

/** 用 fetch + ReadableStream 解析 SSE（问答是 POST，不能使用 EventSource）。 */
export async function streamChat(
  payload: { kb_id: number; session_id: number | null; question: string },
  handlers: StreamHandlers,
): Promise<{ sessionId: number | null }> {
  const response = await fetch(`${BASE}/chat/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${getToken()}`,
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok || !response.body) {
    let message = `请求失败（${response.status}）`;
    try {
      const body = (await response.json()) as { message?: string };
      if (body.message) message = body.message;
    } catch {
      /* 忽略 */
    }
    handlers.onError(message);
    return { sessionId: payload.session_id };
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let sessionId = payload.session_id;
  const header = response.headers.get('X-Session-Id');
  if (header) sessionId = Number(header);

  const dispatch = (event: string, data: string) => {
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(data) as Record<string, unknown>;
    } catch {
      return;
    }
    if (event === 'citations') {
      handlers.onCitations((parsed.citations as import('./types').Citation[]) ?? []);
    } else if (event === 'delta') {
      handlers.onDelta(String(parsed.text ?? ''));
    } else if (event === 'done') {
      handlers.onDone(
        parsed as unknown as {
          message_id: number;
          usage: { prompt_tokens: number; completion_tokens: number };
          latency_ms: number;
        },
      );
    } else if (event === 'error') {
      handlers.onError(String(parsed.message ?? '生成失败'));
    }
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split('\n\n');
    buffer = blocks.pop() ?? '';
    for (const block of blocks) {
      let event = 'message';
      const dataLines: string[] = [];
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
      }
      if (dataLines.length > 0) {
        dispatch(event, dataLines.join('\n'));
      }
    }
  }

  return { sessionId };
}
