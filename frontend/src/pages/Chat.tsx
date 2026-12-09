import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, streamChat } from '../api';
import CitationPanel from '../components/CitationPanel';
import MessageBubble from '../components/MessageBubble';
import type { ChatMessage, ChatSession, Citation, KnowledgeBase } from '../types';

function toMessage(row: Record<string, unknown>): ChatMessage {
  return {
    id: Number(row.id),
    role: (row.role as 'user' | 'assistant') ?? 'assistant',
    content: String(row.content ?? ''),
    citations: (row.citations as Citation[]) ?? [],
    prompt_tokens: Number(row.prompt_tokens ?? 0),
    completion_tokens: Number(row.completion_tokens ?? 0),
    latency_ms: Number(row.latency_ms ?? 0),
  };
}

export default function Chat() {
  const { kbId } = useParams();
  const kb = Number(kbId);

  const [kbInfo, setKbInfo] = useState<KnowledgeBase | null>(null);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [activeSession, setActiveSession] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [citations, setCitations] = useState<Citation[]>([]);
  const [activeCitation, setActiveCitation] = useState<number | null>(null);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const bottomRef = useRef<HTMLDivElement>(null);

  const loadSessions = useCallback(async () => {
    try {
      setSessions(await api.listSessions(kb));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载会话失败');
    }
  }, [kb]);

  useEffect(() => {
    api.getKb(kb).then(setKbInfo).catch(() => undefined);
    void loadSessions();
  }, [kb, loadSessions]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const openSession = async (sessionId: number) => {
    if (sending) return;
    setError('');
    setActiveSession(sessionId);
    setActiveCitation(null);
    try {
      const rows = await api.listMessages(sessionId);
      const mapped = rows.map(toMessage);
      setMessages(mapped);
      const lastAssistant = [...mapped].reverse().find((item) => item.role === 'assistant');
      setCitations(lastAssistant?.citations ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载消息失败');
    }
  };

  const startNew = () => {
    if (sending) return;
    setActiveSession(null);
    setMessages([]);
    setCitations([]);
    setActiveCitation(null);
    setError('');
  };

  const removeSession = async (sessionId: number) => {
    if (!window.confirm('确认删除该会话？')) return;
    try {
      await api.deleteSession(sessionId);
      if (activeSession === sessionId) startNew();
      await loadSessions();
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除会话失败');
    }
  };

  const send = async () => {
    const question = input.trim();
    if (!question || sending) return;

    setInput('');
    setError('');
    setSending(true);

    const userMessage: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: question,
      citations: [],
    };
    const assistantKey = `a-${Date.now()}`;
    setMessages((previous) => [
      ...previous,
      userMessage,
      { id: assistantKey, role: 'assistant', content: '', citations: [], pending: true },
    ]);
    setCitations([]);
    setActiveCitation(null);

    try {
      const result = await streamChat(
        { kb_id: kb, session_id: activeSession, question },
        {
          onCitations: (list) => {
            setCitations(list);
            setMessages((previous) =>
              previous.map((item) => (item.id === assistantKey ? { ...item, citations: list } : item)),
            );
          },
          onDelta: (text) => {
            setMessages((previous) =>
              previous.map((item) =>
                item.id === assistantKey ? { ...item, content: item.content + text } : item,
              ),
            );
          },
          onDone: (payload) => {
            setMessages((previous) =>
              previous.map((item) =>
                item.id === assistantKey
                  ? {
                      ...item,
                      id: payload.message_id,
                      pending: false,
                      latency_ms: payload.latency_ms,
                      prompt_tokens: payload.usage.prompt_tokens,
                      completion_tokens: payload.usage.completion_tokens,
                    }
                  : item,
              ),
            );
          },
          onError: (message) => {
            setError(message);
            setMessages((previous) =>
              previous.map((item) =>
                item.id === assistantKey ? { ...item, pending: false, error: message } : item,
              ),
            );
          },
        },
      );

      if (result.sessionId && result.sessionId !== activeSession) {
        setActiveSession(result.sessionId);
      }
      await loadSessions();
    } catch (err) {
      setError(err instanceof Error ? err.message : '发送失败');
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex h-[calc(100vh-6.5rem)] min-h-[520px] overflow-hidden rounded-xl border border-slate-200 bg-white">
      <aside className="flex w-56 shrink-0 flex-col border-r border-slate-200 bg-slate-50">
        <div className="border-b border-slate-200 p-3">
          <div className="mb-2 flex items-center justify-between">
            <Link to={`/kb/${kb}`} className="truncate text-xs text-slate-500 hover:text-slate-700">
              {kbInfo?.name ?? '知识库'}
            </Link>
          </div>
          <button type="button" className="btn-primary w-full" onClick={startNew}>
            新建会话
          </button>
        </div>
        <div className="flex-1 space-y-1 overflow-y-auto p-2">
          {sessions.length === 0 ? (
            <p className="px-2 py-4 text-center text-xs text-slate-400">暂无会话</p>
          ) : (
            sessions.map((session) => (
              <div
                key={session.id}
                className={`group flex items-center gap-1 rounded-md px-2 py-2 text-xs ${
                  activeSession === session.id
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:bg-white/70'
                }`}
              >
                <button
                  type="button"
                  className="min-w-0 flex-1 truncate text-left"
                  onClick={() => void openSession(session.id)}
                  title={session.title}
                >
                  {session.title}
                </button>
                <button
                  type="button"
                  className="hidden shrink-0 text-slate-400 hover:text-red-500 group-hover:block"
                  onClick={() => void removeSession(session.id)}
                  title="删除会话"
                >
                  ×
                </button>
              </div>
            ))
          )}
        </div>
      </aside>

      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h1 className="text-sm font-medium text-slate-800">问答</h1>
          <Link to={`/kb/${kb}`} className="text-xs text-slate-400 hover:text-slate-600">
            文档管理
          </Link>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center text-center">
              <p className="text-sm text-slate-500">基于知识库里的文档回答问题</p>
              <p className="mt-1 text-xs text-slate-400">回答中的 [n] 角标可点击查看原文片段</p>
            </div>
          ) : (
            messages.map((message) => (
              <MessageBubble
                key={message.id}
                message={message}
                onCite={(index) => {
                  // 历史消息里的角标也要切换到该条消息自己的引用列表
                  setCitations(message.citations);
                  setActiveCitation(index);
                }}
              />
            ))
          )}
          <div ref={bottomRef} />
        </div>

        {error ? <p className="px-5 pb-1 text-xs text-red-600">{error}</p> : null}

        <div className="border-t border-slate-200 p-3">
          <div className="flex items-end gap-2">
            <textarea
              className="input max-h-40 min-h-[42px] flex-1 resize-none"
              rows={1}
              placeholder="输入问题，Enter 发送，Shift + Enter 换行"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  void send();
                }
              }}
            />
            <button
              type="button"
              className="btn-primary h-[42px] px-4"
              disabled={sending || !input.trim()}
              onClick={() => void send()}
            >
              {sending ? '生成中' : '发送'}
            </button>
          </div>
        </div>
      </section>

      <CitationPanel
        citations={citations}
        activeIndex={activeCitation}
        onSelect={(index) => setActiveCitation(index)}
      />
    </div>
  );
}
