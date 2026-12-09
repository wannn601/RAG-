import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import type { ChunkStrategy, KnowledgeBase } from '../types';

const STRATEGY_LABEL: Record<ChunkStrategy, string> = {
  fixed: '固定长度',
  paragraph: '按段落',
  recursive: '递归切分',
};

export default function KbList() {
  const [items, setItems] = useState<KnowledgeBase[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [strategy, setStrategy] = useState<ChunkStrategy>('recursive');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await api.listKb());
      setError('');
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const create = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await api.createKb({
        name: name.trim(),
        description: description.trim() || undefined,
        chunk_strategy: strategy,
      });
      setShowCreate(false);
      setName('');
      setDescription('');
      setStrategy('recursive');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败');
    }
  };

  const remove = async (kb: KnowledgeBase) => {
    if (!window.confirm(`确认删除知识库「${kb.name}」？文档与切片会一并删除。`)) return;
    try {
      await api.deleteKb(kb.id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败');
    }
  };

  return (
    <div>
      <div className="mb-5 flex items-center justify-between">
        <div>
          <h1 className="text-base font-semibold text-slate-900">知识库</h1>
          <p className="mt-0.5 text-xs text-slate-500">每个知识库独立管理文档、切片与评测</p>
        </div>
        <button type="button" className="btn-primary" onClick={() => setShowCreate(true)}>
          新建知识库
        </button>
      </div>

      {error ? <p className="mb-4 text-xs text-red-600">{error}</p> : null}

      {loading ? (
        <p className="py-10 text-center text-sm text-slate-400">加载中…</p>
      ) : items.length === 0 ? (
        <div className="card flex flex-col items-center justify-center py-16">
          <p className="text-sm text-slate-600">还没有知识库</p>
          <p className="mt-1 text-xs text-slate-400">先创建一个知识库，再上传文档开始问答</p>
          <button type="button" className="btn-primary mt-4" onClick={() => setShowCreate(true)}>
            新建知识库
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {items.map((kb) => (
            <div key={kb.id} className="card flex flex-col p-4">
              <div className="flex items-start justify-between gap-2">
                <Link to={`/kb/${kb.id}`} className="text-sm font-medium text-slate-900 hover:text-accent">
                  {kb.name}
                </Link>
                <span className="badge bg-slate-100 text-slate-500">
                  {STRATEGY_LABEL[kb.chunk_strategy]}
                </span>
              </div>
              <p className="mt-1 line-clamp-2 min-h-[32px] text-xs leading-5 text-slate-500">
                {kb.description || '暂无描述'}
              </p>
              <div className="mt-3 flex gap-4 text-xs text-slate-400">
                <span>{kb.document_count} 篇文档</span>
                <span>{kb.chunk_count} 个切片</span>
              </div>
              <div className="mt-4 flex items-center gap-2 border-t border-slate-100 pt-3">
                <Link to={`/kb/${kb.id}`} className="btn-ghost">
                  文档
                </Link>
                <Link to={`/chat/${kb.id}`} className="btn-ghost">
                  问答
                </Link>
                <Link to={`/eval/${kb.id}`} className="btn-ghost">
                  评测
                </Link>
                <button type="button" className="btn-danger ml-auto" onClick={() => void remove(kb)}>
                  删除
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {showCreate ? (
        <div className="fixed inset-0 z-20 flex items-center justify-center bg-slate-900/40 px-4">
          <form className="card w-full max-w-md p-6" onSubmit={create}>
            <h2 className="text-sm font-semibold text-slate-900">新建知识库</h2>
            <div className="mt-4 space-y-4">
              <div>
                <label className="label" htmlFor="kb-name">
                  名称
                </label>
                <input
                  id="kb-name"
                  className="input"
                  required
                  maxLength={100}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="例如：员工手册"
                />
              </div>
              <div>
                <label className="label" htmlFor="kb-desc">
                  描述（可选）
                </label>
                <textarea
                  id="kb-desc"
                  className="input min-h-[72px]"
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  placeholder="这个知识库收录哪些资料"
                />
              </div>
              <div>
                <label className="label" htmlFor="kb-strategy">
                  切分策略
                </label>
                <select
                  id="kb-strategy"
                  className="input"
                  value={strategy}
                  onChange={(event) => setStrategy(event.target.value as ChunkStrategy)}
                >
                  <option value="recursive">递归切分（推荐）</option>
                  <option value="paragraph">按段落</option>
                  <option value="fixed">固定长度</option>
                </select>
              </div>
            </div>
            <div className="mt-6 flex justify-end gap-2">
              <button type="button" className="btn-ghost" onClick={() => setShowCreate(false)}>
                取消
              </button>
              <button type="submit" className="btn-primary" disabled={!name.trim()}>
                创建
              </button>
            </div>
          </form>
        </div>
      ) : null}
    </div>
  );
}
